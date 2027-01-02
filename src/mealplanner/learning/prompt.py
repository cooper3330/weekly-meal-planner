"""Prompt text for the note summary (ADR 0008, 0038).

The templates live in ``prompts/``. Placeholders look like ``{{NAME}}`` and are filled in a
single pass, so text inserted into one placeholder is never read as another.
"""

import re
from collections.abc import Mapping
from pathlib import Path

_PROMPTS = Path(__file__).parent / "prompts"
_PLACEHOLDER = re.compile(r"\{\{([A-Z_]+)\}\}")
_NOTE_TAG = re.compile(r"<(?=\s*/?\s*user_note)", re.IGNORECASE)
_RATINGS = {"like": "Like", "dislike": "Dislike"}


def _fill(template: str, values: Mapping[str, str]) -> str:
    return _PLACEHOLDER.sub(lambda m: values[m.group(1)], template)


def _escape_note(text: str) -> str:
    """Make any ``<user_note>`` or closing tag in the text unable to close the block."""
    return _NOTE_TAG.sub("&lt;", text)


def build_note_system() -> str:
    return (_PROMPTS / "system.txt").read_text(encoding="utf-8")


def build_note_request(meal_name: str, rating: str, note: str) -> str:
    """One call's request. A note needs a rating, so ``rating`` is ``like`` or ``dislike``."""
    if rating not in _RATINGS:
        raise ValueError("a note is summarized only with a like or dislike rating")
    return _fill(
        (_PROMPTS / "request.txt").read_text(encoding="utf-8"),
        {
            "MEAL": " ".join(meal_name.split()),
            "RATING": _RATINGS[rating],
            "NOTE": _escape_note(note),
        },
    )
