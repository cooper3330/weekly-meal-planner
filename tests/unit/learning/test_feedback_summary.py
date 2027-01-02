"""Saving a note summarizes it with one model call; key points can be fixed (ADR 0038).

AC-1a (tags stored and shown with the note), AC-1b (a failed call keeps the feedback) and AC-7
(the model is a fake).
"""

import logging
import sqlite3
from typing import Any

import pytest

from mealplanner.learning.errors import NoteTooLongError, TagNotFoundError
from mealplanner.learning.feedback import load_week_feedback, resummarize
from mealplanner.learning.schema import NoteTag
from mealplanner.learning.tags import delete_tag, edit_tag, find_tag
from mealplanner.llm.errors import LLMConfigError, LLMOutputError, LLMUnavailableError
from mealplanner.llm.fake import FakeLLMClient
from mealplanner.planning.errors import OptionNotFoundError
from mealplanner.planning.selection import confirm_selection, pick_option
from tests.unit.learning.test_feedback import T0, T1, T2, Down, picked, rate, row
from tests.unit.planning.slate_support import CAT, NOW, WEEK
from tests.unit.planning.test_selection_picks import add_second_user, ids

TAGS = {
    "tags": [
        {"direction": "likes", "kind": "cuisine", "subject": "teriyaki"},
        {"direction": "likes", "kind": "ingredient", "subject": "chicken"},
    ]
}
NOTE = "really liked the teriyaki chicken in a larger meal"


def stamp(moment: Any) -> str:
    return str(moment.strftime("%Y-%m-%dT%H:%M:%SZ"))


def stored_tags(conn: sqlite3.Connection, user_id: int = 1) -> list[tuple[int, str, str, str]]:
    rows = conn.execute(
        "SELECT position, direction, kind, subject FROM note_tags WHERE user_id = ? "
        "ORDER BY feedback_id, position",
        (user_id,),
    ).fetchall()
    return [(r["position"], r["direction"], r["kind"], r["subject"]) for r in rows]


def test_ac_1a_a_new_note_is_summarized_once_and_its_tags_stored(conn: sqlite3.Connection) -> None:
    fake = FakeLLMClient([TAGS])
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", NOTE, llm=fake)
    assert len(fake.calls) == 1
    stored = row(conn, option_id)
    assert stored is not None
    assert (stored["note"], stored["note_status"]) == (NOTE, "summarized")
    assert stored_tags(conn) == [
        (1, "likes", "cuisine", "teriyaki"),
        (2, "likes", "ingredient", "chicken"),
    ]
    tag_rows = conn.execute("SELECT edited, recorded_at FROM note_tags").fetchall()
    assert {(r["edited"], r["recorded_at"]) for r in tag_rows} == {(0, stamp(T0))}


def test_the_call_carries_the_meal_the_rating_and_the_note(conn: sqlite3.Connection) -> None:
    fake = FakeLLMClient([{"tags": []}])
    rate(conn, picked(conn)[0], "dislike", NOTE, llm=fake)
    content = fake.calls[0].messages[0]["content"]
    assert isinstance(content, str)
    assert "Rating: Dislike" in content
    assert NOTE in content


def test_zero_tags_is_a_summary(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", "made on a Tuesday", llm=FakeLLMClient([{"tags": []}]))
    stored = row(conn, option_id)
    assert stored is not None
    assert stored["note_status"] == "summarized"
    assert stored_tags(conn) == []


@pytest.mark.parametrize(
    "error", [LLMOutputError("bad", []), LLMUnavailableError("down"), LLMConfigError("no port")]
)
def test_ac_1b_a_failed_call_keeps_the_rating_and_the_note(
    conn: sqlite3.Connection, error: Exception
) -> None:
    fake = FakeLLMClient([error, error, error])
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", NOTE, llm=fake)
    stored = row(conn, option_id)
    assert stored is not None
    assert (stored["rating"], stored["note"], stored["note_status"]) == (
        "like",
        NOTE,
        "not_summarized",
    )
    assert stored_tags(conn) == []


def test_invalid_output_keeps_the_note_not_summarized(conn: sqlite3.Connection) -> None:
    bad = {"tags": [{"direction": "likes", "kind": "meal", "subject": "x"}]}
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", NOTE, llm=FakeLLMClient([bad, bad, bad]))
    stored = row(conn, option_id)
    assert stored is not None
    assert stored["note_status"] == "not_summarized"


def test_a_switch_with_an_unchanged_note_makes_no_call_and_keeps_edited_tags(
    conn: sqlite3.Connection,
) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", NOTE, llm=FakeLLMClient([TAGS]))
    conn.execute("UPDATE note_tags SET subject = 'hen', edited = 1 WHERE position = 2")
    conn.commit()
    fake = FakeLLMClient([])
    rate(conn, option_id, "dislike", NOTE, now=T1, llm=fake)
    assert fake.calls == []
    assert [t[3] for t in stored_tags(conn)] == ["teriyaki", "hen"]


def test_resaving_the_same_note_makes_no_call(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", NOTE, llm=FakeLLMClient([TAGS]))
    fake = FakeLLMClient([])
    rate(conn, option_id, "like", NOTE, now=T1, llm=fake)
    assert fake.calls == []
    assert len(stored_tags(conn)) == 2


def test_a_failed_note_is_not_retried_by_a_resave(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", NOTE)
    fake = FakeLLMClient([])
    rate(conn, option_id, "like", NOTE, now=T1, llm=fake)
    assert fake.calls == []


def test_a_dislike_tap_with_edited_text_replaces_the_tags(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", NOTE, llm=FakeLLMClient([TAGS]))
    bland = {"tags": [{"direction": "dislikes", "kind": "style", "subject": "bland"}]}
    fake = FakeLLMClient([bland])
    rate(conn, option_id, "dislike", "too bland", now=T1, llm=fake)
    assert len(fake.calls) == 1
    assert stored_tags(conn) == [(1, "dislikes", "style", "bland")]


def test_a_changed_note_that_fails_leaves_no_old_tags(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", NOTE, llm=FakeLLMClient([TAGS]))
    rate(conn, option_id, "like", "different", now=T1)
    stored = row(conn, option_id)
    assert stored is not None
    assert stored["note_status"] == "not_summarized"
    assert stored_tags(conn) == []


def test_rating_none_makes_no_call_and_deletes_the_tags(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", NOTE, llm=FakeLLMClient([TAGS]))
    fake = FakeLLMClient([])
    rate(conn, option_id, "none", NOTE, now=T1, llm=fake)
    assert fake.calls == []
    assert stored_tags(conn) == []


def test_an_emptied_note_makes_no_call(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", NOTE, llm=FakeLLMClient([TAGS]))
    fake = FakeLLMClient([])
    rate(conn, option_id, "like", "", now=T1, llm=fake)
    assert fake.calls == []
    assert stored_tags(conn) == []


def test_a_rating_without_a_note_makes_no_call(conn: sqlite3.Connection) -> None:
    fake = FakeLLMClient([])
    rate(conn, picked(conn)[0], "like", None, llm=fake)
    assert fake.calls == []


def test_a_refused_note_makes_no_call(conn: sqlite3.Connection) -> None:
    fake = FakeLLMClient([])
    with pytest.raises(NoteTooLongError):
        rate(conn, picked(conn)[0], "like", "x" * 501, llm=fake)
    assert fake.calls == []


class Racing:
    """A model that, while it answers, clears the meal and rates it again with ``note``."""

    def __init__(self, conn: sqlite3.Connection, option_id: int, note: str | None) -> None:
        self.conn, self.option_id, self.note = conn, option_id, note

    def generate(self, *, output: type[Any], **_: Any) -> Any:
        rate(self.conn, self.option_id, "none", now=T1)
        rate(self.conn, self.option_id, "like", self.note, now=T2)
        return output.model_validate(TAGS)


def test_transaction_2_guard_a_recreated_row_gets_no_tags(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", NOTE, llm=Racing(conn, option_id, NOTE))
    stored = row(conn, option_id)
    assert stored is not None
    # the row was cleared and made again with the same note, so it is a new row (new id)
    assert stored["id"] > 1
    assert stored["note_status"] == "not_summarized"
    assert stored_tags(conn) == []


def test_transaction_2_guard_a_changed_note_gets_no_tags(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]

    class Editing:
        def generate(self, *, output: type[Any], **_: Any) -> Any:
            conn.execute(
                "UPDATE meal_feedback SET note = 'other' WHERE slate_option_id = ?", (option_id,)
            )
            conn.commit()
            return output.model_validate(TAGS)

    rate(conn, option_id, "like", "changed", now=T1, llm=Editing())
    stored = row(conn, option_id)
    assert stored is not None
    assert stored["note"] == "other"
    assert stored["note_status"] == "not_summarized"
    assert stored_tags(conn) == []


def test_a_second_users_tags_are_untouched(conn: sqlite3.Connection) -> None:
    add_second_user(conn)
    other = ids(conn, "lunch", 2)[0]
    pick_option(conn, CAT, 2, other, now=NOW)
    confirm_selection(conn, CAT, 2, WEEK, now=NOW)
    rate(conn, other, "like", NOTE, user_id=2, llm=FakeLLMClient([TAGS]))
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", "mine", llm=FakeLLMClient([{"tags": []}]))
    rate(conn, option_id, "none", now=T1)
    assert len(stored_tags(conn, 2)) == 2
    assert stored_tags(conn, 1) == []


def test_the_note_is_never_logged(
    conn: sqlite3.Connection, caplog: pytest.LogCaptureFixture
) -> None:
    secret = "zzsecretnotezz"
    bad = {"tags": [{"direction": "likes", "kind": "meal", "subject": secret}]}
    with caplog.at_level(logging.DEBUG):
        rate(conn, picked(conn)[0], "like", secret)
        rate(conn, picked(conn)[1], "like", secret, llm=FakeLLMClient([TAGS]))
        rate(conn, picked(conn)[2], "like", secret, llm=FakeLLMClient([bad, bad, bad]))
    assert caplog.records
    assert all(secret not in r.getMessage() for r in caplog.records)
    assert all(secret not in str(r.exc_info) for r in caplog.records)
    assert any("LLMUnavailableError" in r.getMessage() for r in caplog.records)
    assert any("LLMOutputError" in r.getMessage() for r in caplog.records)


# --- summarize again -----------------------------------------------------------------------


def test_summarize_again_stores_the_tags(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", NOTE)
    resummarize(conn, FakeLLMClient([TAGS]), 1, WEEK, option_id, now=T1)
    stored = row(conn, option_id)
    assert stored is not None
    assert stored["note_status"] == "summarized"
    assert len(stored_tags(conn)) == 2


def test_summarize_again_failing_again_changes_nothing(conn: sqlite3.Connection) -> None:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", NOTE)
    resummarize(conn, Down(), 1, WEEK, option_id, now=T1)
    stored = row(conn, option_id)
    assert stored is not None
    assert stored["note_status"] == "not_summarized"


def test_summarize_again_with_no_row_is_not_found(conn: sqlite3.Connection) -> None:
    with pytest.raises(OptionNotFoundError):
        resummarize(conn, FakeLLMClient([]), 1, WEEK, picked(conn)[0], now=T1)


def test_summarize_again_of_another_users_meal_is_not_found(conn: sqlite3.Connection) -> None:
    add_second_user(conn)
    other = ids(conn, "lunch", 2)[0]
    pick_option(conn, CAT, 2, other, now=NOW)
    confirm_selection(conn, CAT, 2, WEEK, now=NOW)
    rate(conn, other, "like", NOTE, user_id=2)
    with pytest.raises(OptionNotFoundError):
        resummarize(conn, FakeLLMClient([TAGS]), 1, WEEK, other, now=T1)


def test_summarize_again_does_nothing_for_a_summarized_or_empty_note(
    conn: sqlite3.Connection,
) -> None:
    first, second = picked(conn)[:2]
    rate(conn, first, "like", NOTE, llm=FakeLLMClient([TAGS]))
    rate(conn, second, "like")
    fake = FakeLLMClient([])
    resummarize(conn, fake, 1, WEEK, first, now=T1)
    resummarize(conn, fake, 1, WEEK, second, now=T1)
    assert fake.calls == []
    assert len(stored_tags(conn)) == 2


# --- editing and removing key points -------------------------------------------------------


def one_tag_id(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT id FROM note_tags ORDER BY id LIMIT 1").fetchone()[0])


def summarized(conn: sqlite3.Connection) -> int:
    option_id = picked(conn)[0]
    rate(conn, option_id, "like", NOTE, llm=FakeLLMClient([TAGS]))
    return option_id


def test_find_tag_gives_its_week_and_meal(conn: sqlite3.Connection) -> None:
    option_id = summarized(conn)
    found = find_tag(conn, 1, one_tag_id(conn))
    assert found is not None
    assert (found.week_start, found.option_id) == (WEEK, option_id)
    assert find_tag(conn, 1, 99999) is None


def test_find_tag_is_scoped_to_the_user(conn: sqlite3.Connection) -> None:
    summarized(conn)
    add_second_user(conn)
    assert find_tag(conn, 2, one_tag_id(conn)) is None


def test_an_edit_sets_edited_and_the_time(conn: sqlite3.Connection) -> None:
    summarized(conn)
    tag_id = one_tag_id(conn)
    edit_tag(conn, 1, tag_id, NoteTag(direction="dislikes", kind="dish", subject="Bowl"), now=T2)
    changed = conn.execute("SELECT * FROM note_tags WHERE id = ?", (tag_id,)).fetchone()
    assert (changed["direction"], changed["kind"], changed["subject"]) == (
        "dislikes",
        "dish",
        "bowl",
    )
    assert (changed["edited"], changed["recorded_at"]) == (1, stamp(T2))
    assert changed["position"] == 1


def test_an_edit_of_another_users_tag_is_refused(conn: sqlite3.Connection) -> None:
    summarized(conn)
    add_second_user(conn)
    with pytest.raises(TagNotFoundError):
        edit_tag(
            conn, 2, one_tag_id(conn), NoteTag(direction="likes", kind="dish", subject="x"), now=T2
        )
    assert stored_tags(conn)[0][3] == "teriyaki"


def test_an_edit_of_an_unknown_tag_is_refused(conn: sqlite3.Connection) -> None:
    with pytest.raises(TagNotFoundError):
        edit_tag(conn, 1, 5, NoteTag(direction="likes", kind="dish", subject="x"), now=T2)


def test_remove_deletes_one_tag_and_keeps_the_note_summarized(conn: sqlite3.Connection) -> None:
    option_id = summarized(conn)
    delete_tag(conn, 1, one_tag_id(conn))
    assert [t[3] for t in stored_tags(conn)] == ["chicken"]
    stored = row(conn, option_id)
    assert stored is not None
    assert stored["note_status"] == "summarized"


def test_remove_of_another_users_tag_is_refused(conn: sqlite3.Connection) -> None:
    summarized(conn)
    add_second_user(conn)
    with pytest.raises(TagNotFoundError):
        delete_tag(conn, 2, one_tag_id(conn))
    assert len(stored_tags(conn)) == 2


def test_the_loaded_week_carries_each_meals_tags(conn: sqlite3.Connection) -> None:
    option_id = summarized(conn)
    loaded = load_week_feedback(conn, CAT, 1, WEEK)
    assert loaded is not None
    meal = next(m for m in loaded.items if m.option_id == option_id)
    assert meal.feedback is not None
    assert [(t.id > 0, t.direction, t.kind, t.subject) for t in meal.feedback.tags] == [
        (True, "likes", "cuisine", "teriyaki"),
        (True, "likes", "ingredient", "chicken"),
    ]
