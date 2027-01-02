"""Change (pin) and Remove (forget) of a learned preference are stored per user (ADR 0039)."""

import sqlite3

import pytest

from mealplanner.learning.overrides import forget_learned, load_overrides, pin_learned
from tests.unit.learning.test_feedback import T0, T1, T2
from tests.unit.planning.test_selection_picks import add_second_user


def stored(conn: sqlite3.Connection) -> list[tuple[int, str, str, str | None, str | None, str]]:
    rows = conn.execute(
        "SELECT user_id, kind, subject_key, pinned_direction, forgotten_before, updated_at "
        "FROM learned_overrides ORDER BY id"
    ).fetchall()
    return [tuple(r) for r in rows]


def test_pin_stores_the_direction(conn: sqlite3.Connection) -> None:
    pin_learned(conn, 1, "ingredient", "chicken", "dislikes", now=T0)
    assert stored(conn) == [
        (1, "ingredient", "chicken", "dislikes", None, "2026-11-01T12:10:00Z"),
    ]


def test_pinning_again_updates_the_one_row(conn: sqlite3.Connection) -> None:
    pin_learned(conn, 1, "ingredient", "chicken", "dislikes", now=T0)
    pin_learned(conn, 1, "ingredient", "chicken", "likes", now=T1)
    (row,) = stored(conn)
    assert row[3] == "likes"


def test_forget_sets_the_time_and_clears_the_pin(conn: sqlite3.Connection) -> None:
    pin_learned(conn, 1, "dish", "soup", "likes", now=T0)
    forget_learned(conn, 1, "dish", "soup", now=T1)
    (row,) = stored(conn)
    assert (row[3], row[4]) == (None, "2026-11-01T13:10:00Z")


def test_a_pin_after_a_forget_keeps_the_forget_time(conn: sqlite3.Connection) -> None:
    forget_learned(conn, 1, "dish", "soup", now=T1)
    pin_learned(conn, 1, "dish", "soup", "dislikes", now=T2)
    (row,) = stored(conn)
    assert (row[3], row[4]) == ("dislikes", "2026-11-01T13:10:00Z")


def test_an_unknown_kind_or_direction_is_refused(conn: sqlite3.Connection) -> None:
    with pytest.raises(ValueError, match="unknown kind"):
        pin_learned(conn, 1, "mood", "soup", "likes", now=T0)
    with pytest.raises(ValueError, match="likes or dislikes"):
        pin_learned(conn, 1, "dish", "soup", "mixed", now=T0)
    with pytest.raises(ValueError, match="unknown kind"):
        forget_learned(conn, 1, "mood", "soup", now=T0)
    assert stored(conn) == []


def test_overrides_are_read_per_user(conn: sqlite3.Connection) -> None:
    add_second_user(conn)
    pin_learned(conn, 1, "dish", "soup", "likes", now=T0)
    pin_learned(conn, 2, "dish", "soup", "dislikes", now=T0)
    assert [o.pinned_direction for o in load_overrides(conn, 1)] == ["likes"]
    assert [o.pinned_direction for o in load_overrides(conn, 2)] == ["dislikes"]
