"""Edit and remove the key points of a note (ADR 0038 "Editing tags").

Every function takes the user id and matches on it, so another user's id is simply not found.
An edit goes through ``NoteTag``, the one gate from user or model text into later prompts.
"""

import sqlite3
from datetime import date, datetime

from mealplanner.learning.errors import TagNotFoundError
from mealplanner.learning.models import TagLocation
from mealplanner.learning.schema import NoteTag
from mealplanner.planning.selection import _abort, _begin, _finish
from mealplanner.planning.store import _timestamp


def find_tag(conn: sqlite3.Connection, user_id: int, tag_id: int) -> TagLocation | None:
    """The week and meal of this user's key point, or None if it is not theirs."""
    found = conn.execute(
        "SELECT s.week_start AS week_start, f.slate_option_id AS option_id "
        "FROM note_tags t "
        "JOIN meal_feedback f ON f.id = t.feedback_id AND f.user_id = ? "
        "JOIN slate_options o ON o.id = f.slate_option_id AND o.user_id = ? "
        "JOIN slates s ON s.id = o.slate_id AND s.user_id = ? "
        "WHERE t.id = ? AND t.user_id = ?",
        (user_id, user_id, user_id, tag_id, user_id),
    ).fetchone()
    if found is None:
        return None
    return TagLocation(date.fromisoformat(found["week_start"]), int(found["option_id"]))


def edit_tag(
    conn: sqlite3.Connection, user_id: int, tag_id: int, tag: NoteTag, *, now: datetime
) -> None:
    """Replace a key point with the user's edit; it counts as edited from now on."""
    _begin(conn)
    try:
        changed = conn.execute(
            "UPDATE note_tags SET direction = ?, kind = ?, subject = ?, edited = 1, "
            "recorded_at = ? WHERE id = ? AND user_id = ?",
            (tag.direction, tag.kind, tag.subject, _timestamp(now), tag_id, user_id),
        ).rowcount
        if not changed:
            raise TagNotFoundError(f"no key point {tag_id}")
        _finish(conn)
    except BaseException:
        _abort(conn)
        raise


def delete_tag(conn: sqlite3.Connection, user_id: int, tag_id: int) -> None:
    """Remove one key point. The note stays summarized, with one point fewer."""
    _begin(conn)
    try:
        removed = conn.execute(
            "DELETE FROM note_tags WHERE id = ? AND user_id = ?", (tag_id, user_id)
        ).rowcount
        if not removed:
            raise TagNotFoundError(f"no key point {tag_id}")
        _finish(conn)
    except BaseException:
        _abort(conn)
        raise
