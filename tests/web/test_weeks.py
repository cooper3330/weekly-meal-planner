"""The week pages: rate a confirmed week's meals with Like or Dislike, and add a note (#297)."""

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from mealplanner.llm.errors import LLMUnavailableError
from tests.web.plan_support import Make, MakeWithFake, db, without_tabbar
from tests.web.test_plan_confirm import confirm, pick_some, reopen
from tests.web.test_plan_selection import option_ids

WEEK = "2026-11-02"
STARTED = datetime(2026, 11, 3, 12, 0, 0, tzinfo=UTC)  # Tuesday: the week has started


@pytest.fixture
def make(make_with_fake: MakeWithFake) -> Make:
    """A client whose model is unreachable, so a saved note stays not summarized (#298)."""

    def factory() -> TestClient:
        client, _ = make_with_fake([LLMUnavailableError("down")] * 30)
        return client

    return factory


def prepared(make: Make, tmp_path: Path) -> tuple[TestClient, list[int]]:
    client = make()
    chosen = pick_some(client, tmp_path)
    assert confirm(client).status_code == 303
    return client, chosen


def rate(
    client: TestClient, option_id: int, rating: str, note: str | None = None, week: str = WEEK
) -> Response:
    data = {"rating": rating}
    if note is not None:
        data["note"] = note
    response: Response = client.post(
        f"/weeks/{week}/meals/{option_id}/feedback", data=data, follow_redirects=False
    )
    return response


def meal_block(html: str, option_id: int) -> str:
    found = re.search(rf'<section[^>]*id="meal-{option_id}".*?</section>', html, re.S)
    assert found, f"no block for meal {option_id}"
    return found[0]


def rating_buttons(block: str) -> dict[str, str]:
    """Each Like or Dislike button by its word: the whole tag and its content."""
    out = {}
    for tag, inner in re.findall(r"(<button[^>]*name=\"rating\"[^>]*>)(.*?)</button>", block, re.S):
        word = re.sub(r"<[^>]+>", "", inner).split()[0]
        out[word] = tag + inner
    return out


def value_of(button: str) -> str:
    found = re.search(r'value="([^"]*)"', button)
    assert found
    return found[1]


def notes_of(block: str) -> list[str]:
    return re.findall(r"<textarea[^>]*>(.*?)</textarea>", block, re.S)


def stored(tmp_path: Path) -> list[tuple[int, str, str]]:
    conn = db(tmp_path)
    try:
        rows = conn.execute(
            "SELECT slate_option_id, rating, note FROM meal_feedback ORDER BY id"
        ).fetchall()
    finally:
        conn.close()
    return [(r["slate_option_id"], r["rating"], r["note"]) for r in rows]


def tags(tmp_path: Path) -> int:
    conn = db(tmp_path)
    try:
        return int(conn.execute("SELECT COUNT(*) FROM note_tags").fetchone()[0])
    finally:
        conn.close()


def add_tag(tmp_path: Path) -> None:
    conn = db(tmp_path)
    try:
        fid = conn.execute("SELECT id FROM meal_feedback").fetchone()["id"]
        conn.execute(
            "INSERT INTO note_tags (feedback_id, user_id, position, direction, kind, subject, "
            "edited, recorded_at) "
            "VALUES (?, 1, 1, 'likes', 'dish', 'soup', 0, '2026-11-03T12:00:00Z')",
            (fid,),
        )
        conn.commit()
    finally:
        conn.close()


# --- /weeks -------------------------------------------------------------------------------


def test_weeks_empty_state(make: Make) -> None:
    page = make().get("/weeks")
    assert page.status_code == 200
    assert "No confirmed weeks yet." in page.text


def test_weeks_lists_a_confirmed_week_with_two_cells(make: Make, tmp_path: Path) -> None:
    client, chosen = prepared(make, tmp_path)
    rate(client, chosen[0], "like")
    page = client.get("/weeks").text
    assert "<h1>Your weeks</h1>" in page
    link = re.search(r'<a[^>]*href="/weeks/2026-11-02"[^>]*>(.*?)</a>', page, re.S)
    assert link
    assert re.search(r'<span class="row-name">Week of Mon 2 Nov</span>', link[1])
    assert re.search(r"<span[^>]*>3 meals</span>", link[1])
    assert re.search(r"<span[^>]*>1 rated</span>", link[1])


def test_weeks_lists_only_confirmed_weeks(make: Make, tmp_path: Path) -> None:
    client, _ = prepared(make, tmp_path)
    assert "/weeks/2026-11-02" in client.get("/weeks").text
    assert reopen(client).status_code == 303
    page = client.get("/weeks").text
    assert "/weeks/2026-11-02" not in page
    assert "No confirmed weeks yet." in page


def test_weeks_is_newest_first(make: Make, tmp_path: Path) -> None:
    client, _ = prepared(make, tmp_path)
    conn = db(tmp_path)
    try:
        # A second confirmed week, earlier than the first, built straight in the tables.
        conn.execute(
            "INSERT INTO slates (id, user_id, week_start, created_at, profile_version) "
            "SELECT 99, user_id, '2026-10-26', created_at, profile_version FROM slates LIMIT 1"
        )
        conn.execute(
            "INSERT INTO selections (id, user_id, slate_id, lunch_limit, dinner_limit, updated_at) "
            "VALUES (99, 1, 99, 5, 5, 'x')"
        )
        conn.execute(
            "INSERT INTO selection_confirmations (id, selection_id, user_id, confirmed_at) "
            "VALUES (99, 99, 1, 'x')"
        )
        conn.commit()
    finally:
        conn.close()
    page = client.get("/weeks").text
    assert page.index("/weeks/2026-11-02") < page.index("/weeks/2026-10-26")


# --- /weeks/{week_start} ------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["2026-01-06", "nonsense", "20261102", "2026-W45-1", "2026-13-01"])
def test_a_bad_week_is_404(make: Make, tmp_path: Path, bad: str) -> None:
    client, chosen = prepared(make, tmp_path)
    assert client.get(f"/weeks/{bad}").status_code == 404
    assert rate(client, chosen[0], "like", week=bad).status_code == 404
    assert stored(tmp_path) == []


def test_an_unconfirmed_week_is_404(make: Make) -> None:
    client = make()
    assert client.get(f"/weeks/{WEEK}").status_code == 404
    assert client.get("/weeks/2026-11-09").status_code == 404


def test_a_reopened_week_is_404(make: Make, tmp_path: Path) -> None:
    client, chosen = prepared(make, tmp_path)
    assert reopen(client).status_code == 303
    assert client.get(f"/weeks/{WEEK}").status_code == 404
    assert rate(client, chosen[0], "like").status_code == 404
    assert stored(tmp_path) == []


def test_the_week_page_lists_the_picked_meals(make: Make, tmp_path: Path) -> None:
    client, chosen = prepared(make, tmp_path)
    page = client.get(f"/weeks/{WEEK}")
    assert page.status_code == 200
    assert "<h1>Week of Mon 2 Nov</h1>" in page.text
    for option_id in chosen:
        assert f'id="meal-{option_id}"' in page.text
    assert len(re.findall(r'<section[^>]*id="meal-', page.text)) == 3
    block = meal_block(page.text, chosen[0])
    assert "Lunch" in block
    assert "Calories" in block


def test_an_unrated_meal_has_two_buttons_and_no_note_box(make: Make, tmp_path: Path) -> None:
    client, chosen = prepared(make, tmp_path)
    block = meal_block(client.get(f"/weeks/{WEEK}").text, chosen[0])
    buttons = rating_buttons(block)
    assert set(buttons) == {"Like", "Dislike"}
    assert value_of(buttons["Like"]) == "like"
    assert value_of(buttons["Dislike"]) == "dislike"
    assert 'aria-pressed="false"' in buttons["Like"]
    assert 'aria-pressed="false"' in buttons["Dislike"]
    assert "<textarea" not in block
    assert "Save note" not in block


def test_the_buttons_name_the_meal(make: Make, tmp_path: Path) -> None:
    client, chosen = prepared(make, tmp_path)
    block = meal_block(client.get(f"/weeks/{WEEK}").text, chosen[0])
    name = re.search(r"<h2>(.*?)</h2>", block, re.S)
    assert name
    for word, button in rating_buttons(block).items():
        assert re.search(rf'<span class="visually-hidden"> {re.escape(name[1])}</span>', button), (
            word
        )


def test_a_like_redirects_to_the_meal_and_shows_pressed(make: Make, tmp_path: Path) -> None:
    client, chosen = prepared(make, tmp_path)
    response = rate(client, chosen[0], "like")
    assert response.status_code == 303
    assert response.headers["location"] == f"/weeks/{WEEK}#meal-{chosen[0]}"
    block = meal_block(client.get(f"/weeks/{WEEK}").text, chosen[0])
    buttons = rating_buttons(block)
    assert value_of(buttons["Like"]) == "none"
    assert 'aria-pressed="true"' in buttons["Like"]
    assert 'data-icon="tick"' in buttons["Like"]
    assert value_of(buttons["Dislike"]) == "dislike"
    assert 'aria-pressed="false"' in buttons["Dislike"]
    assert 'data-icon="dislike"' in buttons["Dislike"]
    assert len(notes_of(block)) == 1
    assert re.search(r'<button[^>]*name="rating"[^>]*value="like"[^>]*>\s*Save note', block)


def test_a_double_tap_leaves_the_meal_liked(make: Make, tmp_path: Path) -> None:
    client, chosen = prepared(make, tmp_path)
    assert rate(client, chosen[0], "like").status_code == 303
    assert rate(client, chosen[0], "like").status_code == 303
    assert stored(tmp_path) == [(chosen[0], "like", "")]


def test_a_note_is_saved_and_shown(make: Make, tmp_path: Path) -> None:
    client, chosen = prepared(make, tmp_path)
    rate(client, chosen[0], "like")
    assert rate(client, chosen[0], "like", "Too <salty> & good").status_code == 303
    assert stored(tmp_path) == [(chosen[0], "like", "Too <salty> & good")]
    block = meal_block(client.get(f"/weeks/{WEEK}").text, chosen[0])
    assert notes_of(block) == ["Too &lt;salty&gt; &amp; good"]


def test_toggling_the_chosen_button_clears_everything(make: Make, tmp_path: Path) -> None:
    client, chosen = prepared(make, tmp_path)
    rate(client, chosen[0], "like")
    rate(client, chosen[0], "like", "keep me")
    add_tag(tmp_path)
    assert tags(tmp_path) == 1
    assert rate(client, chosen[0], "none", "keep me").status_code == 303
    assert stored(tmp_path) == []
    assert tags(tmp_path) == 0
    page = client.get(f"/weeks/{WEEK}").text
    block = meal_block(page, chosen[0])
    assert "<textarea" not in block
    assert "keep me" not in page
    assert "Save note" not in block
    assert all('aria-pressed="false"' in b for b in rating_buttons(block).values())


def test_switching_keeps_the_note_and_its_tags(make: Make, tmp_path: Path) -> None:
    client, chosen = prepared(make, tmp_path)
    rate(client, chosen[0], "like", "solid")
    rate(client, chosen[0], "like", "solid")
    add_tag(tmp_path)
    assert rate(client, chosen[0], "dislike", "solid").status_code == 303
    assert stored(tmp_path) == [(chosen[0], "dislike", "solid")]
    assert tags(tmp_path) == 1
    buttons = rating_buttons(meal_block(client.get(f"/weeks/{WEEK}").text, chosen[0]))
    assert 'aria-pressed="true"' in buttons["Dislike"]
    assert 'aria-pressed="false"' in buttons["Like"]


def test_a_rating_tap_saves_typed_text(make: Make, tmp_path: Path) -> None:
    client, chosen = prepared(make, tmp_path)
    rate(client, chosen[0], "like", "first")
    assert rate(client, chosen[0], "dislike", "edited text").status_code == 303
    assert stored(tmp_path) == [(chosen[0], "dislike", "edited text")]


def test_clearing_with_no_stored_row_still_redirects(make: Make, tmp_path: Path) -> None:
    client, chosen = prepared(make, tmp_path)
    response = rate(client, chosen[0], "none")
    assert response.status_code == 303
    assert response.headers["location"] == f"/weeks/{WEEK}#meal-{chosen[0]}"
    assert stored(tmp_path) == []


def test_a_too_long_note_is_400_beside_the_meal(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    # The saved note is summarized (no tags), so the too-long note is the page's one problem.
    client, _ = make_with_fake([{"tags": []}])
    chosen = pick_some(client, tmp_path)
    assert confirm(client).status_code == 303
    rate(client, chosen[0], "like")
    rate(client, chosen[0], "like", "fine")
    response = rate(client, chosen[0], "dislike", "x" * 501)
    assert response.status_code == 400
    assert "A note can be at most 500 characters." in response.text
    assert len(re.findall(r'class="problem"', response.text)) == 1
    assert 'class="problem"' in meal_block(response.text, chosen[0])
    assert stored(tmp_path) == [(chosen[0], "like", "fine")]


def test_a_bad_rating_is_400_and_saves_nothing(make: Make, tmp_path: Path) -> None:
    client, chosen = prepared(make, tmp_path)
    response = rate(client, chosen[0], "love")
    assert response.status_code == 400
    assert "That rating isn&#39;t Like or Dislike." in response.text
    assert len(re.findall(r'class="problem"', response.text)) == 1
    assert "That rating isn&#39;t Like or Dislike." in meal_block(response.text, chosen[0])
    assert stored(tmp_path) == []


def test_a_missing_rating_is_400(make: Make, tmp_path: Path) -> None:
    client, chosen = prepared(make, tmp_path)
    response = client.post(
        f"/weeks/{WEEK}/meals/{chosen[0]}/feedback", data={}, follow_redirects=False
    )
    assert response.status_code == 400


def test_a_meal_that_was_not_picked_is_404(make: Make, tmp_path: Path) -> None:
    client, chosen = prepared(make, tmp_path)
    other = next(i for i in option_ids(tmp_path, "lunch") if i not in chosen)
    assert rate(client, other, "like").status_code == 404
    assert rate(client, 99999, "like").status_code == 404
    assert stored(tmp_path) == []


def test_another_users_meal_is_404(make: Make, tmp_path: Path) -> None:
    client, _ = prepared(make, tmp_path)
    theirs = option_ids(tmp_path, "lunch", 2)[0]
    assert rate(client, theirs, "like").status_code == 404


def test_a_meal_that_no_longer_fits_can_be_rated(make: Make, tmp_path: Path) -> None:
    from tests.web.test_plan_confirm import hit_exclusion

    client, chosen = prepared(make, tmp_path)
    hit_exclusion(tmp_path)
    page = client.get(f"/weeks/{WEEK}").text
    block = meal_block(page, chosen[0])
    assert "This meal no longer fits your profile." in block
    assert "Calories" not in block
    assert set(rating_buttons(block)) == {"Like", "Dislike"}
    assert rate(client, chosen[0], "like").status_code == 303
    assert stored(tmp_path) == [(chosen[0], "like", "")]


def test_the_page_never_calls_the_model(make: Make, tmp_path: Path) -> None:
    client, chosen = prepared(make, tmp_path)  # `make` gives a model that fails on any call
    rate(client, chosen[0], "like", "a note")
    assert client.get(f"/weeks/{WEEK}").status_code == 200


# --- links --------------------------------------------------------------------------------


def test_the_confirmed_plan_links_to_its_week(make: Make, tmp_path: Path) -> None:
    client, _ = prepared(make, tmp_path)
    page = client.get("/plan").text
    assert re.search(rf'<a[^>]*href="/weeks/{WEEK}"[^>]*>Rate these meals</a>', page)


def test_an_open_plan_has_no_rate_link(make: Make) -> None:
    assert "Rate these meals" not in make().get("/plan").text


def test_home_links_to_weeks_with_no_count(make: Make, tmp_path: Path) -> None:
    client, _ = prepared(make, tmp_path)
    page = client.get("/").text
    assert re.search(r'<a[^>]*href="/weeks"', page)
    assert "Your weeks" in page
    assert "to rate" not in page


def test_home_counts_a_started_unrated_week(make: Make, tmp_path: Path) -> None:
    client, chosen = prepared(make, tmp_path)
    client.app.state.clock = lambda: STARTED  # type: ignore[attr-defined]  # app.state is dynamic
    page = client.get("/").text
    assert re.search(r"<span[^>]*>1 week to rate</span>", page)
    rate(client, chosen[0], "like")
    assert "to rate" not in client.get("/").text


def test_home_says_weeks_in_the_plural(make: Make, tmp_path: Path) -> None:
    client, _ = prepared(make, tmp_path)
    client.app.state.clock = lambda: STARTED  # type: ignore[attr-defined]  # app.state is dynamic
    conn = db(tmp_path)
    try:
        conn.execute(
            "INSERT INTO slates (id, user_id, week_start, created_at, profile_version) "
            "SELECT 99, user_id, '2026-10-26', created_at, profile_version FROM slates LIMIT 1"
        )
        conn.execute(
            "INSERT INTO selections (id, user_id, slate_id, lunch_limit, dinner_limit, updated_at) "
            "VALUES (99, 1, 99, 5, 5, 'x')"
        )
        conn.execute(
            "INSERT INTO selection_confirmations (id, selection_id, user_id, confirmed_at) "
            "VALUES (99, 99, 1, 'x')"
        )
        conn.execute(
            "INSERT INTO confirmation_options (confirmation_id, user_id, slate_option_id, outcome) "
            "SELECT 99, 1, id, 'picked' FROM slate_options WHERE user_id = 1 LIMIT 1"
        )
        conn.commit()
    finally:
        conn.close()
    assert re.search(r"<span[^>]*>2 weeks to rate</span>", client.get("/").text)


def test_the_week_pages_have_the_tab_bar(make: Make, tmp_path: Path) -> None:
    client, _ = prepared(make, tmp_path)
    for path in ("/weeks", f"/weeks/{WEEK}"):
        assert without_tabbar(client.get(path).text)
