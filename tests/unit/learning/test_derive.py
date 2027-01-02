"""Learned preferences are derived on read from ratings and note tags (ADR 0039).

AC-2 (no feedback, nothing learned), AC-6 (an exclusion always wins) and the counting rules.
"""

import sqlite3
from datetime import datetime, timedelta
from typing import Any

from mealplanner.learning.derive import (
    PROMPT_LINES_MAX,
    Evidence,
    Override,
    derive_learned,
    learned_prompt_lines,
    load_learned,
)
from mealplanner.learning.overrides import forget_learned, pin_learned
from mealplanner.learning.schema import NoteTag
from mealplanner.learning.tags import edit_tag
from mealplanner.llm.fake import FakeLLMClient
from mealplanner.nutrition.exclusions import ExclusionTerm
from mealplanner.planning.checks import meal_key
from mealplanner.profile.models import DEFAULT_PROFILE
from mealplanner.profile.store import save_profile
from tests.unit.learning.test_feedback import T0, T1, T2, picked, rate
from tests.unit.planning.slate_support import WEEK
from tests.unit.planning.test_selection_picks import add_second_user

NOTE = "really liked the teriyaki chicken in a larger meal"
T3 = T0 + timedelta(hours=3)
TAGS: dict[str, Any] = {
    "tags": [
        {"direction": "likes", "kind": "ingredient", "subject": "chicken"},
        {"direction": "likes", "kind": "cuisine", "subject": "teriyaki"},
    ]
}


def stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def ev(
    kind: str,
    label: str,
    direction: str,
    at: datetime = T0,
    *,
    from_note: bool = False,
) -> Evidence:
    return Evidence(
        kind=kind,
        key=meal_key(label),
        label=label,
        direction=direction,
        recorded_at=stamp(at),
        meal="Teriyaki chicken bowl",
        week_start=WEEK,
        from_note=from_note,
    )


def over(
    kind: str, key: str, pinned: str | None = None, before: datetime | None = None
) -> Override:
    return Override(kind, key, pinned, stamp(before) if before else None)


# --- pure derivation ----------------------------------------------------------------------


def test_ac_2_no_evidence_gives_nothing() -> None:
    assert derive_learned([], [], []) == []


def test_a_like_gives_one_dish_record_with_one_item() -> None:
    (record,) = derive_learned([ev("dish", "Teriyaki chicken bowl", "likes")], [], [])
    assert (record.kind, record.key, record.label) == (
        "dish",
        "teriyaki chicken bowl",
        "Teriyaki chicken bowl",
    )
    assert (record.direction, record.status, record.likes, record.dislikes) == (
        "likes",
        "used",
        1,
        0,
    )
    assert len(record.evidence) == 1
    assert learned_prompt_lines([record]) == ["likes dish: Teriyaki chicken bowl"]


def test_the_same_dish_under_two_spellings_is_one_record_with_two_items() -> None:
    items = [
        ev("dish", "Teriyaki Chicken Bowl", "likes", T0),
        ev("dish", "teriyaki chicken bowl", "likes", T1),
    ]
    (record,) = derive_learned(items, [], [])
    assert len(record.evidence) == 2
    assert record.label == "teriyaki chicken bowl"  # the newest evidence names it


def test_a_dish_and_its_note_tag_are_separate_records() -> None:
    items = [
        ev("dish", "Teriyaki chicken bowl", "likes"),
        ev("ingredient", "chicken", "likes", from_note=True),
    ]
    found = derive_learned(items, [], [])
    assert {(r.kind, r.key) for r in found} == {
        ("dish", "teriyaki chicken bowl"),
        ("ingredient", "chicken"),
    }


def test_kinds_aggregate_separately() -> None:
    items = [ev("dish", "teriyaki", "likes"), ev("cuisine", "teriyaki", "dislikes")]
    found = derive_learned(items, [], [])
    assert {(r.kind, r.direction) for r in found} == {("dish", "likes"), ("cuisine", "dislikes")}


def test_the_majority_decides_and_an_equal_count_is_mixed() -> None:
    two_one = [
        ev("ingredient", "rice", "likes", T0),
        ev("ingredient", "rice", "likes", T1),
        ev("ingredient", "rice", "dislikes", T2),
    ]
    (record,) = derive_learned(two_one, [], [])
    assert (record.direction, record.status, record.likes, record.dislikes) == (
        "likes",
        "used",
        2,
        1,
    )
    (mixed,) = derive_learned(two_one[1:], [], [])
    assert (mixed.direction, mixed.status) == ("mixed", "mixed")
    assert learned_prompt_lines([mixed]) == []


def test_a_pinned_direction_wins_over_the_counts() -> None:
    items = [ev("ingredient", "rice", "likes"), ev("ingredient", "rice", "likes", T1)]
    (record,) = derive_learned(items, [over("ingredient", "rice", "dislikes")], [])
    assert (record.direction, record.status, record.pinned) == ("dislikes", "used", True)
    assert (record.likes, record.dislikes) == (2, 0)


def test_a_pin_makes_a_mixed_record_used() -> None:
    items = [ev("ingredient", "rice", "likes"), ev("ingredient", "rice", "dislikes", T1)]
    (record,) = derive_learned(items, [over("ingredient", "rice", "likes")], [])
    assert (record.direction, record.status) == ("likes", "used")


def test_a_forget_drops_items_at_or_before_its_time() -> None:
    items = [ev("ingredient", "rice", "likes", T0), ev("ingredient", "rice", "likes", T1)]
    forget = [over("ingredient", "rice", None, T1)]
    assert derive_learned(items, forget, []) == []
    later = [*items, ev("ingredient", "rice", "dislikes", T2)]
    (back,) = derive_learned(later, forget, [])
    assert (back.direction, len(back.evidence)) == ("dislikes", 1)


def test_an_override_touches_only_its_own_kind_and_key() -> None:
    items = [ev("ingredient", "rice", "likes"), ev("dish", "rice", "likes")]
    (left,) = derive_learned(items, [over("ingredient", "rice", None, T1)], [])
    assert left.kind == "dish"


def test_ac_6_a_like_of_an_excluded_ingredient_conflicts() -> None:
    items = [ev("ingredient", "peanut", "likes", from_note=True)]
    (record,) = derive_learned(items, [], [ExclusionTerm.peanuts])
    assert (record.status, record.excluded) == ("conflicts", "Peanuts")
    assert learned_prompt_lines([record]) == []


def test_ac_6_a_pin_to_likes_keeps_the_conflict() -> None:
    items = [ev("ingredient", "peanuts", "dislikes")]
    (record,) = derive_learned(
        items, [over("ingredient", "peanuts", "likes")], [ExclusionTerm.peanuts]
    )
    assert (record.direction, record.status) == ("likes", "conflicts")


def test_ac_6_a_dislike_of_an_excluded_ingredient_is_used() -> None:
    items = [ev("ingredient", "peanuts", "dislikes")]
    (record,) = derive_learned(items, [], [ExclusionTerm.peanuts])
    assert (record.status, record.excluded) == ("used", None)


def test_the_conflict_matches_the_term_value_or_label_ignoring_a_trailing_s() -> None:
    found = derive_learned(
        [ev("ingredient", "eggs", "likes"), ev("ingredient", "tree nut", "likes")],
        [],
        [ExclusionTerm.egg, ExclusionTerm.tree_nuts],
    )
    assert {r.key: r.status for r in found} == {"eggs": "conflicts", "tree nut": "conflicts"}


def test_the_prompt_lines_cap_and_order() -> None:
    items = [ev("dish", f"dish {i:02d}", "likes") for i in range(45)]
    items += [ev("dish", "dish 44", "likes", T1), ev("style", "spicy", "dislikes")]
    lines = learned_prompt_lines(derive_learned(items, [], []))
    assert len(lines) == PROMPT_LINES_MAX == 40
    assert lines[0] == "likes dish: dish 44"  # two items come first
    assert lines[1] == "likes dish: dish 00"  # then kind, then key, among one-item records
    assert lines[-1] == "likes dish: dish 38"
    assert "dislikes style: spicy" not in lines  # kind "style" sorts after "dish"


def test_used_records_come_before_the_rest() -> None:
    items = [
        ev("ingredient", "a", "likes"),
        ev("ingredient", "a", "dislikes", T1),
        ev("ingredient", "b", "likes"),
    ]
    assert [r.key for r in derive_learned(items, [], [])] == ["b", "a"]


# --- gathered from the database -----------------------------------------------------------


def like_with_note(conn: sqlite3.Connection) -> int:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", NOTE, llm=FakeLLMClient([TAGS]))
    return option_id


def records(conn: sqlite3.Connection, user_id: int = 1) -> dict[tuple[str, str], Any]:
    return {(r.kind, r.key): r for r in load_learned(conn, user_id)}


def dish_key(conn: sqlite3.Connection) -> str:
    return next(key for kind, key in records(conn) if kind == "dish")


def test_ac_2_a_confirmed_week_with_no_feedback_learns_nothing(conn: sqlite3.Connection) -> None:
    assert load_learned(conn, 1) == []


def test_a_rated_meal_gives_a_dish_record_and_its_tags_give_the_rest(
    conn: sqlite3.Connection,
) -> None:
    like_with_note(conn)
    found = records(conn)
    key = dish_key(conn)
    assert set(found) == {("dish", key), ("ingredient", "chicken"), ("cuisine", "teriyaki")}
    assert found[("dish", key)].evidence[0].from_note is False
    chicken = found[("ingredient", "chicken")].evidence[0]
    assert (chicken.from_note, chicken.week_start) == (True, WEEK)
    assert chicken.meal == found[("dish", key)].label


def test_a_rating_without_a_note_is_a_dish_item_only(conn: sqlite3.Connection) -> None:
    rate(conn, picked(conn)[0], "dislike")
    (record,) = load_learned(conn, 1)
    assert (record.kind, record.direction) == ("dish", "dislikes")


def test_clearing_a_rating_removes_its_dish_and_tag_items(conn: sqlite3.Connection) -> None:
    option_id = like_with_note(conn)
    pin_learned(conn, 1, "ingredient", "chicken", "dislikes", now=T1)
    rate(conn, option_id, "none", now=T2)
    assert load_learned(conn, 1) == []


def test_a_forget_of_the_dish_survives_a_note_only_edit_and_a_resave(
    conn: sqlite3.Connection,
) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", now=T0)
    forget_learned(conn, 1, "dish", dish_key(conn), now=T1)
    assert load_learned(conn, 1) == []
    rate(conn, option_id, "like", "a note", now=T2)  # a note-only edit
    rate(conn, option_id, "like", "a note", now=T3)  # a re-save with the same Like
    assert load_learned(conn, 1) == []


def test_a_forgotten_dish_comes_back_after_a_switch(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", now=T0)
    forget_learned(conn, 1, "dish", dish_key(conn), now=T1)
    rate(conn, option_id, "dislike", now=T2)
    (record,) = load_learned(conn, 1)
    assert (record.direction, len(record.evidence)) == ("dislikes", 1)


def test_a_forgotten_dish_comes_back_when_cleared_and_liked_again(
    conn: sqlite3.Connection,
) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", now=T0)
    forget_learned(conn, 1, "dish", dish_key(conn), now=T1)
    rate(conn, option_id, "none", now=T1)
    rate(conn, option_id, "like", now=T2)
    (record,) = load_learned(conn, 1)
    assert (record.direction, len(record.evidence)) == ("likes", 1)


def test_a_forgotten_tag_stays_forgotten_after_a_switch(conn: sqlite3.Connection) -> None:
    option_id = like_with_note(conn)
    forget_learned(conn, 1, "ingredient", "chicken", now=T1)
    rate(conn, option_id, "dislike", now=T2)
    assert ("ingredient", "chicken") not in records(conn)


def test_an_edited_tag_after_a_forget_counts(conn: sqlite3.Connection) -> None:
    like_with_note(conn)
    forget_learned(conn, 1, "ingredient", "chicken", now=T1)
    row = conn.execute("SELECT id FROM note_tags WHERE subject = 'chicken'").fetchone()
    edit = NoteTag(direction="dislikes", kind="ingredient", subject="chicken")
    edit_tag(conn, 1, row["id"], edit, now=T2)
    assert records(conn)[("ingredient", "chicken")].direction == "dislikes"


def test_ac_6_a_liked_excluded_ingredient_conflicts_through_the_profile(
    conn: sqlite3.Connection,
) -> None:
    peanut = {"tags": [{"direction": "likes", "kind": "ingredient", "subject": "peanut"}]}
    rate(conn, picked(conn)[0], "like", NOTE, llm=FakeLLMClient([peanut]))
    profile = DEFAULT_PROFILE.model_copy(update={"exclusions": frozenset({ExclusionTerm.peanuts})})
    save_profile(conn, 1, profile, now=T3)
    assert records(conn)[("ingredient", "peanut")].status == "conflicts"


def test_another_users_evidence_and_overrides_are_never_read(conn: sqlite3.Connection) -> None:
    add_second_user(conn)
    like_with_note(conn)
    pin_learned(conn, 2, "ingredient", "chicken", "dislikes", now=T1)  # the other user's pin
    forget_learned(conn, 2, "cuisine", "teriyaki", now=T2)
    assert load_learned(conn, 2) == []
    found = records(conn)
    assert found[("ingredient", "chicken")].direction == "likes"
    assert ("cuisine", "teriyaki") in found
