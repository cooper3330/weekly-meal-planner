"""Ratings and notes on the meals of a confirmed week (ADR 0038).

A row in ``meal_feedback`` exists only while its meal is rated, so a note can never exist
without a rating. A new or changed note is stored as ``not_summarized`` in the first transaction;
then one model call summarizes it, and a second transaction stores the tags only if the same row
still holds the same note. A failed call leaves the rating and the note saved.
"""

import logging
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from mealplanner.learning.errors import InvalidRatingError, NoteTooLongError
from mealplanner.learning.models import Feedback, StoredTag, WeekFeedback, WeekMeal, WeekSummary
from mealplanner.learning.schema import NoteTag
from mealplanner.learning.summarize import summarize_note
from mealplanner.llm.client import LLMClient
from mealplanner.llm.errors import LLMConfigError, LLMOutputError, LLMUnavailableError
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


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Pending:
    """A note that was stored as ``not_summarized`` and now needs its one model call."""

    feedback_id: int
    rating: str
    note: str
    meal_name: str


def _meal_name(conn: sqlite3.Connection, user_id: int, option_id: int) -> str:
    slot = conn.execute(
        "SELECT data FROM slate_options WHERE id = ? AND user_id = ?", (option_id, user_id)
    ).fetchone()
    return MealOptionDraft.model_validate_json(slot["data"]).name


def _store_tags(
    conn: sqlite3.Connection, user_id: int, pending: _Pending, tags: list[NoteTag], now: datetime
) -> None:
    """Transaction 2: only if the same row (by id) still holds the note that was summarized."""
    _begin(conn)
    try:
        same = conn.execute(
            "SELECT id FROM meal_feedback WHERE id = ? AND user_id = ? AND note = ?",
            (pending.feedback_id, user_id, pending.note),
        ).fetchone()
        if same is not None:
            _delete_tags(conn, user_id, pending.feedback_id)
            conn.executemany(
                "INSERT INTO note_tags (feedback_id, user_id, position, direction, kind, subject, "
                "edited, recorded_at) VALUES (?, ?, ?, ?, ?, ?, 0, ?)",
                [
                    (
                        pending.feedback_id,
                        user_id,
                        position,
                        tag.direction,
                        tag.kind,
                        tag.subject,
                        _timestamp(now),
                    )
                    for position, tag in enumerate(tags, start=1)
                ],
            )
            conn.execute(
                "UPDATE meal_feedback SET note_status = 'summarized' WHERE id = ?",
                (pending.feedback_id,),
            )
        _finish(conn)
    except BaseException:
        _abort(conn)
        raise


def _summarize(
    conn: sqlite3.Connection, llm: LLMClient, user_id: int, pending: _Pending, now: datetime
) -> None:
    """One model call for the stored note. A failure leaves it ``not_summarized``.

    Only the error type is logged, never the note.
    """
    try:
        tags = summarize_note(
            llm, meal_name=pending.meal_name, rating=pending.rating, note=pending.note
        )
    except (LLMOutputError, LLMUnavailableError, LLMConfigError) as error:
        logger.warning("Summarizing a note failed: %s", type(error).__name__)
        return
    _store_tags(conn, user_id, pending, tags, now)


def _write(
    conn: sqlite3.Connection,
    user_id: int,
    option_id: int,
    rating: str,
    text: str | None,
    stamp: str,
    stored: sqlite3.Row | None,
) -> _Pending | None:
    """Transaction 1's writes for a like or dislike. Returns the note to summarize, if any."""
    if stored is None:
        new_note = text or ""
        cursor = conn.execute(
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
        feedback_id = int(cursor.lastrowid or 0)
        changed = bool(new_note)
    else:
        feedback_id = int(stored["id"])
        old_note = str(stored["note"])
        new_note = old_note if text is None else text
        status = str(stored["note_status"])
        if not new_note:
            status = "no_note"
        elif new_note != old_note:
            status = "not_summarized"
        if new_note != old_note or not new_note:
            _delete_tags(conn, user_id, feedback_id)
        rated_at = stamp if rating != stored["rating"] else stored["rated_at"]
        conn.execute(
            "UPDATE meal_feedback SET rating = ?, note = ?, note_status = ?, rated_at = ?, "
            "updated_at = ? WHERE id = ?",
            (rating, new_note, status, rated_at, stamp, feedback_id),
        )
        changed = bool(new_note) and new_note != old_note
    if not changed:
        return None
    return _Pending(feedback_id, rating, new_note, _meal_name(conn, user_id, option_id))


def save_feedback(
    conn: sqlite3.Connection,
    llm: LLMClient,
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

    A new or changed note is stored first (transaction 1), then summarized with one call to
    ``llm`` and its tags stored (transaction 2). An unchanged note, a switch between like and
    dislike with an unchanged note, and ``none`` make no call. If the call fails, the rating and
    the note stay saved as ``not_summarized``.
    """
    if rating not in (*RATINGS, CLEAR):
        raise InvalidRatingError("The rating must be like, dislike or none.")
    text = normalize_note(note) if rating != CLEAR and note is not None else None
    pending: _Pending | None = None
    _begin(conn)
    try:
        if option_id not in _planned_ids(conn, user_id, week_start):
            raise OptionNotFoundError(f"option {option_id} is not planned for {week_start}")
        stored = conn.execute(
            "SELECT id, rating, note, note_status, rated_at FROM meal_feedback "
            "WHERE user_id = ? AND slate_option_id = ?",
            (user_id, option_id),
        ).fetchone()
        if rating != CLEAR:
            pending = _write(conn, user_id, option_id, rating, text, _timestamp(now), stored)
        elif stored is not None:
            _delete_tags(conn, user_id, int(stored["id"]))
            conn.execute("DELETE FROM meal_feedback WHERE id = ?", (stored["id"],))
        _finish(conn)
    except BaseException:
        _abort(conn)
        raise
    if pending is not None:
        _summarize(conn, llm, user_id, pending, now)


def resummarize(
    conn: sqlite3.Connection,
    llm: LLMClient,
    user_id: int,
    week_start: date,
    option_id: int,
    *,
    now: datetime,
) -> None:
    """Try again to summarize a note that is ``not_summarized``.

    Raises ``OptionNotFoundError`` when the meal is not planned in the week or has no feedback
    row. A note that is already summarized, or empty, is left as it is, so a stale second tap
    never replaces key points the user has edited.
    """
    if option_id not in _planned_ids(conn, user_id, week_start):
        raise OptionNotFoundError(f"option {option_id} is not planned for {week_start}")
    stored = conn.execute(
        "SELECT id, rating, note, note_status FROM meal_feedback "
        "WHERE user_id = ? AND slate_option_id = ?",
        (user_id, option_id),
    ).fetchone()
    if stored is None:
        raise OptionNotFoundError(f"option {option_id} has no feedback")
    if stored["note_status"] != "not_summarized" or not stored["note"]:
        return
    pending = _Pending(
        int(stored["id"]),
        str(stored["rating"]),
        str(stored["note"]),
        _meal_name(conn, user_id, option_id),
    )
    _summarize(conn, llm, user_id, pending, now)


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
    tag_rows: dict[int, list[StoredTag]] = {}
    for t in conn.execute(
        "SELECT t.id, t.feedback_id, t.direction, t.kind, t.subject, t.edited "
        "FROM note_tags t JOIN meal_feedback f ON f.id = t.feedback_id "
        f"WHERE t.user_id = ? AND f.user_id = ? AND f.slate_option_id IN ({marks}) "
        "ORDER BY t.feedback_id, t.position",
        (user_id, user_id, *wanted),
    ):
        tag_rows.setdefault(int(t["feedback_id"]), []).append(
            StoredTag(
                id=int(t["id"]),
                direction=str(t["direction"]),
                kind=str(t["kind"]),
                subject=str(t["subject"]),
                edited=bool(t["edited"]),
            )
        )
    stored = {
        int(r["slate_option_id"]): Feedback(
            id=int(r["id"]),
            rating=str(r["rating"]),
            note=str(r["note"]),
            note_status=str(r["note_status"]),
            rated_at=str(r["rated_at"]),
            updated_at=str(r["updated_at"]),
            tags=tuple(tag_rows.get(int(r["id"]), ())),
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
