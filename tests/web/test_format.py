"""The one display formatter (ADR 0035 Decision 8, #234 AC-40)."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from mealplanner.nutrition.compute import Nutrition, display_nutrition
from mealplanner.web import format as fmt

# --- calories: whole numbers, half-up, the same rule as display_nutrition ---------------------


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        (412.4, "412"),
        (412.5, "413"),
        (412.6, "413"),
        (0, "0"),
        (-0.0, "0"),
        (0.49, "0"),
        (1e6, "1000000"),
    ],
)
def test_calories(value: float, shown: str) -> None:
    assert fmt.calories(value) == shown


def test_calories_and_grams_are_display_nutrition() -> None:
    """One rounding step: the formatter and ``display_nutrition`` cannot disagree."""
    for x in (0.05, 0.15, 0.25, 12.25, 12.35, 99.95, 412.5, 0.0):
        d = display_nutrition(Nutrition(x, x, x, x))
        assert fmt.calories(x) == str(d.kcal)
        assert fmt.grams(x) == str(d.protein_g)


# --- grams: one decimal ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        (31, "31.0"),
        (0.04, "0.0"),
        (0.05, "0.1"),
        (12.25, "12.3"),  # half-up, not banker's rounding
        (12.35, "12.4"),
        (-0.0, "0.0"),
        (Decimal("7.25"), "7.3"),
        (Decimal("-0.0"), "0.0"),
    ],
)
def test_grams(value: float | Decimal, shown: str) -> None:
    assert fmt.grams(value) == shown


# --- minutes ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("value", "shown"), [(0, "0 min"), (25, "25 min"), (90, "90 min")])
def test_minutes(value: int, shown: str) -> None:
    assert fmt.minutes(value) == shown


# --- dates -----------------------------------------------------------------------------------


def test_day_has_no_leading_zero() -> None:
    assert fmt.day(date(2027, 1, 4)) == "Mon 4 Jan"
    assert fmt.day(date(2027, 1, 5)) == "Tue 5 Jan"
    assert fmt.day(date(2026, 12, 29)) == "Tue 29 Dec"


def test_day_takes_a_datetime_and_a_stored_stamp() -> None:
    assert fmt.day(datetime(2027, 1, 4, 23, 59, tzinfo=UTC)) == "Mon 4 Jan"
    assert fmt.day("2027-01-04T08:30:00Z") == "Mon 4 Jan"


def test_saved_at_keeps_the_time_of_day() -> None:
    assert fmt.saved_at("2027-01-04T08:30:00Z") == "Mon 4 Jan, 08:30"
    assert fmt.saved_at(datetime(2027, 1, 4, 23, 5, tzinfo=UTC)) == "Mon 4 Jan, 23:05"


def test_week() -> None:
    assert fmt.week(date(2027, 1, 4)) == "Week of Mon 4 Jan"


# --- amounts ---------------------------------------------------------------------------------


@pytest.mark.parametrize("unit", ["g", "kg", "ml", "l", "tsp", "tbsp", "cup", "oz", "lb", "each"])
def test_amount_knows_every_ingredient_unit(unit: str) -> None:
    assert fmt.amount(2, unit) == f"2 {unit}"


def test_amount_has_one_spelling_per_unit() -> None:
    assert fmt.amount(1.5, "tbsp") == "1.5 tbsp"
    assert fmt.amount(1.5, "tsp") == "1.5 tsp"
    assert fmt.amount(250, "ml") == "250 ml"
    assert fmt.amount(45, "min") == "45 min"


def test_amount_unknown_unit_raises() -> None:
    with pytest.raises(ValueError, match="pinch"):
        fmt.amount(1, "pinch")


@pytest.mark.parametrize(
    ("quantity", "unit", "shown"),
    [
        (2.0, "tbsp", "2 tbsp"),  # a whole number never shows ".0"
        (3, "each", "3 each"),
        (0.5, "tsp", "0.5 tsp"),
        (0.25, "cup", "0.25 cup"),  # up to two places, so the shown value is the computed one
        (0.33, "lb", "0.33 lb"),
        (1.10, "cup", "1.1 cup"),
        (0.001, "g", "0.01 g"),  # never "0" for a positive amount
        (1 / 3, "cup", "0.33 cup"),
    ],
)
def test_amount_quantity_rule(quantity: float, unit: str, shown: str) -> None:
    assert fmt.amount(quantity, unit) == shown


def test_amount_without_a_unit_is_a_bare_count() -> None:
    assert fmt.amount(2, None) == "2"
    assert fmt.amount(1.5, "") == "1.5"


@pytest.mark.parametrize("bad", [-1, float("nan"), float("inf")])
def test_amount_refuses_nonsense(bad: float) -> None:
    with pytest.raises(ValueError, match="quantity"):
        fmt.amount(bad, "g")


# --- registration ----------------------------------------------------------------------------


def test_filters_are_registered_where_the_templates_are_built() -> None:
    from mealplanner.web.routes import templates

    filters = templates.env.filters
    for name in ("calories", "grams", "minutes", "day", "saved_at", "week", "amount"):
        assert name in filters, name
