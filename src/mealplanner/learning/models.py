"""Result types of the feedback module (ADR 0038)."""

from dataclasses import dataclass
from datetime import date

from mealplanner.planning.models import MealOption, MealType


@dataclass(frozen=True)
class StoredTag:
    """One key point of a note, as stored."""

    id: int
    direction: str  # "likes" or "dislikes"
    kind: str  # "ingredient", "cuisine", "dish" or "style"
    subject: str
    edited: bool


@dataclass(frozen=True)
class TagLocation:
    """Where a key point lives: its meal's week and the meal."""

    week_start: date
    option_id: int


@dataclass(frozen=True)
class Feedback:
    """One stored rating. A row exists only while the meal is rated."""

    id: int
    rating: str  # "like" or "dislike"
    note: str
    note_status: str  # "no_note", "summarized" or "not_summarized"
    rated_at: str
    updated_at: str
    tags: tuple[StoredTag, ...] = ()


@dataclass(frozen=True)
class WeekMeal:
    """A meal picked in the week's current confirmation, with its feedback if any.

    ``option`` is None (and ``reason`` set) when the meal no longer fits the profile; it can
    still be rated, because it may already have been cooked.
    """

    option_id: int
    name: str
    meal_type: MealType
    position: int
    option: MealOption | None
    reason: str | None
    feedback: Feedback | None


@dataclass(frozen=True)
class WeekFeedback:
    week_start: date
    confirmation_id: int
    meals: list[WeekMeal]  # the meals that still fit, in plan order
    unavailable: list[WeekMeal]  # the meals that no longer fit

    @property
    def items(self) -> list[WeekMeal]:
        """Every planned meal, lunches then dinners, each by slate position."""
        order = {MealType.lunch: 0, MealType.dinner: 1}
        return sorted(
            [*self.meals, *self.unavailable], key=lambda m: (order[m.meal_type], m.position)
        )


@dataclass(frozen=True)
class WeekSummary:
    week_start: date
    meals: int
    rated: int
