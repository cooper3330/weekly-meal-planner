"""The structured output of the note summary, and the gate for a user's key-point edit (ADR 0038).

A ``NoteTag`` subject is the only text from the model or the user that reaches a later prompt, so
it is normalized and limited to letters, digits, spaces, hyphens and apostrophes. There is no
number, nutrition, rating or free-text field.
"""

import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SUBJECT_MAX = 40
TAGS_MAX = 8
_SPACES = re.compile(" +")


class NoteTag(BaseModel):
    """One taste point from a note: a direction, a kind and a short subject."""

    model_config = ConfigDict(extra="forbid")

    direction: Literal["likes", "dislikes"]
    kind: Literal["ingredient", "cuisine", "dish", "style"]
    subject: str

    @field_validator("subject")
    @classmethod
    def _normalize_subject(cls, value: str) -> str:
        text = unicodedata.normalize("NFKC", value).casefold()
        # Check before collapsing, so a newline or tab is refused and not turned into a space.
        for ch in text:
            if not (ch.isalnum() or ch in " -'"):
                raise ValueError("a subject has only letters, digits, spaces, hyphens, apostrophes")
        text = _SPACES.sub(" ", text).strip(" ")
        if not 1 <= len(text) <= SUBJECT_MAX:
            raise ValueError(f"a subject is 1 to {SUBJECT_MAX} characters")
        return text


class NoteTags(BaseModel):
    """The taste points a note states: likes and dislikes of ingredients, cuisines, dishes, styles."""

    model_config = ConfigDict(extra="forbid")

    tags: list[NoteTag] = Field(max_length=TAGS_MAX)
