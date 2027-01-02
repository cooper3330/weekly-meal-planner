"""Key points on the week page: shown under a note, edited, removed, summarized again (#298)."""

import re
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from mealplanner.llm.errors import LLMConfigError, LLMUnavailableError
from tests.web.plan_support import MakeWithFake, db
from tests.web.test_plan_confirm import confirm, pick_some
from tests.web.test_plan_selection import option_ids
from tests.web.test_weeks import WEEK, meal_block, rate, stored

NOTE = "really liked the teriyaki chicken in a larger meal"
TAGS = {
    "tags": [
        {"direction": "likes", "kind": "cuisine", "subject": "teriyaki"},
        {"direction": "likes", "kind": "ingredient", "subject": "chicken"},
    ]
}
NONE: dict[str, Any] = {"tags": []}


def prepared(
    make_with_fake: MakeWithFake, tmp_path: Path, answers: list[Any]
) -> tuple[TestClient, list[int], Any]:
    client, fake = make_with_fake(answers)
    chosen = pick_some(client, tmp_path)
    assert confirm(client).status_code == 303
    return client, chosen, fake


def rows(tmp_path: Path) -> list[tuple[int, str, str, str, int]]:
    conn = db(tmp_path)
    try:
        found = conn.execute(
            "SELECT id, direction, kind, subject, edited FROM note_tags ORDER BY id"
        ).fetchall()
    finally:
        conn.close()
    return [(r["id"], r["direction"], r["kind"], r["subject"], r["edited"]) for r in found]


def noted(
    make_with_fake: MakeWithFake, tmp_path: Path, answers: list[Any] | None = None
) -> tuple[TestClient, int, list[tuple[int, str, str, str, int]]]:
    client, chosen, _ = prepared(make_with_fake, tmp_path, answers or [TAGS])
    rate(client, chosen[0], "like")
    assert rate(client, chosen[0], "like", NOTE).status_code == 303
    return client, chosen[0], rows(tmp_path)


def page(client: TestClient, query: str = "") -> str:
    response = client.get(f"/weeks/{WEEK}{query}")
    assert response.status_code == 200
    return str(response.text)


def test_the_key_points_appear_under_the_note(make_with_fake: MakeWithFake, tmp_path: Path) -> None:
    client, option_id, tags = noted(make_with_fake, tmp_path)
    block = meal_block(page(client), option_id)
    assert "Key points from your note" in block
    assert block.index("</textarea>") < block.index("Key points from your note")
    for _, _direction, kind, subject, _ in tags:
        assert f">{subject}</span>" in block
        assert kind in block
    assert "Likes" in block
    for tag_id, *_ in tags:
        assert f'href="/weeks/{WEEK}?edit={tag_id}#tag-{tag_id}"' in block
        assert f'action="/feedback/tags/{tag_id}/delete"' in block
    assert re.search(r">Edit<span class=\"visually-hidden\"> teriyaki</span>", block)
    assert re.search(r">Remove<span class=\"visually-hidden\"> chicken</span>", block)
    # the intro is said once for the page and no longer explains key points (owner review, #303)
    assert page(client).count("Rate what you cooked.") == 1
    assert "Changing the note replaces" not in page(client)


def test_each_key_point_has_its_actions_in_one_column(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, option_id, tags = noted(make_with_fake, tmp_path)
    block = meal_block(page(client), option_id)
    actions = re.findall(r'<div class="row-actions">(.*?)</div>\s*</li>', block, re.S)
    assert len(actions) == len(tags)
    for one in actions:
        assert one.index(">Edit<") < one.index(">Remove<")


def test_the_submit_buttons_are_primary_and_the_only_primaries(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    """Save note, Save key point and Summarize again are submits (ADR 0035 Decision 2, amended)."""
    client, option_id, tags = noted(make_with_fake, tmp_path)
    html = page(client, f"?edit={tags[0][0]}")
    names = re.findall(r'class="button primary[^"]*"[^>]*>([^<]*)', html)
    assert names == ["Save note", "Save key point"]
    assert re.search(r'class="button primary[^"]*"[^>]*>All weeks', html) is None
    assert re.search(r'class="button text[^"]*"[^>]*>All weeks', html)
    assert re.search(r'class="button text[^"]*"[^>]*>Cancel', html)


def test_the_week_intro_is_one_short_sentence_pair(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, _, _ = noted(make_with_fake, tmp_path)
    html = page(client)
    assert '<p class="hint">Rate what you cooked. Rating and note are optional.</p>' in html
    assert "Tap Like or Dislike" not in html


def test_the_key_points_are_outside_the_rating_form(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, option_id, _ = noted(make_with_fake, tmp_path)
    block = meal_block(page(client), option_id)
    assert block.index("</form>") < block.index("Key points from your note")


def test_a_summary_with_no_tags_says_so(make_with_fake: MakeWithFake, tmp_path: Path) -> None:
    client, option_id, tags = noted(make_with_fake, tmp_path, [NONE])
    assert tags == []
    block = meal_block(page(client), option_id)
    assert "No key points found in this note." in block
    assert "taste points" not in block
    assert "not summarized" not in block


def test_a_failed_summary_offers_summarize_again(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, option_id, _ = noted(make_with_fake, tmp_path, [LLMUnavailableError("down")])
    assert stored(tmp_path) == [(option_id, "like", NOTE)]
    block = meal_block(page(client), option_id)
    assert "This note was not summarized." in block
    assert "Check that Claude is reachable, then tap Summarize again." in block
    assert "bridge" not in block.lower()
    assert f'action="/weeks/{WEEK}/meals/{option_id}/summarize"' in block
    assert re.search(r'class="button primary[^"]*"[^>]*>Summarize again<span', block)
    assert "Key points from your note" not in block


def test_a_config_error_also_keeps_the_note(make_with_fake: MakeWithFake, tmp_path: Path) -> None:
    client, option_id, _ = noted(make_with_fake, tmp_path, [LLMConfigError("no port")])
    assert "This note was not summarized." in meal_block(page(client), option_id)


def test_summarize_again_shows_the_key_points(make_with_fake: MakeWithFake, tmp_path: Path) -> None:
    client, option_id, _ = noted(make_with_fake, tmp_path, [LLMUnavailableError("d"), TAGS])
    response = client.post(f"/weeks/{WEEK}/meals/{option_id}/summarize", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/weeks/{WEEK}#meal-{option_id}"
    block = meal_block(page(client), option_id)
    assert "Key points from your note" in block
    assert "not summarized" not in block


def test_summarize_again_that_fails_again_still_redirects(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    down = LLMUnavailableError("d")
    client, option_id, _ = noted(make_with_fake, tmp_path, [down, down])
    response = client.post(f"/weeks/{WEEK}/meals/{option_id}/summarize", follow_redirects=False)
    assert response.status_code == 303
    assert "This note was not summarized." in meal_block(page(client), option_id)


def test_summarize_again_with_no_row_is_404(make_with_fake: MakeWithFake, tmp_path: Path) -> None:
    client, chosen, _ = prepared(make_with_fake, tmp_path, [])
    response = client.post(f"/weeks/{WEEK}/meals/{chosen[0]}/summarize", follow_redirects=False)
    assert response.status_code == 404


def test_summarize_again_of_a_meal_not_planned_is_404(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, chosen, _ = prepared(make_with_fake, tmp_path, [])
    other = next(i for i in option_ids(tmp_path, "lunch") if i not in chosen)
    assert client.post(f"/weeks/{WEEK}/meals/{other}/summarize").status_code == 404
    assert client.post("/weeks/2026-11-03/meals/1/summarize").status_code == 404


# --- ?edit= ---------------------------------------------------------------------------------


def test_edit_shows_that_key_point_as_a_form_and_no_other(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, option_id, tags = noted(make_with_fake, tmp_path)
    first = tags[0][0]
    block = meal_block(page(client, f"?edit={first}"), option_id)
    assert "Editing a key point" in block
    assert block.count("Editing a key point") == 1
    assert f'action="/feedback/tags/{first}"' in block
    assert re.search(r"<label[^>]*>Like or dislike</label>", block)
    assert re.search(r"<label[^>]*>Type</label>", block)
    assert re.search(r"<label[^>]*>What you like or dislike</label>", block)
    for old in (">Direction<", ">Kind<", ">Subject<"):
        assert old not in block
    assert 'value="teriyaki"' in block
    assert re.search(r'<option value="likes" selected>', block)
    assert re.search(r'<option value="cuisine" selected>', block)
    assert ">Save key point<span" in block
    assert re.search(r'<a class="button text[^"]*" href="/weeks/[^"]*">Cancel</a>', block)
    assert f'href="/weeks/{WEEK}?edit={tags[1][0]}' in block  # the other stays a plain row


def test_the_edit_page_has_only_submits_as_primaries(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, _, tags = noted(make_with_fake, tmp_path)
    html = page(client, f"?edit={tags[0][0]}")
    assert html.count("button primary") == 2  # Save note and Save key point
    assert ">All weeks</a>" in html


def test_an_edit_id_that_is_not_a_key_point_is_404(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, _, _ = noted(make_with_fake, tmp_path)
    for bad in ("99999", "abc", "-1", "1.5", "", "٣"):
        assert client.get(f"/weeks/{WEEK}?edit={bad}").status_code == 404, bad


def add_other_users_tag(tmp_path: Path) -> int:
    conn = db(tmp_path)
    try:
        option = option_ids(tmp_path, "lunch", 2)[0]
        conn.execute(
            "INSERT INTO meal_feedback (user_id, slate_option_id, rating, note, note_status, "
            "rated_at, updated_at) VALUES (2, ?, 'like', 'theirs', 'summarized', 'a', 'a')",
            (option,),
        )
        fid = conn.execute("SELECT id FROM meal_feedback WHERE user_id = 2").fetchone()["id"]
        cursor = conn.execute(
            "INSERT INTO note_tags (feedback_id, user_id, position, direction, kind, subject, "
            "edited, recorded_at) VALUES (?, 2, 1, 'likes', 'dish', 'soup', 0, 'a')",
            (fid,),
        )
        conn.commit()
        return int(cursor.lastrowid or 0)
    finally:
        conn.close()


def test_another_users_key_point_is_404_everywhere(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, _, tags = noted(make_with_fake, tmp_path)
    theirs = add_other_users_tag(tmp_path)
    assert client.get(f"/weeks/{WEEK}?edit={theirs}").status_code == 404
    form = {"direction": "likes", "kind": "dish", "subject": "mine"}
    assert client.post(f"/feedback/tags/{theirs}", data=form).status_code == 404
    assert client.post(f"/feedback/tags/{theirs}/delete").status_code == 404
    assert client.post("/feedback/tags/99999", data=form).status_code == 404
    assert client.post("/feedback/tags/99999/delete").status_code == 404
    assert len(rows(tmp_path)) == len(tags) + 1


def add_tag_on_another_week(tmp_path: Path, option_id: int) -> int:
    """This user's own key point, on a second week (2026-11-10), copied from a planned meal."""
    conn = db(tmp_path)
    try:
        cursor = conn.execute(
            "INSERT INTO slates (user_id, week_start, created_at, profile_version) "
            "SELECT user_id, '2026-11-10', created_at, profile_version FROM slates LIMIT 1"
        )
        slate_id = cursor.lastrowid
        cursor = conn.execute(
            "INSERT INTO slate_options (slate_id, user_id, meal_type, position, servings, data, "
            "created_at) SELECT ?, user_id, meal_type, position, servings, data, created_at "
            "FROM slate_options WHERE id = ?",
            (slate_id, option_id),
        )
        cursor = conn.execute(
            "INSERT INTO meal_feedback (user_id, slate_option_id, rating, note, note_status, "
            "rated_at, updated_at) VALUES (1, ?, 'like', 'b week', 'summarized', 'a', 'a')",
            (cursor.lastrowid,),
        )
        cursor = conn.execute(
            "INSERT INTO note_tags (feedback_id, user_id, position, direction, kind, subject, "
            "edited, recorded_at) VALUES (?, 1, 1, 'likes', 'dish', 'soup', 0, 'a')",
            (cursor.lastrowid,),
        )
        conn.commit()
        return int(cursor.lastrowid or 0)
    finally:
        conn.close()


def test_a_key_point_of_another_week_is_404_on_this_week(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, option_id, tags = noted(make_with_fake, tmp_path)
    other_week = add_tag_on_another_week(tmp_path, option_id)
    assert client.get(f"/weeks/{WEEK}?edit={other_week}").status_code == 404
    assert client.get(f"/weeks/{WEEK}?edit={tags[0][0]}").status_code == 200
    response = edit(client, other_week)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/weeks/2026-11-10#meal-")


# --- saving and removing ----------------------------------------------------------------------


def edit(client: TestClient, tag_id: int, **over: str) -> Any:
    data = {"direction": "dislikes", "kind": "dish", "subject": "Bowl", **over}
    return client.post(f"/feedback/tags/{tag_id}", data=data, follow_redirects=False)


def test_a_valid_edit_redirects_and_the_page_shows_it(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, option_id, tags = noted(make_with_fake, tmp_path)
    response = edit(client, tags[0][0])
    assert response.status_code == 303
    assert response.headers["location"] == f"/weeks/{WEEK}#meal-{option_id}"
    assert rows(tmp_path)[0][1:] == ("dislikes", "dish", "bowl", 1)
    block = meal_block(page(client), option_id)
    assert "Dislikes" in block
    assert ">bowl</span>" in block
    assert "Editing a key point" not in block


def test_a_bad_subject_is_400_with_the_form_open_and_the_message_beside_it(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, option_id, tags = noted(make_with_fake, tmp_path)
    response = edit(client, tags[0][0], subject="a<b>")
    assert response.status_code == 400
    block = meal_block(response.text, option_id)
    assert "Editing a key point" in block
    assert "That key point isn&#39;t valid." in block
    assert 'value="a&lt;b&gt;"' in block
    assert "pydantic" not in response.text.lower()
    assert rows(tmp_path) == tags
    assert response.text.count("button primary") == 2  # Save note and Save key point


def test_bad_direction_kind_and_empty_subject_are_400(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, _, tags = noted(make_with_fake, tmp_path)
    tag_id = tags[0][0]
    assert edit(client, tag_id, direction="loves").status_code == 400
    assert edit(client, tag_id, kind="meal").status_code == 400
    assert edit(client, tag_id, subject="  ").status_code == 400
    assert edit(client, tag_id, subject="x" * 41).status_code == 400
    assert client.post(f"/feedback/tags/{tag_id}", data={}).status_code == 400
    assert rows(tmp_path) == tags


def test_remove_deletes_one_key_point_and_redirects(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, option_id, tags = noted(make_with_fake, tmp_path)
    response = client.post(f"/feedback/tags/{tags[0][0]}/delete", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/weeks/{WEEK}#meal-{option_id}"
    assert [r[0] for r in rows(tmp_path)] == [tags[1][0]]
    assert "Key points from your note" in meal_block(page(client), option_id)


def test_removing_the_last_key_point_leaves_the_note_summarized(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, option_id, tags = noted(make_with_fake, tmp_path)
    for tag_id, *_ in tags:
        client.post(f"/feedback/tags/{tag_id}/delete")
    block = meal_block(page(client), option_id)
    assert "No key points found in this note." in block
    assert "not summarized" not in block


def test_an_edited_note_replaces_the_key_points(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    second = {"tags": [{"direction": "dislikes", "kind": "style", "subject": "bland"}]}
    client, option_id, tags = noted(make_with_fake, tmp_path, [TAGS, second])
    edit(client, tags[0][0])
    assert rate(client, option_id, "like", "too bland").status_code == 303
    assert [r[1:] for r in rows(tmp_path)] == [("dislikes", "style", "bland", 0)]


def test_a_bad_note_tap_does_not_call_the_model(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, chosen, fake = prepared(make_with_fake, tmp_path, [])
    rate(client, chosen[0], "like")
    assert rate(client, chosen[0], "like", "x" * 501).status_code == 400
    assert fake.calls == []
