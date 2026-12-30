"""The only display formatting: every number, date and unit the user reads (ADR 0035 Decision 8).

Registered as Jinja filters where the templates are built (``web/routes.py``). The formatter
only formats values that code already computed, and it rounds only the shown result: every sum
is made from unrounded numbers, so nothing here may feed a sum.

- ``calories``: a whole number (``412``), half-up, the same rounding as ``display_nutrition``.
- ``grams``: one decimal (``31.0``).
- ``minutes``: ``25 min``.
- ``day``: ``Mon 5 Jan``; ``week``: ``Week of Mon 5 Jan``; ``saved_at``: ``Mon 5 Jan, 08:30``
  (profile history keeps the time, so two saves on one day stay apart).
- ``amount``: a quantity and a unit from the closed table below. A quantity shows at most two
  decimals with trailing zeros dropped (``2``, ``1.5``, ``0.33``) and never ``0`` for a
  positive amount, so the shown value is the computed one (no ``1/4 cup`` turned into ``0.3``).
"""

from datetime import date, datetime
from decimal import Decimal

from mealplanner.nutrition.compute import round_grams, round_kcal
from mealplanner.recipes.display import format_amount

# The one set of unit spellings. The ingredient units are the closed set of ADR 0018.
UNITS = frozenset({"g", "kg", "ml", "l", "tsp", "tbsp", "cup", "oz", "lb", "each", "min"})

_STAMP = "%Y-%m-%dT%H:%M:%SZ"


def calories(value: float | Decimal) -> str:
    return str(round_kcal(value))


def grams(value: float | Decimal) -> str:
    return str(round_grams(value))


def minutes(value: int) -> str:
    return f"{value} min"


def day(value: date | datetime | str) -> str:
    """``Mon 5 Jan``. A stored stamp (``2027-01-04T08:30:00Z``) is read as UTC."""
    if isinstance(value, str):
        value = datetime.strptime(value, _STAMP)
    return f"{value:%a} {value.day} {value:%b}"


def saved_at(value: datetime | str) -> str:
    """``Mon 5 Jan, 08:30``: a day with the time it was saved (profile history)."""
    if isinstance(value, str):
        value = datetime.strptime(value, _STAMP)
    return f"{day(value)}, {value:%H:%M}"


def week(value: date | datetime) -> str:
    return f"Week of {day(value)}"


def amount(quantity: float, unit: str | None = None) -> str:
    if unit and unit not in UNITS:
        raise ValueError(f"unknown unit {unit!r}; the table is {sorted(UNITS)}")
    text = format_amount(quantity)  # raises ValueError for a negative or non-finite quantity
    return f"{text} {unit}" if unit else text


FILTERS = {
    "calories": calories,
    "grams": grams,
    "minutes": minutes,
    "day": day,
    "saved_at": saved_at,
    "week": week,
    "amount": amount,
}
