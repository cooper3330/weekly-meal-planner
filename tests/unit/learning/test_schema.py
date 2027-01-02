"""NoteTag and NoteTags: the one gate from model or user text into later prompts (ADR 0038)."""

from typing import Any

import pytest
from pydantic import ValidationError

from mealplanner.learning.schema import NoteTag, NoteTags


def tag(**over: Any) -> dict[str, Any]:
    return {"direction": "likes", "kind": "ingredient", "subject": "chicken", **over}


def test_zero_and_eight_tags_validate() -> None:
    assert NoteTags.model_validate({"tags": []}).tags == []
    eight = {"tags": [tag(subject=f"dish {i}") for i in range(8)]}
    assert len(NoteTags.model_validate(eight).tags) == 8


def test_nine_tags_are_rejected() -> None:
    with pytest.raises(ValidationError):
        NoteTags.model_validate({"tags": [tag(subject=f"dish {i}") for i in range(9)]})


def test_the_subject_is_normalized() -> None:
    assert NoteTag.model_validate(tag(subject="Teriyaki  ")).subject == "teriyaki"
    assert NoteTag.model_validate(tag(subject="  Olive   OIL ")).subject == "olive oil"
    assert NoteTag.model_validate(tag(subject="ＡＢＣ")).subject == "abc"  # NFKC, casefold


def test_accents_hyphens_and_apostrophes_are_accepted() -> None:
    for subject in ("jalapeño", "one-pot", "mom's stew", "5 spice"):
        assert NoteTag.model_validate(tag(subject=subject)).subject == subject


@pytest.mark.parametrize("extra", ["calories", "rating", "note"])
def test_an_extra_key_is_rejected_at_every_level(extra: str) -> None:
    with pytest.raises(ValidationError):
        NoteTag.model_validate(tag(**{extra: 1}))
    with pytest.raises(ValidationError):
        NoteTags.model_validate({"tags": [], extra: 1})
    with pytest.raises(ValidationError):
        NoteTags.model_validate({"tags": [tag(**{extra: 1})]})


@pytest.mark.parametrize(
    "over",
    [
        {"kind": "meal"},
        {"direction": "loves"},
        {"direction": "Likes"},
        {"subject": ""},
        {"subject": "   "},
        {"subject": "x" * 41},
    ],
)
def test_bad_values_are_rejected(over: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        NoteTag.model_validate(tag(**over))


def test_a_subject_of_40_is_accepted() -> None:
    assert len(NoteTag.model_validate(tag(subject="x" * 40)).subject) == 40


@pytest.mark.parametrize(
    "subject", ["a<b", "a>b", "a/b", "a:b", "a\nb", "a\tb", "spicy 🌶", "a_b", "a&b", "a,b"]
)
def test_forbidden_characters_are_rejected(subject: str) -> None:
    with pytest.raises(ValidationError):
        NoteTag.model_validate(tag(subject=subject))


def test_a_non_string_subject_is_rejected() -> None:
    with pytest.raises(ValidationError):
        NoteTag.model_validate(tag(subject=5))


def test_the_tag_is_immutable_data_with_a_fixed_class_name() -> None:
    assert NoteTags.__name__ == "NoteTags"
    assert NoteTags.model_config["extra"] == "forbid"
    assert NoteTag.model_config["extra"] == "forbid"
