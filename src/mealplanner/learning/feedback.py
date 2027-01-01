"""Ratings and notes on the meals of a confirmed week (ADR 0038).

A row in ``meal_feedback`` exists only while its meal is rated, so a note can never exist
without a rating. Nothing here calls the model or the network: a new or changed note is stored
as ``not_summarized``.
"""

import sqlite3
from datetime import date, datetime, timedelta

from mealplanner.learning.errors import InvalidRatingError, NoteTooLongError
from mealplanner.learning.models import Feedback, WeekFeedback, WeekMeal, WeekSummary
from mealplanner.nutrition.catalog import Catalog
from mealplanner.planning.errors import OptionNotFoundError
from mealplanner.planning.models import MealOption, MealType
from mealplanner.planning.schema import MealOptionDraft
from mealplanner.planning.selection import (
    _abort,
    _begin,
    _current_confirmation_id,
    _finish,
    get_confirmed_plan,
)
from mealplanner.planning.store import _timestamp

NOTE_MAX = 500
RATINGS = ("like", "dislike")
CLEAR = "none"
# A week is "to rate" while it started no more than this many days ago (ADR 0038).
RATE_WINDOW_DAYS = 14


def normalize_note(note: str) -> str:
    """Trimmed, with ``\\n`` line endings. Raises ``NoteTooLongError`` past ``NOTE_MAX``."""
    text = note.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > NOTE_MAX:
        raise NoteTooLongError(f"A note can be at most {NOTE_MAX} characters.")
    return text


def _planned_ids(conn: sqlite3.Connection, user_id: int, week_start: date) -> set[int]:
    """The options picked in the week's current confirmation; empty if it has none."""
    slate = conn.execute(
        "SELECT id FROM slates WHERE user_id = ? AND week_start = ?",
        (user_id, week_start.isoformat()),
    ).fetchone()
    if slate is None:
        return set()
    confirmation_id = _current_confirmation_id(conn, user_id, int(slate["id"]))
    if confirmation_id is None:
        return set()
    rows = conn.execute(
        "SELECT c.slate_option_id FROM confirmation_options c "
        "JOIN slate_options o ON o.id = c.slate_option_id "
        "WHERE c.confirmation_id = ? AND c.user_id = ? AND c.outcome = 'picked' AND o.user_id = ?",
        (confirmation_id, user_id, user_id),
    ).fetchall()
    return {int(r["slate_option_id"]) for r in rows}


def _delete_tags(conn: sqlite3.Connection, user_id: int, feedback_id: int) -> None:
    conn.execute(
        "DELETE FROM note_tags WHERE feedback_id = ? AND user_id = ?", (feedback_id, user_id)
    )


def save_feedback(
    conn: sqlite3.Connection,
    user_id: int,
    week_start: date,
    option_id: int,
    rating: str,
    note: str | None,
    *,
    now: datetime,
) -> None:
    """Rate a meal of the week's current confirmation, clear its rating, or save its note.

    ``rating`` is ``like``, ``dislike`` or ``none`` (clear: the row, its note and its tags go
    together, and the note is ignored). ``note`` is the submitted text, or None when the form
    had no note box, which keeps the stored note. Raises ``OptionNotFoundError`` for a meal that
    is not planned in the week's current confirmation, ``InvalidRatingError`` for another rating
    and ``NoteTooLongError`` for a note over the limit; nothing is saved then.
    """
    if rating not in (*RATINGS, CLEAR):
        raise InvalidRatingError("The rating must be like, dislike or none.")
    text = normalize_note(note) if rating != CLEAR and note is not None else None
    stamp = _timestamp(now)
    _begin(conn)
    try:
        if option_id not in _planned_ids(conn, user_id, week_start):
            raise OptionNotFoundError(f"option {option_id} is not planned for {week_start}")
        stored = conn.execute(
            "SELECT id, rating, note, note_status, rated_at FROM meal_feedback "
            "WHERE user_id = ? AND slate_option_id = ?",
            (user_id, option_id),
        ).fetchone()
        if rating == CLEAR:
            if stored is not None:
                _delete_tags(conn, user_id, int(stored["id"]))
                conn.execute("DELETE FROM meal_feedback WHERE id = ?", (stored["id"],))
        elif stored is None:
            new_note = text or ""
            conn.execute(
                "INSERT INTO meal_feedback (user_id, slate_option_id, rating, note, note_status, "
                "rated_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    user_id,
                    option_id,
                    rating,
                    new_note,
                    "not_summarized" if new_note else "no_note",
                    stamp,
                    stamp,
                ),
            )
        else:
            old_note = str(stored["note"])
            new_note = old_note if text is None else text
            status = str(stored["note_status"])
            if not new_note:
                status = "no_note"
            elif new_note != old_note:
                status = "not_summarized"
            if new_note != old_note or not new_note:
                _delete_tags(conn, user_id, int(stored["id"]))
            rated_at = stamp if rating != stored["rating"] else stored["rated_at"]
            conn.execute(
                "UPDATE meal_feedback SET rating = ?, note = ?, note_status = ?, rated_at = ?, "
                "updated_at = ? WHERE id = ?",
                (rating, new_note, status, rated_at, stamp, stored["id"]),
            )
        _finish(conn)
    except BaseException:
        _abort(conn)
        raise


def load_week_feedback(
    conn: sqlite3.Connection, catalog: Catalog, user_id: int, week_start: date
) -> WeekFeedback | None:
    """The week's planned meals with their feedback, or None unless the week is confirmed."""
    plan = get_confirmed_plan(conn, catalog, user_id, week_start)
    if plan is None:
        return None
    wanted = [m.option_id for m in plan.meals if m.option_id is not None]
    wanted += [u.option_id for u in plan.unavailable]
    marks = ",".join("?" * len(wanted))
    slots = {
        int(r["id"]): r
        for r in conn.execute(
            f"SELECT id, meal_type, position, data FROM slate_options "
            f"WHERE user_id = ? AND id IN ({marks})",
            (user_id, *wanted),
        )
    }
    stored = {
        int(r["slate_option_id"]): Feedback(
            id=int(r["id"]),
            rating=str(r["rating"]),
            note=str(r["note"]),
            note_status=str(r["note_status"]),
            rated_at=str(r["rated_at"]),
            updated_at=str(r["updated_at"]),
        )
        for r in conn.execute(
            f"SELECT id, slate_option_id, rating, note, note_status, rated_at, updated_at "
            f"FROM meal_feedback WHERE user_id = ? AND slate_option_id IN ({marks})",
            (user_id, *wanted),
        )
    }

    def meal(option_id: int, option: MealOption | None, reason: str | None) -> WeekMeal:
        slot = slots[option_id]
        return WeekMeal(
            option_id=option_id,
            name=MealOptionDraft.model_validate_json(slot["data"]).name,
            meal_type=MealType(slot["meal_type"]),
            position=int(slot["position"]),
            option=option,
            reason=reason,
            feedback=stored.get(option_id),
        )

    return WeekFeedback(
        week_start=week_start,
        confirmation_id=plan.confirmation_id,
        meals=[meal(m.option_id, m, None) for m in plan.meals if m.option_id is not None],
        unavailable=[meal(u.option_id, None, u.reason) for u in plan.unavailable],
    )


def confirmed_weeks(conn: sqlite3.Connection, user_id: int) -> list[WeekSummary]:
    """Every week that is confirmed now, newest first, with its meal and rated counts."""
    rows = conn.execute(
        "SELECT s.week_start AS week_start, "
        " (SELECT COUNT(*) FROM confirmation_options co "
        "   WHERE co.confirmation_id = c.id AND co.user_id = :u "
        "   AND co.outcome = 'picked') AS meals,"
        " (SELECT COUNT(*) FROM confirmation_options co "
        "   JOIN meal_feedback f ON f.slate_option_id = co.slate_option_id AND f.user_id = :u "
        "   WHERE co.confirmation_id = c.id AND co.user_id = :u AND co.outcome = 'picked') "
        "   AS rated "
        "FROM slates s "
        "JOIN selections sel ON sel.slate_id = s.id AND sel.user_id = :u "
        "JOIN selection_confirmations c ON c.selection_id = sel.id AND c.user_id = :u "
        "WHERE s.user_id = :u AND c.reopened_at IS NULL "
        "AND c.id = (SELECT MAX(c2.id) FROM selection_confirmations c2 "
        "            WHERE c2.selection_id = sel.id AND c2.user_id = :u) "
        "ORDER BY s.week_start DESC",
        {"u": user_id},
    ).fetchall()
    return [
        WeekSummary(
            week_start=date.fromisoformat(r["week_start"]),
            meals=int(r["meals"]),
            rated=int(r["rated"]),
        )
        for r in rows
    ]


def weeks_to_rate(conn: sqlite3.Connection, user_id: int, *, today: date) -> int:
    """Confirmed weeks that started within the last 14 days, have meals, and none rated."""
    earliest = today - timedelta(days=RATE_WINDOW_DAYS)
    return sum(
        1
        for w in confirmed_weeks(conn, user_id)
        if earliest <= w.week_start <= today and w.meals > 0 and w.rated == 0
    )
