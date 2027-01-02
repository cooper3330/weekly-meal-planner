"""Learned preferences, derived on read from ratings and note tags (ADR 0039).

``derive_learned`` is pure: evidence, the user's overrides and the exclusions in, records out.
``load_learned`` gathers the inputs for one user. Nothing is stored, so feedback applies right
away and a week with no feedback rows learns nothing. ``learned_prompt_lines`` is the one
function that decides what reaches the model, and the "Sent to the planner" box shows the same.
"""

import sqlite3
from collections.abc import Iterable
from datetime import date

from mealplanner.learning.models import Evidence, LearnedPreference, Override
from mealplanner.learning.overrides import load_overrides
from mealplanner.nutrition.exclusions import ExclusionTerm
from mealplanner.planning.checks import meal_key
from mealplanner.planning.schema import MealOptionDraft
from mealplanner.profile.store import get_exclusions

PROMPT_LINES_MAX = 40

__all__ = [
    "PROMPT_LINES_MAX",
    "Evidence",
    "LearnedPreference",
    "Override",
    "derive_learned",
    "learned_prompt_lines",
    "load_learned",
]


def _stem(key: str) -> str:
    """A key with one trailing "s" ignored, so "peanut" meets Peanuts."""
    return key.removesuffix("s")


def _excluded_label(key: str, exclusions: Iterable[ExclusionTerm]) -> str | None:
    stem = _stem(key)
    for term in exclusions:
        if stem in (_stem(meal_key(term.value)), _stem(meal_key(term.label))):
            return term.label
    return None


def derive_learned(
    evidence: Iterable[Evidence],
    overrides: Iterable[Override],
    exclusions: Iterable[ExclusionTerm],
) -> list[LearnedPreference]:
    """Group the evidence by ``(kind, key)`` and decide each record's direction and status.

    Evidence recorded at or before a record's ``forgotten_before`` does not count. The direction
    is the pinned one, else the majority (an equal count is ``mixed``). A ``likes`` record whose
    key is an excluded term is ``conflicts``, pinned or not. Used records come first, the most
    evidence first, then by kind and key.
    """
    terms = tuple(exclusions)
    by_group = {(o.kind, o.key): o for o in overrides}
    groups: dict[tuple[str, str], list[Evidence]] = {}
    for item in evidence:
        override = by_group.get((item.kind, item.key))
        if override and override.forgotten_before and item.recorded_at <= override.forgotten_before:
            continue
        groups.setdefault((item.kind, item.key), []).append(item)

    records = []
    for (kind, key), items in groups.items():
        items.sort(key=lambda e: e.recorded_at)  # stable: oldest first, newest last
        likes = sum(1 for e in items if e.direction == "likes")
        dislikes = len(items) - likes
        override = by_group.get((kind, key))
        pinned = override.pinned_direction if override else None
        if pinned:
            direction = pinned
        elif likes == dislikes:
            direction = "mixed"
        else:
            direction = "likes" if likes > dislikes else "dislikes"
        excluded = _excluded_label(key, terms) if direction == "likes" else None
        status = "conflicts" if excluded else "mixed" if direction == "mixed" else "used"
        records.append(
            LearnedPreference(
                kind=kind,
                key=key,
                label=items[-1].label,
                direction=direction,
                status=status,
                likes=likes,
                dislikes=dislikes,
                pinned=pinned is not None,
                evidence=tuple(reversed(items)),  # newest first, as the page lists it
                excluded=excluded,
            )
        )
    records.sort(key=lambda r: (r.status != "used", -len(r.evidence), r.kind, r.key))
    return records


def learned_prompt_lines(records: Iterable[LearnedPreference]) -> list[str]:
    """``likes <kind>: <label>`` lines for the used records, at most ``PROMPT_LINES_MAX``."""
    used = sorted(
        (r for r in records if r.status == "used"),
        key=lambda r: (-len(r.evidence), r.kind, r.key),
    )
    return [f"{r.direction} {r.kind}: {r.label}" for r in used[:PROMPT_LINES_MAX]]


def load_evidence(conn: sqlite3.Connection, user_id: int) -> list[Evidence]:
    """Every rating (a dish item) and every note key point of this user, with where it is from."""
    found: list[Evidence] = []
    ratings = conn.execute(
        "SELECT f.id, f.rating, f.rated_at, o.data, s.week_start "
        "FROM meal_feedback f "
        "JOIN slate_options o ON o.id = f.slate_option_id AND o.user_id = ? "
        "JOIN slates s ON s.id = o.slate_id AND s.user_id = ? "
        "WHERE f.user_id = ?",
        (user_id, user_id, user_id),
    ).fetchall()
    meals: dict[int, tuple[str, date]] = {}
    for r in ratings:
        name = MealOptionDraft.model_validate_json(r["data"]).name
        week_start = date.fromisoformat(r["week_start"])
        meals[int(r["id"])] = (name, week_start)
        found.append(
            Evidence(
                kind="dish",
                key=meal_key(name),
                label=name,
                direction="likes" if r["rating"] == "like" else "dislikes",
                recorded_at=str(r["rated_at"]),
                meal=name,
                week_start=week_start,
                from_note=False,
            )
        )
    tags = conn.execute(
        "SELECT t.feedback_id, t.direction, t.kind, t.subject, t.recorded_at "
        "FROM note_tags t JOIN meal_feedback f ON f.id = t.feedback_id AND f.user_id = ? "
        "WHERE t.user_id = ? ORDER BY t.feedback_id, t.position",
        (user_id, user_id),
    ).fetchall()
    for t in tags:
        name, week_start = meals[int(t["feedback_id"])]
        found.append(
            Evidence(
                kind=str(t["kind"]),
                key=meal_key(str(t["subject"])),
                label=str(t["subject"]),
                direction=str(t["direction"]),
                recorded_at=str(t["recorded_at"]),
                meal=name,
                week_start=week_start,
                from_note=True,
            )
        )
    return found


def load_learned(conn: sqlite3.Connection, user_id: int) -> list[LearnedPreference]:
    """The user's learned records, from their own evidence, overrides and exclusions."""
    return derive_learned(
        load_evidence(conn, user_id), load_overrides(conn, user_id), get_exclusions(conn, user_id)
    )
