"""The user's grocery check-offs, stored per confirmation (ADR 0032 Decision 7).

This is the user's own record of what they ticked, not a copy of the plan or of the list: the
list itself stays derived on read (ADR 0024). A new confirmation starts with nothing ticked.
Every query filters on ``user_id``.
"""

import sqlite3
from datetime import UTC, datetime


def checked_ids(conn: sqlite3.Connection, user_id: int, confirmation_id: int) -> frozenset[str]:
    rows = conn.execute(
        "SELECT ingredient_id FROM grocery_checks WHERE user_id = ? AND confirmation_id = ?",
        (user_id, confirmation_id),
    ).fetchall()
    return frozenset(r["ingredient_id"] for r in rows)


def set_checked(
    conn: sqlite3.Connection,
    user_id: int,
    confirmation_id: int,
    ingredient_id: str,
    checked: bool,
    *,
    now: datetime,
) -> None:
    """Set an item to the target state. Repeating a call changes nothing."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if checked:
        conn.execute(
            "INSERT OR IGNORE INTO grocery_checks"
            " (confirmation_id, user_id, ingredient_id, checked_at) VALUES (?, ?, ?, ?)",
            (
                confirmation_id,
                user_id,
                ingredient_id,
                now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            ),
        )
    else:
        conn.execute(
            "DELETE FROM grocery_checks"
            " WHERE user_id = ? AND confirmation_id = ? AND ingredient_id = ?",
            (user_id, confirmation_id, ingredient_id),
        )
    conn.commit()
