from typing import Any

import pytest

from mealplanner.learning.schema import NoteTag, NoteTags
from mealplanner.learning.summarize import summarize_note
from mealplanner.llm.errors import LLMOutputError
from mealplanner.llm.fake import FakeLLMClient


def t(direction: str, kind: str, subject: str) -> dict[str, str]:
    return {"direction": direction, "kind": kind, "subject": subject}


def run(tags: list[dict[str, str]], note: str = "a note") -> list[NoteTag]:
    fake = FakeLLMClient([{"tags": tags}])
    return summarize_note(fake, meal_name="Teriyaki chicken bowl", rating="like", note=note)


def test_the_example_note_gives_two_tags() -> None:
    fake = FakeLLMClient(
        [{"tags": [t("likes", "cuisine", "Teriyaki"), t("likes", "ingredient", "chicken")]}]
    )
    tags = summarize_note(
        fake,
        meal_name="Teriyaki chicken bowl",
        rating="like",
        note="really liked the teriyaki chicken in a larger meal",
    )
    assert [(x.direction, x.kind, x.subject) for x in tags] == [
        ("likes", "cuisine", "teriyaki"),
        ("likes", "ingredient", "chicken"),
    ]


def test_one_call_with_the_fixed_output_and_token_bound() -> None:
    fake = FakeLLMClient([{"tags": []}])
    assert summarize_note(fake, meal_name="Soup", rating="dislike", note="too bland") == []
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call.output is NoteTags
    assert call.max_tokens == 600
    assert "too bland" in call.messages[0]["content"]


def test_duplicates_are_dropped_keeping_the_first() -> None:
    tags = run(
        [
            t("likes", "ingredient", "chicken"),
            t("likes", "cuisine", "teriyaki"),
            t("likes", "ingredient", "Chicken"),
        ]
    )
    assert [x.subject for x in tags] == ["chicken", "teriyaki"]


def test_a_both_ways_pair_drops_both_tags() -> None:
    tags = run(
        [
            t("likes", "ingredient", "rice"),
            t("likes", "ingredient", "chicken"),
            t("dislikes", "ingredient", "rice"),
        ]
    )
    assert [x.subject for x in tags] == ["chicken"]


def test_the_same_subject_with_another_kind_is_not_a_conflict() -> None:
    tags = run([t("likes", "ingredient", "rice"), t("dislikes", "dish", "rice")])
    assert len(tags) == 2


def test_invalid_output_three_times_raises_after_three_attempts() -> None:
    bad: dict[str, Any] = {"tags": [t("likes", "meal", "x")]}
    fake = FakeLLMClient([bad, bad, bad, {"tags": []}])
    with pytest.raises(LLMOutputError):
        summarize_note(fake, meal_name="Soup", rating="like", note="n")
    assert len(fake._queue) == 1  # exactly three attempts were made
