import sqlite3
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from mealplanner.db.connection import connect
from mealplanner.learning.errors import FeedbackInputError, InvalidRatingError, NoteTooLongError
from mealplanner.learning.feedback import (
    NOTE_MAX,
    confirmed_weeks,
    load_week_feedback,
    save_feedback,
    weeks_to_rate,
)
from mealplanner.llm.client import LLMClient
from mealplanner.llm.errors import LLMUnavailableError
from mealplanner.planning.errors import OptionNotFoundError
from mealplanner.planning.selection import confirm_selection, pick_option, reopen_selection
from mealplanner.profile.models import DEFAULT_PROFILE
from mealplanner.profile.store import save_profile
from tests.unit.planning.slate_support import CAT, NOW, WEEK, migrated
from tests.unit.planning.test_selection_picks import NO_SOY, add_second_user, ids, make_slate

T0 = NOW + timedelta(minutes=10)
T1 = T0 + timedelta(hours=1)
T2 = T0 + timedelta(hours=2)


class Down:
    """A model that is unreachable: a new note is saved as not summarized."""

    def __init__(self) -> None:
        self.calls = 0

    def generate(self, **_: Any) -> Any:
        self.calls += 1
        raise LLMUnavailableError("down")


def picked(conn: sqlite3.Connection) -> list[int]:
    return [*ids(conn, "lunch")[:2], ids(conn, "dinner")[0]]


def rate(
    conn: sqlite3.Connection,
    option_id: int,
    rating: str,
    note: str | None = None,
    *,
    now: datetime = T0,
    user_id: int = 1,
    week: date = WEEK,
    llm: LLMClient | None = None,
) -> None:
    save_feedback(conn, llm or Down(), user_id, week, option_id, rating, note, now=now)


def row(conn: sqlite3.Connection, option_id: int, user_id: int = 1) -> sqlite3.Row | None:
    found: sqlite3.Row | None = conn.execute(
        "SELECT * FROM meal_feedback WHERE user_id = ? AND slate_option_id = ?",
        (user_id, option_id),
    ).fetchone()
    return found


def add_tag(conn: sqlite3.Connection, feedback_id: int) -> None:
    conn.execute(
        "INSERT INTO note_tags (feedback_id, user_id, position, direction, kind, subject, "
        "edited, recorded_at) VALUES (?, 1, 1, 'likes', 'ingredient', 'chicken', 0, ?)",
        (feedback_id, "2026-11-01T12:00:00Z"),
    )
    conn.commit()


def tag_count(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM note_tags").fetchone()[0])


def count(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM meal_feedback").fetchone()[0])


# --- storing ------------------------------------------------------------------------------


def test_like_with_a_note_is_stored_with_its_week(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", "Loved the sauce")
    stored = row(conn, option_id)
    assert stored is not None
    assert (stored["rating"], stored["note"], stored["note_status"]) == (
        "like",
        "Loved the sauce",
        "not_summarized",
    )
    week = conn.execute(
        "SELECT s.week_start FROM meal_feedback f JOIN slate_options o ON o.id = f.slate_option_id "
        "JOIN slates s ON s.id = o.slate_id WHERE f.id = ?",
        (stored["id"],),
    ).fetchone()
    assert week["week_start"] == WEEK.isoformat()
    loaded = load_week_feedback(conn, CAT, 1, WEEK)
    assert loaded is not None
    meal = next(m for m in loaded.items if m.option_id == option_id)
    assert meal.feedback is not None
    assert (meal.feedback.rating, meal.feedback.note) == ("like", "Loved the sauce")


def test_like_without_a_note_is_no_note(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like")
    stored = row(conn, option_id)
    assert stored is not None
    assert (stored["note"], stored["note_status"]) == ("", "no_note")


def test_a_row_with_no_rating_fails_at_the_database(conn: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO meal_feedback (user_id, slate_option_id, rating, note, note_status, "
            "rated_at, updated_at) VALUES (1, ?, NULL, 'x', 'no_note', 'a', 'a')",
            (picked(conn)[0],),
        )


def test_none_with_a_note_on_an_unrated_meal_writes_nothing(conn: sqlite3.Connection) -> None:
    rate(conn, picked(conn)[0], "none", "a note without a rating")
    assert count(conn) == 0


def test_none_clears_the_row_the_note_and_the_tags(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", "good")
    stored = row(conn, option_id)
    assert stored is not None
    add_tag(conn, stored["id"])
    rate(conn, option_id, "none", "ignored text")
    assert row(conn, option_id) is None
    assert tag_count(conn) == 0


def test_none_ignores_a_too_long_note(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", "good")
    rate(conn, option_id, "none", "x" * 501)
    assert row(conn, option_id) is None


def test_none_with_no_stored_row_writes_nothing(conn: sqlite3.Connection) -> None:
    rate(conn, picked(conn)[0], "none")
    assert count(conn) == 0


def test_resaving_overwrites_so_there_is_one_row(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", "first")
    rate(conn, option_id, "like", "second", now=T1)
    assert count(conn) == 1
    stored = row(conn, option_id)
    assert stored is not None
    assert stored["note"] == "second"


def test_switching_keeps_an_unchanged_note_its_status_and_tags(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", "the note")
    stored = row(conn, option_id)
    assert stored is not None
    conn.execute(
        "UPDATE meal_feedback SET note_status = 'summarized' WHERE id = ?", (stored["id"],)
    )
    add_tag(conn, stored["id"])
    rate(conn, option_id, "dislike", "the note", now=T1)
    after = row(conn, option_id)
    assert after is not None
    assert (after["rating"], after["note"], after["note_status"]) == (
        "dislike",
        "the note",
        "summarized",
    )
    assert tag_count(conn) == 1


def test_a_rating_tap_with_an_edited_note_saves_it_and_drops_the_tags(
    conn: sqlite3.Connection,
) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", "the note")
    stored = row(conn, option_id)
    assert stored is not None
    conn.execute(
        "UPDATE meal_feedback SET note_status = 'summarized' WHERE id = ?", (stored["id"],)
    )
    add_tag(conn, stored["id"])
    rate(conn, option_id, "dislike", "edited note", now=T1)
    after = row(conn, option_id)
    assert after is not None
    assert (after["note"], after["note_status"]) == ("edited note", "not_summarized")
    assert tag_count(conn) == 0


def test_an_emptied_note_is_no_note_and_drops_the_tags(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", "the note")
    stored = row(conn, option_id)
    assert stored is not None
    add_tag(conn, stored["id"])
    rate(conn, option_id, "like", "   \n ", now=T1)
    after = row(conn, option_id)
    assert after is not None
    assert (after["note"], after["note_status"]) == ("", "no_note")
    assert tag_count(conn) == 0


def test_note_none_keeps_the_stored_note_and_tags(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", "the note")
    stored = row(conn, option_id)
    assert stored is not None
    add_tag(conn, stored["id"])
    rate(conn, option_id, "dislike", None, now=T1)
    after = row(conn, option_id)
    assert after is not None
    assert (after["rating"], after["note"]) == ("dislike", "the note")
    assert tag_count(conn) == 1


# --- rated_at -----------------------------------------------------------------------------


def stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_rated_at_is_set_on_creation(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", now=T0)
    stored = row(conn, option_id)
    assert stored is not None
    assert (stored["rated_at"], stored["updated_at"]) == (stamp(T0), stamp(T0))


def test_rated_at_is_kept_by_a_note_edit_and_a_resave(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", "one", now=T0)
    rate(conn, option_id, "like", "two", now=T1)
    rate(conn, option_id, "like", "two", now=T2)
    stored = row(conn, option_id)
    assert stored is not None
    assert stored["rated_at"] == stamp(T0)
    assert stored["updated_at"] == stamp(T2)


def test_rated_at_moves_when_the_rating_switches(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", now=T0)
    rate(conn, option_id, "dislike", now=T1)
    stored = row(conn, option_id)
    assert stored is not None
    assert stored["rated_at"] == stamp(T1)


def test_a_new_like_after_a_clear_has_the_later_rated_at(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", now=T0)
    rate(conn, option_id, "none", now=T1)
    rate(conn, option_id, "like", now=T2)
    stored = row(conn, option_id)
    assert stored is not None
    assert stored["rated_at"] == stamp(T2)


def test_ids_are_never_reused(conn: sqlite3.Connection) -> None:
    newest = picked(conn)[-1]
    rate(conn, newest, "like", now=T0)
    first = row(conn, newest)
    assert first is not None
    rate(conn, newest, "none", now=T1)
    rate(conn, newest, "like", now=T2)
    again = row(conn, newest)
    assert again is not None
    assert again["id"] > first["id"]


# --- the note and the rating are validated -------------------------------------------------


def test_a_note_of_500_is_accepted_and_501_is_refused(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    assert NOTE_MAX == 500
    rate(conn, option_id, "like", "x" * 500)
    with pytest.raises(NoteTooLongError):
        rate(conn, option_id, "dislike", "x" * 501, now=T1)
    stored = row(conn, option_id)
    assert stored is not None
    assert (stored["rating"], stored["note"]) == ("like", "x" * 500)


def test_a_too_long_note_is_refused_with_dislike_too(conn: sqlite3.Connection) -> None:
    with pytest.raises(NoteTooLongError):
        rate(conn, picked(conn)[0], "dislike", "x" * 501)
    assert count(conn) == 0


def test_whitespace_only_counts_as_empty(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", " " * 600)
    stored = row(conn, option_id)
    assert stored is not None
    assert (stored["note"], stored["note_status"]) == ("", "no_note")


def test_the_note_is_trimmed_and_line_endings_normalized(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", "  one\r\ntwo\rthree\n ")
    stored = row(conn, option_id)
    assert stored is not None
    assert stored["note"] == "one\ntwo\nthree"


def test_the_length_limit_counts_normalized_line_endings(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", "\r\n".join(["x" * 49] * 10))  # 10 * 49 + 9 = 499
    assert row(conn, option_id) is not None


@pytest.mark.parametrize("bad", ["", "love", "LIKE", "indifferent", "Like "])
def test_a_bad_rating_is_refused(conn: sqlite3.Connection, bad: str) -> None:
    with pytest.raises(InvalidRatingError):
        rate(conn, picked(conn)[0], bad)
    assert count(conn) == 0


def test_the_input_errors_share_a_base() -> None:
    assert issubclass(InvalidRatingError, FeedbackInputError)
    assert issubclass(NoteTooLongError, FeedbackInputError)


# --- which meals can be rated --------------------------------------------------------------


def test_an_option_skipped_in_the_confirmation_is_refused(conn: sqlite3.Connection) -> None:
    skipped = ids(conn, "lunch")[5]
    with pytest.raises(OptionNotFoundError):
        rate(conn, skipped, "like")
    assert count(conn) == 0


def test_a_replaced_option_is_refused(conn: sqlite3.Connection) -> None:
    replaced = ids(conn, "lunch")[5]
    conn.execute(
        "UPDATE slate_options SET replaced_at = '2026-11-01T12:00:00Z' WHERE id = ?", (replaced,)
    )
    conn.commit()
    with pytest.raises(OptionNotFoundError):
        rate(conn, replaced, "like")


def test_an_option_of_a_reopened_week_is_refused(conn: sqlite3.Connection) -> None:
    reopen_selection(conn, 1, WEEK, now=T0)
    with pytest.raises(OptionNotFoundError):
        rate(conn, picked(conn)[0], "like")


def test_a_meal_dropped_by_a_second_confirmation_is_refused(conn: sqlite3.Connection) -> None:
    dropped = picked(conn)[0]
    reopen_selection(conn, 1, WEEK, now=T0)
    from mealplanner.planning.selection import unpick_option

    unpick_option(conn, 1, dropped, now=T0)
    confirm_selection(conn, CAT, 1, WEEK, now=T1)
    with pytest.raises(OptionNotFoundError):
        rate(conn, dropped, "like")


def test_an_option_of_another_user_is_refused(conn: sqlite3.Connection) -> None:
    add_second_user(conn)
    other = ids(conn, "lunch", 2)[0]
    pick_option(conn, CAT, 2, other, now=NOW)
    confirm_selection(conn, CAT, 2, WEEK, now=NOW)
    with pytest.raises(OptionNotFoundError):
        rate(conn, other, "like")
    assert count(conn) == 0


def test_an_unknown_id_is_refused(conn: sqlite3.Connection) -> None:
    with pytest.raises(OptionNotFoundError):
        rate(conn, 99999, "like")


def test_an_unconfirmed_or_unknown_week_is_refused(conn: sqlite3.Connection) -> None:
    with pytest.raises(OptionNotFoundError):
        rate(conn, picked(conn)[0], "like", week=date(2026, 11, 9))


def test_a_meal_that_no_longer_fits_can_still_be_rated(conn: sqlite3.Connection) -> None:
    save_profile(conn, 1, NO_SOY, now=T0)
    conn.execute("UPDATE slate_options SET data = REPLACE(data, 'dense', 'soy_sauce')")
    conn.commit()
    loaded = load_week_feedback(conn, CAT, 1, WEEK)
    assert loaded is not None
    assert loaded.unavailable
    target = loaded.unavailable[0]
    assert target.name
    rate(conn, target.option_id, "dislike", "was off")
    again = load_week_feedback(conn, CAT, 1, WEEK)
    assert again is not None
    found = next(m for m in again.unavailable if m.option_id == target.option_id)
    assert found.feedback is not None
    assert found.feedback.rating == "dislike"


# --- reading -------------------------------------------------------------------------------


def test_load_week_feedback_is_none_for_an_unconfirmed_week(conn: sqlite3.Connection) -> None:
    assert load_week_feedback(conn, CAT, 1, date(2026, 11, 9)) is None
    reopen_selection(conn, 1, WEEK, now=T0)
    assert load_week_feedback(conn, CAT, 1, WEEK) is None


def test_load_week_feedback_lists_the_picked_meals_in_plan_order(conn: sqlite3.Connection) -> None:
    loaded = load_week_feedback(conn, CAT, 1, WEEK)
    assert loaded is not None
    assert [m.option_id for m in loaded.items] == picked(conn)
    assert all(m.feedback is None and m.option is not None for m in loaded.meals)
    assert [m.meal_type.value for m in loaded.items] == ["lunch", "lunch", "dinner"]


def test_a_second_users_feedback_is_not_visible(conn: sqlite3.Connection) -> None:
    add_second_user(conn)
    other = ids(conn, "lunch", 2)[0]
    pick_option(conn, CAT, 2, other, now=NOW)
    confirm_selection(conn, CAT, 2, WEEK, now=NOW)
    rate(conn, other, "like", "theirs", user_id=2)
    rate(conn, picked(conn)[0], "dislike")
    mine = load_week_feedback(conn, CAT, 1, WEEK)
    theirs = load_week_feedback(conn, CAT, 2, WEEK)
    assert mine is not None
    assert theirs is not None
    assert [m.feedback.note for m in theirs.items if m.feedback] == ["theirs"]
    assert [m.feedback.rating for m in mine.items if m.feedback] == ["dislike"]
    assert [w.rated for w in confirmed_weeks(conn, 1)] == [1]
    assert [w.rated for w in confirmed_weeks(conn, 2)] == [1]


def test_confirmed_weeks_counts_meals_and_rated(conn: sqlite3.Connection) -> None:
    (week,) = confirmed_weeks(conn, 1)
    assert (week.week_start, week.meals, week.rated) == (WEEK, 3, 0)
    rate(conn, picked(conn)[0], "like")
    rate(conn, picked(conn)[1], "dislike")
    (week,) = confirmed_weeks(conn, 1)
    assert (week.meals, week.rated) == (3, 2)


def test_confirmed_weeks_skips_reopened_weeks_and_is_newest_first(
    conn: sqlite3.Connection,
) -> None:
    later = date(2026, 11, 9)
    make_slate_for(conn, later)
    assert [w.week_start for w in confirmed_weeks(conn, 1)] == [later, WEEK]
    reopen_selection(conn, 1, later, now=T0)
    assert [w.week_start for w in confirmed_weeks(conn, 1)] == [WEEK]


def make_slate_for(conn: sqlite3.Connection, week: date) -> None:
    from mealplanner.llm.fake import FakeLLMClient
    from mealplanner.planning.generate import generate_slate
    from tests.unit.planning.slate_support import plain_batch

    generate_slate(
        conn,
        FakeLLMClient([plain_batch(16, 8), plain_batch(48, 8)]),
        CAT,
        1,
        week_start=week,
        now=NOW,
        lunch_count=8,
        dinner_count=8,
    )
    first = conn.execute(
        "SELECT o.id FROM slate_options o JOIN slates s ON s.id = o.slate_id "
        "WHERE s.week_start = ? AND s.user_id = 1 ORDER BY o.id LIMIT 1",
        (week.isoformat(),),
    ).fetchone()
    pick_option(conn, CAT, 1, first["id"], now=NOW)
    confirm_selection(conn, CAT, 1, week, now=NOW)


# --- weeks to rate -------------------------------------------------------------------------


def test_a_week_started_today_counts(conn: sqlite3.Connection) -> None:
    assert weeks_to_rate(conn, 1, today=WEEK) == 1


def test_a_week_starting_tomorrow_does_not_count(conn: sqlite3.Connection) -> None:
    assert weeks_to_rate(conn, 1, today=WEEK - timedelta(days=1)) == 0


def test_the_window_is_14_days(conn: sqlite3.Connection) -> None:
    assert weeks_to_rate(conn, 1, today=WEEK + timedelta(days=14)) == 1
    assert weeks_to_rate(conn, 1, today=WEEK + timedelta(days=15)) == 0


def test_a_rated_week_does_not_count(conn: sqlite3.Connection) -> None:
    rate(conn, picked(conn)[0], "like")
    assert weeks_to_rate(conn, 1, today=WEEK) == 0
    rate(conn, picked(conn)[0], "none")
    assert weeks_to_rate(conn, 1, today=WEEK) == 1


def test_a_reopened_week_does_not_count(conn: sqlite3.Connection) -> None:
    reopen_selection(conn, 1, WEEK, now=T0)
    assert weeks_to_rate(conn, 1, today=WEEK) == 0


def test_a_week_with_no_meals_does_not_count(tmp_path: Path) -> None:
    c = connect(migrated(tmp_path))
    try:
        save_profile(c, 1, DEFAULT_PROFILE, now=NOW)
        make_slate(c)
        confirm_selection(c, CAT, 1, WEEK, now=NOW)
        assert [w.meals for w in confirmed_weeks(c, 1)] == [0]
        assert weeks_to_rate(c, 1, today=WEEK) == 0
    finally:
        c.close()


def test_two_weeks_to_rate(conn: sqlite3.Connection) -> None:
    make_slate_for(conn, date(2026, 11, 9))
    assert weeks_to_rate(conn, 1, today=date(2026, 11, 9)) == 2
    assert weeks_to_rate(conn, 1, today=WEEK) == 1


def test_weeks_to_rate_is_per_user(conn: sqlite3.Connection) -> None:
    add_second_user(conn)
    assert weeks_to_rate(conn, 2, today=WEEK) == 0
