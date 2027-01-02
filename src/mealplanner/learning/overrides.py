"""Change and Remove of a learned preference (ADR 0039 "User control").

Every function takes the user id. A pin sets the direction the user chose; a forget sets
``forgotten_before`` and clears the pin, so evidence recorded up to then stops counting.
"""

import sqlite3
from datetime import datetime

from mealplanner.learning.models import Override
from mealplanner.planning.selection import _abort, _begin, _finish
from mealplanner.planning.store import _timestamp

KINDS = ("ingredient", "cuisine", "dish", "style")
DIRECTIONS = ("likes", "dislikes")

_ENSURE = (
    "INSERT INTO learned_overrides (user_id, kind, subject_key, updated_at) "
    "VALUES (?, ?, ?, ?) ON CONFLICT (user_id, kind, subject_key) DO NOTHING"
)
_WHERE = "WHERE user_id = ? AND kind = ? AND subject_key = ?"


def _check_kind(kind: str) -> None:
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}")


def pin_learned(
    conn: sqlite3.Connection, user_id: int, kind: str, key: str, direction: str, *, now: datetime
) -> None:
    """Make the record ``direction`` ("likes" or "dislikes") whatever the counts say."""
    _check_kind(kind)
    if direction not in DIRECTIONS:
        raise ValueError(f"direction must be likes or dislikes, not {direction!r}")
    stamp = _timestamp(now)
    _begin(conn)
    try:
        conn.execute(_ENSURE, (user_id, kind, key, stamp))
        conn.execute(
            f"UPDATE learned_overrides SET pinned_direction = ?, updated_at = ? {_WHERE}",
            (direction, stamp, user_id, kind, key),
        )
        _finish(conn)
    except BaseException:
        _abort(conn)
        raise


def forget_learned(
    conn: sqlite3.Connection, user_id: int, kind: str, key: str, *, now: datetime
) -> None:
    """Forget the evidence so far: it stops counting, and the pin is cleared."""
    _check_kind(kind)
    stamp = _timestamp(now)
    _begin(conn)
    try:
        conn.execute(_ENSURE, (user_id, kind, key, stamp))
        conn.execute(
            "UPDATE learned_overrides SET forgotten_before = ?, pinned_direction = NULL, "
            f"updated_at = ? {_WHERE}",
            (stamp, stamp, user_id, kind, key),
        )
        _finish(conn)
    except BaseException:
        _abort(conn)
        raise


def load_overrides(conn: sqlite3.Connection, user_id: int) -> list[Override]:
    rows = conn.execute(
        "SELECT kind, subject_key, pinned_direction, forgotten_before FROM learned_overrides "
        "WHERE user_id = ? ORDER BY id",
        (user_id,),
    ).fetchall()
    return [
        Override(r["kind"], r["subject_key"], r["pinned_direction"], r["forgotten_before"])
        for r in rows
    ]
