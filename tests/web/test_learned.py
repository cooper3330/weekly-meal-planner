"""What the planner learned: records, evidence, Not used, the Sent box, Change and Remove (#299)."""

import re
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from mealplanner.learning.derive import learned_prompt_lines, load_learned
from mealplanner.nutrition.exclusions import ExclusionTerm
from mealplanner.profile.models import DEFAULT_PROFILE
from mealplanner.profile.store import save_profile
from tests.web.plan_support import MakeWithFake, db
from tests.web.test_plan_confirm import confirm, pick_some
from tests.web.test_weeks import STARTED, rate

NOTE = "really liked the teriyaki chicken in a larger meal"


def tags(*items: tuple[str, str, str]) -> dict[str, Any]:
    return {"tags": [{"direction": d, "kind": k, "subject": s} for d, k, s in items]}


def rated(
    make_with_fake: MakeWithFake, tmp_path: Path, answers: list[Any]
) -> tuple[TestClient, list[int]]:
    client, _ = make_with_fake(answers)
    chosen = pick_some(client, tmp_path)
    assert confirm(client).status_code == 303
    return client, chosen


def text_of(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def section(html: str, heading: str) -> str:
    found = re.search(
        rf'<section[^>]*aria-labelledby="[^"]*">\s*<h2[^>]*>{heading}</h2>.*?</section>', html, re.S
    )
    assert found, heading
    return found[0]


def sent_lines(html: str) -> list[str]:
    box = section(html, "Sent to the planner")
    return [text_of(li) for li in re.findall(r"<li>.*?</li>", box, re.S)]


def card_for(html: str, label: str) -> str:
    for card in re.findall(r'<li class="card learned">.*?</form>\s*</div>\s*</li>', html, re.S):
        if f'"learned-name">{label}</strong>' in card:
            return str(card)
    raise AssertionError(label)


def test_the_empty_state(make_with_fake: MakeWithFake, tmp_path: Path) -> None:
    client, _ = rated(make_with_fake, tmp_path, [])
    body = client.get("/profile/learned").text
    assert "Nothing learned yet. Rate meals on a confirmed week to teach the planner." in body
    assert sent_lines(body) == []
    assert "(none)" in section(body, "Sent to the planner")
    assert "Remove clears" not in body


def test_the_remove_sentence_sits_in_the_intro_only_when_there_is_a_record(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, chosen = rated(make_with_fake, tmp_path, [tags(("likes", "ingredient", "chicken"))])
    rate(client, chosen[0], "like", NOTE)
    body = client.get("/profile/learned").text
    sentence = (
        "Remove clears what the planner learned from your feedback so far. "
        "New ratings can bring it back."
    )
    assert body.count(sentence) == 1
    assert sentence in body.split('<p class="sub">', 1)[1].split("</p>", 1)[0]
    assert "Change or remove anything" not in body
    assert "forgets" not in body
    assert "evidence so far" not in body


def test_a_record_is_a_line_then_its_reason_then_two_buttons(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, chosen = rated(make_with_fake, tmp_path, [tags(("likes", "ingredient", "chicken"))])
    rate(client, chosen[0], "like", NOTE)
    body = client.get("/profile/learned").text
    card = card_for(body, "chicken")
    assert card.index('class="learned-line"') < card.index('class="learned-actions"')
    assert card.index('class="evidence') < card.index('class="learned-actions"')
    assert len(re.findall(r'<button[^>]*class="button tonal"', card)) == 2
    assert 'class="button primary' not in body


def test_all_three_sections_are_a_heading_over_cards(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, chosen = rated(make_with_fake, tmp_path, [tags(("likes", "ingredient", "chicken"))])
    rate(client, chosen[0], "like", NOTE)
    body = client.get("/profile/learned").text
    assert not re.search(r'<section[^>]*class="[^"]*\bcard\b', body)
    for heading in ("Used when finding meals", "Sent to the planner"):
        assert re.search(rf'<section[^>]*aria-labelledby="[^"]+">\s*<h2[^>]*>{heading}</h2>', body)


def learned_css() -> str:
    return (Path(__file__).parents[2] / "src/mealplanner/web/static/app.css").read_text()


def test_every_section_has_the_same_heading_to_card_gap() -> None:
    assert re.search(
        r"\.learned-section > h2 \+ \*\s*\{\s*margin-top: var\(--space-2\);", learned_css()
    )


def test_every_statement_in_a_card_has_the_same_gap_above_it() -> None:
    css = learned_css()
    assert re.search(r"\.learned \.evidence\s*\{[^}]*margin: var\(--space-2\) 0 0;", css)


def test_the_buttons_are_3fr_2fr_and_a_lone_remove_keeps_the_second_column() -> None:
    css = learned_css()
    assert re.search(r"\.learned-actions\s*\{[^}]*grid-template-columns: 3fr 2fr;", css)
    assert re.search(r"\.learned-actions form:only-child\s*\{[^}]*grid-column: 2;", css)
    assert re.search(r"\.learned-actions\s*\{[^}]*margin-top: var\(--space-3\);", css)


def test_records_are_listed_with_evidence(make_with_fake: MakeWithFake, tmp_path: Path) -> None:
    answer = tags(("likes", "ingredient", "chicken"))
    client, chosen = rated(make_with_fake, tmp_path, [answer])
    rate(client, chosen[0], "like")
    rate(client, chosen[0], "like", NOTE)
    body = client.get("/profile/learned").text
    used = section(body, "Used when finding meals")
    assert "Nothing learned yet" not in body
    chicken = text_of(card_for(used, "chicken"))
    assert "Likes ingredient 1 like" in chicken
    assert re.search(r"From your note on .+, week of Mon 2 Nov", chicken)
    assert "Change to dislikes chicken" in chicken
    assert "Remove chicken" in chicken
    dish = text_of(section(body, "Used when finding meals"))
    assert re.search(r"You liked .+, week of Mon 2 Nov", dish)
    assert sent_lines(body)[0].startswith("likes ")


def test_a_note_free_rating_is_a_dish_record(make_with_fake: MakeWithFake, tmp_path: Path) -> None:
    client, chosen = rated(make_with_fake, tmp_path, [])
    rate(client, chosen[0], "dislike")
    body = client.get("/profile/learned").text
    assert "Dislikes dish 1 dislike" in text_of(section(body, "Used when finding meals"))
    assert "Change to likes" in body


def test_mixed_and_conflicting_records_appear_only_under_not_used(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    mixed = tags(("likes", "ingredient", "rice"), ("likes", "ingredient", "peanut"))
    other = tags(("dislikes", "ingredient", "rice"))
    client, chosen = rated(make_with_fake, tmp_path, [mixed, other])
    conn = db(tmp_path)
    try:
        profile = DEFAULT_PROFILE.model_copy(
            update={"exclusions": frozenset({ExclusionTerm.peanuts})}
        )
        save_profile(conn, 1, profile, now=STARTED)
    finally:
        conn.close()
    rate(client, chosen[0], "like")
    rate(client, chosen[0], "like", NOTE)
    rate(client, chosen[1], "like")
    rate(client, chosen[1], "like", "second note")
    body = client.get("/profile/learned").text
    assert "Used when finding meals" in body
    for heading in ("Used when finding meals", "Not used", "Sent to the planner"):
        assert re.search(
            rf'<section class="[^"]*\blearned-section\b[^"]*"[^>]*>\s*<h2[^>]*>{heading}</h2>', body
        ), heading
    not_used = section(body, "Not used")
    used = section(body, "Used when finding meals")
    assert '"learned-name">rice</strong>' in not_used
    assert "Mixed, so the planner ignores it" in text_of(card_for(not_used, "rice"))
    assert "1 like 1 dislike" in text_of(card_for(not_used, "rice"))
    assert '"learned-name">rice</strong>' not in used
    peanut = text_of(card_for(not_used, "peanut"))
    assert "Not used: you excluded Peanuts" in peanut
    assert "Change to" not in peanut
    assert "Remove peanut" in peanut
    lines = sent_lines(body)
    assert all("rice" not in line and "peanut" not in line for line in lines)


def test_the_sent_box_equals_the_prompt_lines(make_with_fake: MakeWithFake, tmp_path: Path) -> None:
    client, chosen = rated(make_with_fake, tmp_path, [tags(("likes", "ingredient", "chicken"))])
    rate(client, chosen[0], "like")
    rate(client, chosen[0], "like", NOTE)
    conn = db(tmp_path)
    try:
        expected = learned_prompt_lines(load_learned(conn, 1))
    finally:
        conn.close()
    assert len(expected) == 2
    assert sent_lines(client.get("/profile/learned").text) == expected


def test_pin_and_remove_redirect_and_the_page_shows_the_change(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, chosen = rated(make_with_fake, tmp_path, [tags(("likes", "ingredient", "chicken"))])
    rate(client, chosen[0], "like")
    rate(client, chosen[0], "like", NOTE)
    pin = client.post(
        "/profile/learned/ingredient/chicken/pin",
        data={"direction": "dislikes"},
        follow_redirects=False,
    )
    assert (pin.status_code, pin.headers["location"]) == (303, "/profile/learned")
    body = client.get("/profile/learned").text
    chicken = text_of(card_for(body, "chicken"))
    assert "Dislikes ingredient 1 like" in chicken
    assert "Pinned by you. So far: 1 like." in chicken
    assert "Change to likes chicken" in chicken
    assert "dislikes ingredient: chicken" in sent_lines(body)
    gone = client.post("/profile/learned/ingredient/chicken/delete", follow_redirects=False)
    assert (gone.status_code, gone.headers["location"]) == (303, "/profile/learned")
    assert '"learned-name">chicken</strong>' not in client.get("/profile/learned").text


def test_a_key_with_a_space_round_trips(make_with_fake: MakeWithFake, tmp_path: Path) -> None:
    client, chosen = rated(make_with_fake, tmp_path, [])
    rate(client, chosen[0], "like")
    body = client.get("/profile/learned").text
    action = re.search(r'action="(/profile/learned/dish/[^"]+)/delete"', body)
    assert action
    assert " " not in action[1]
    assert client.post(action[1] + "/delete", follow_redirects=False).status_code == 303
    assert "Nothing learned yet" in client.get("/profile/learned").text


def test_unknown_kind_unknown_key_and_bad_direction(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, chosen = rated(make_with_fake, tmp_path, [tags(("likes", "ingredient", "chicken"))])
    rate(client, chosen[0], "like")
    rate(client, chosen[0], "like", NOTE)
    for action in ("pin", "delete"):
        for path in ("mood/chicken", "ingredient/tofu"):
            response = client.post(f"/profile/learned/{path}/{action}", data={"direction": "likes"})
            assert response.status_code == 404, (action, path)
    bad = client.post("/profile/learned/ingredient/chicken/pin", data={"direction": "mixed"})
    assert bad.status_code == 400
    conn = db(tmp_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM learned_overrides").fetchone()[0] == 0
    finally:
        conn.close()


def test_another_users_record_is_404(make_with_fake: MakeWithFake, tmp_path: Path) -> None:
    client, chosen = rated(make_with_fake, tmp_path, [tags(("likes", "ingredient", "chicken"))])
    rate(client, chosen[0], "like")
    rate(client, chosen[0], "like", NOTE)
    conn = db(tmp_path)
    try:
        conn.execute(
            "INSERT OR IGNORE INTO users (id, created_at) VALUES (2, '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO learned_overrides (user_id, kind, subject_key, pinned_direction, "
            "updated_at) VALUES (2, 'ingredient', 'chicken', 'dislikes', '2026-01-01T00:00:00Z')"
        )
        assert load_learned(conn, 2) == []
    finally:
        conn.close()
    # The other user has a pin on this key but no record, and this user's record is untouched.
    body = client.get("/profile/learned").text
    assert "Dislikes ingredient" not in text_of(card_for(body, "chicken"))
    conn = db(tmp_path)
    try:
        conn.execute("DELETE FROM learned_overrides WHERE user_id = 2")
        conn.execute(
            "INSERT INTO learned_overrides (user_id, kind, subject_key, pinned_direction, "
            "updated_at) VALUES (2, 'ingredient', 'tofu', 'likes', '2026-01-01T00:00:00Z')"
        )
    finally:
        conn.close()
    for action in ("pin", "delete"):
        other = client.post(
            f"/profile/learned/ingredient/tofu/{action}", data={"direction": "likes"}
        )
        assert other.status_code == 404, action


def test_the_profile_links_to_the_page_after_history(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, _ = make_with_fake()
    body = client.get("/profile").text
    history = body.index('href="/profile/history"')
    learned = body.index('href="/profile/learned"')
    assert history < learned
    assert "What the planner learned</a>" in body
