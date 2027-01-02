"""Turn one note into short structured tags with one model call (ADR 0038)."""

from mealplanner.learning.prompt import build_note_request, build_note_system
from mealplanner.learning.schema import NoteTag, NoteTags
from mealplanner.llm.client import LLMClient

MAX_TOKENS = 600


def summarize_note(llm: LLMClient, *, meal_name: str, rating: str, note: str) -> list[NoteTag]:
    """The note's tags, in the model's order, after the domain checks.

    Duplicate tags are dropped. When the note gives the same ``(kind, subject)`` both ways it is
    ambiguous about it, so both tags are dropped. Raises the LLM errors; nothing is stored here.
    """
    result = llm.generate(
        system=build_note_system(),
        messages=[{"role": "user", "content": build_note_request(meal_name, rating, note)}],
        output=NoteTags,
        max_tokens=MAX_TOKENS,
    )
    directions: dict[tuple[str, str], set[str]] = {}
    for tag in result.tags:
        directions.setdefault((tag.kind, tag.subject), set()).add(tag.direction)
    seen: set[tuple[str, str, str]] = set()
    kept: list[NoteTag] = []
    for tag in result.tags:
        if len(directions[(tag.kind, tag.subject)]) > 1:
            continue
        key = (tag.direction, tag.kind, tag.subject)
        if key in seen:
            continue
        seen.add(key)
        kept.append(tag)
    return kept
