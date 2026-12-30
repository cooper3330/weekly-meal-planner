"""Per-serving nutrition computed from the catalog. Unrounded until display."""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from mealplanner.nutrition.catalog import Catalog
from mealplanner.nutrition.units import Unit, to_grams


@dataclass(frozen=True)
class Nutrition:
    kcal: float
    protein_g: float
    carbs_g: float
    fat_g: float


@dataclass(frozen=True)
class DisplayNutrition:
    kcal: int
    protein_g: Decimal
    carbs_g: Decimal
    fat_g: Decimal


def compute_nutrition(
    lines: Iterable[tuple[str, float, Unit]], catalog: Catalog, servings: int
) -> Nutrition:
    """Per-serving totals: sum of grams / 100 * per_100g, divided by servings."""
    if servings < 1:
        raise ValueError(f"servings must be at least 1, got {servings}")
    kcal = protein = carbs = fat = 0.0
    for ingredient_id, quantity, unit in lines:
        row = catalog.get(ingredient_id)  # KeyError for an unknown id
        grams = to_grams(quantity, unit, row)
        kcal += grams / 100 * row.kcal_per_100g
        protein += grams / 100 * row.protein_g_per_100g
        carbs += grams / 100 * row.carbs_g_per_100g
        fat += grams / 100 * row.fat_g_per_100g
    return Nutrition(kcal / servings, protein / servings, carbs / servings, fat / servings)


def _half_up(value: float | Decimal, places: str) -> Decimal:
    exact = value if isinstance(value, Decimal) else Decimal(repr(float(value)))
    return exact.quantize(Decimal(places), rounding=ROUND_HALF_UP)


def round_kcal(value: float | Decimal) -> int:
    """The one rounding of calories for display: a whole number, half-up."""
    return int(_half_up(value, "1"))


def round_grams(value: float | Decimal) -> Decimal:
    """The one rounding of grams for display: one decimal, half-up, never ``-0.0``."""
    rounded = _half_up(value, "0.1")
    return rounded if rounded else Decimal("0.0")


def display_nutrition(n: Nutrition) -> DisplayNutrition:
    """Round for display: kcal to an int, macros to one decimal, half-up.

    The web formatter (``web/format.py``) calls the same two rounding functions.
    """
    return DisplayNutrition(
        kcal=round_kcal(n.kcal),
        protein_g=round_grams(n.protein_g),
        carbs_g=round_grams(n.carbs_g),
        fat_g=round_grams(n.fat_g),
    )
