"""What generation and reroll send the model from learning, and what still wins (ADR 0039).

The fixture ``conn`` (see ``conftest``) has the week of ``WEEK`` confirmed with three picked meals.
"""

import sqlite3
from datetime import timedelta
from typing import Any

import pytest

from mealplanner.learning.overrides import forget_learned, pin_learned
from mealplanner.llm.fake import FakeLLMClient
from mealplanner.nutrition.exclusions import ExclusionTerm
from mealplanner.planning.generate import generate_slate
from mealplanner.planning.models import MealType
from mealplanner.planning.reroll import reroll_option
from mealplanner.profile.models import DEFAULT_PROFILE
from mealplanner.profile.store import save_profile
from tests.unit.learning.test_feedback import T0, T1, T2, picked, rate
from tests.unit.planning.slate_support import (
    CAT,
    DINNER_START,
    NOW,
    WEEK,
    batch,
    option,
    plain_batch,
)
from tests.unit.planning.test_reroll import RecordingFake

NOTE = "really liked the teriyaki chicken in a larger meal"
TAGS = {
    "tags": [
        {"direction": "likes", "kind": "cuisine", "subject": "teriyaki"},
        {"direction": "likes", "kind": "ingredient", "subject": "chicken"},
    ]
}
NEXT = WEEK + timedelta(days=7)
AFTER = WEEK + timedelta(days=14)
EDGE = WEEK + timedelta(days=21)  # week W + N + 1 for repeat_after_weeks 2


def fresh(n: int) -> list[Any]:
    """Two batches of 8 whose ingredient sets differ from the confirmed week's (0-7, 40-47)."""
    return [plain_batch(8 + 8 * n, 8), plain_batch(48 + 8 * n, 8)]


def learn_chicken(conn: sqlite3.Connection) -> None:
    rate(conn, picked(conn)[0], "like", NOTE, llm=FakeLLMClient([TAGS]))


def learned_block(request: Any) -> str:
    text = str(request.messages[0]["content"])
    return text.split("<learned_preferences>")[1].split("</learned_preferences>")[0]


def generate(conn: sqlite3.Connection, llm: RecordingFake, week: Any = NEXT, **kw: int) -> Any:
    return generate_slate(conn, llm, CAT, 1, week_start=week, now=NOW, **kw)


def first_lunch(conn: sqlite3.Connection, week: Any) -> int:
    row = conn.execute(
        "SELECT o.id FROM slate_options o JOIN slates s ON s.id = o.slate_id "
        "WHERE s.week_start = ? AND o.meal_type = 'lunch' AND o.replaced_at IS NULL "
        "ORDER BY o.position",
        (week.isoformat(),),
    ).fetchone()
    return int(row["id"])


def test_generation_sends_the_learned_lines(conn: sqlite3.Connection) -> None:
    learn_chicken(conn)
    llm = RecordingFake(fresh(0))
    generate(conn, llm)
    for request in llm.requests:
        block = learned_block(request)
        assert "likes ingredient: chicken" in block
        assert "likes cuisine: teriyaki" in block


def test_no_learning_gives_none(conn: sqlite3.Connection) -> None:
    llm = RecordingFake(fresh(0))
    generate(conn, llm)
    assert learned_block(llm.requests[0]).strip() == "(none)"


def test_a_forgotten_preference_is_no_longer_sent_in_generation(conn: sqlite3.Connection) -> None:
    learn_chicken(conn)
    first = RecordingFake(fresh(0))
    generate(conn, first)
    assert "likes ingredient: chicken" in learned_block(first.requests[0])
    forget_learned(conn, 1, "ingredient", "chicken", now=T2)
    second = RecordingFake(fresh(1))
    generate(conn, second, AFTER)
    for request in second.requests:
        assert "chicken" not in learned_block(request)
        assert "likes cuisine: teriyaki" in learned_block(request)


def test_a_forgotten_preference_is_no_longer_sent_in_reroll(conn: sqlite3.Connection) -> None:
    learn_chicken(conn)
    generate(conn, RecordingFake(fresh(0)))
    with_it = RecordingFake([plain_batch(20, 1)])
    reroll_option(conn, with_it, CAT, 1, first_lunch(conn, NEXT), now=NOW)
    assert "likes ingredient: chicken" in learned_block(with_it.requests[0])
    forget_learned(conn, 1, "ingredient", "chicken", now=T2)
    without = RecordingFake([plain_batch(21, 1)])
    reroll_option(conn, without, CAT, 1, first_lunch(conn, NEXT), now=NOW)
    assert "chicken" not in learned_block(without.requests[0])


def test_the_note_text_is_never_sent(conn: sqlite3.Connection) -> None:
    learn_chicken(conn)
    llm = RecordingFake([*fresh(0), plain_batch(20, 1)])
    generate(conn, llm)
    reroll_option(conn, llm, CAT, 1, first_lunch(conn, NEXT), now=NOW)
    assert len(llm.requests) == 3
    for request in llm.requests:
        everything = request.system + "".join(str(m["content"]) for m in request.messages)
        assert NOTE not in everything
        assert "larger meal" not in everything
        assert "likes ingredient: chicken" in everything


def test_the_system_prompt_does_not_change_with_learning(conn: sqlite3.Connection) -> None:
    before = RecordingFake(fresh(0))
    generate(conn, before)
    learn_chicken(conn)
    after = RecordingFake(fresh(1))
    generate(conn, after, AFTER)
    assert {r.system for r in before.requests} == {r.system for r in after.requests}


# AC-5: a disliked meal is not offered again within the repeat tolerance.


def dislike_first_lunch(conn: sqlite3.Connection) -> str:
    option_id = picked(conn)[0]
    rate(conn, option_id, "dislike")
    name = conn.execute(
        "SELECT json_extract(data, '$.name') AS n FROM slate_options WHERE id = ?", (option_id,)
    ).fetchone()["n"]
    return str(name)


def test_a_disliked_meal_is_in_the_avoid_list_next_week(conn: sqlite3.Connection) -> None:
    name = dislike_first_lunch(conn)
    llm = RecordingFake(fresh(0))
    generate(conn, llm)
    avoid = str(llm.requests[0].messages[0]["content"]).split("Options to avoid")[1]
    assert f"- {name}" in avoid.split("Options that were rejected")[0]
    assert f"dislikes dish: {name}" in learned_block(llm.requests[0])


def test_a_draft_equal_to_a_disliked_meal_is_rejected_and_topped_up(
    conn: sqlite3.Connection,
) -> None:
    name = dislike_first_lunch(conn)
    same_name = option(8, name=name.upper())
    same_ids = option(0, name="Quite another name")  # the disliked meal's ingredient set
    llm = RecordingFake(
        [
            batch(same_name, same_ids, option(9)),
            plain_batch(10, 2),
            plain_batch(48, 3),
        ]
    )
    view = generate(conn, llm, lunch_count=3, dinner_count=3)
    names = [s.draft.name for s in view.options[MealType.lunch]]
    assert names == ["Test meal number 9", "Test meal number 10", "Test meal number 11"]
    rejected = str(llm.requests[1].messages[0]["content"]).split("Options that were rejected")[1]
    assert "offered recently" in rejected


def test_with_no_repeat_tolerance_the_meal_is_not_blocked_but_is_sent(
    conn: sqlite3.Connection,
) -> None:
    name = dislike_first_lunch(conn)
    save_profile(conn, 1, DEFAULT_PROFILE.model_copy(update={"repeat_after_weeks": 0}), now=T1)
    llm = RecordingFake([batch(option(0, name=name)), plain_batch(DINNER_START, 1)])
    view = generate(conn, llm, lunch_count=1, dinner_count=1)
    assert view.options[MealType.lunch][0].draft.name == name
    assert f"dislikes dish: {name}" in learned_block(llm.requests[0])


def test_at_the_edge_of_the_window_the_meal_is_not_blocked(conn: sqlite3.Connection) -> None:
    name = dislike_first_lunch(conn)
    llm = RecordingFake([batch(option(0, name=name)), plain_batch(DINNER_START, 1)])
    view = generate(conn, llm, EDGE, lunch_count=1, dinner_count=1)
    assert view.options[MealType.lunch][0].draft.name == name
    assert len(llm.requests) == 2


def test_the_last_week_inside_the_window_still_blocks_it(conn: sqlite3.Connection) -> None:
    name = dislike_first_lunch(conn)
    llm = RecordingFake(
        [batch(option(0, name=name)), plain_batch(9, 1), plain_batch(DINNER_START, 1)]
    )
    view = generate(conn, llm, AFTER, lunch_count=1, dinner_count=1)
    assert view.options[MealType.lunch][0].draft.name == "Test meal number 9"


def test_a_disliked_meal_is_rejected_on_reroll(conn: sqlite3.Connection) -> None:
    name = dislike_first_lunch(conn)
    generate(conn, RecordingFake(fresh(0)))
    llm = RecordingFake([batch(option(0, name=name)), plain_batch(25, 1)])
    view = reroll_option(conn, llm, CAT, 1, first_lunch(conn, NEXT), now=NOW)
    assert view.options[MealType.lunch][0].draft.name == "Test meal number 25"  # type: ignore[union-attr]  # the slot is a MealOption here
    assert len(llm.requests) == 2


# AC-6: exclusions always win.


def learn_peanuts(conn: sqlite3.Connection) -> None:
    save_profile(
        conn,
        1,
        DEFAULT_PROFILE.model_copy(update={"exclusions": frozenset({ExclusionTerm.peanuts})}),
        now=T0,
    )
    peanuts = {"tags": [{"direction": "likes", "kind": "ingredient", "subject": "peanuts"}]}
    rate(conn, picked(conn)[1], "like", "peanutty", now=T1, llm=FakeLLMClient([peanuts]))


def peanut_responses() -> list[Any]:
    with_peanuts = option(20, extra=[("peanut_butter", 1, "tbsp")])
    return [batch(with_peanuts, option(21)), plain_batch(22, 1), plain_batch(DINNER_START, 2)]


@pytest.mark.parametrize("pinned", [False, True])
def test_an_excluded_food_is_not_sent_and_not_stored(
    conn: sqlite3.Connection, pinned: bool
) -> None:
    learn_peanuts(conn)
    if pinned:
        pin_learned(conn, 1, "ingredient", "peanuts", "likes", now=T2)
    llm = RecordingFake(peanut_responses())
    view = generate(conn, llm, lunch_count=2, dinner_count=2)
    for request in llm.requests:
        assert "peanut" not in learned_block(request).lower()
    assert "peanut_butter" not in str(
        conn.execute("SELECT group_concat(data) FROM slate_options").fetchone()[0]
    )
    assert [s.draft.name for s in view.options[MealType.lunch]] == [
        "Test meal number 21",
        "Test meal number 22",
    ]
    assert len(llm.requests) == 3  # the peanut draft was rejected and topped up
