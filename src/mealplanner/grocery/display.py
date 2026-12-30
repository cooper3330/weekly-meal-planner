"""Display formatting of grocery amounts (ADR 0024): US units, rounded up, never zero."""

import math

from mealplanner.grocery.models import Dimension, GroceryItem, NeedLine
from mealplanner.nutrition.units import G_PER_LB, G_PER_OZ, ML_PER_CUP, ML_PER_TBSP, ML_PER_TSP

_TOL = 1e-9


def _below(amount: float, threshold: float) -> bool:
    """True when ``amount`` is below ``threshold`` by more than float error."""
    return amount < threshold * (1 - _TOL)


def _number(value: float) -> str:
    """Round up to 2 decimals (ignoring float error), trailing zeros removed."""
    rounded = math.ceil(value * 100 * (1 - _TOL)) / 100
    return f"{rounded:.2f}".rstrip("0").rstrip(".")


def _round_up(value: float) -> float:
    """Round up to 2 decimals (ignoring float error): buy enough, never less."""
    return math.ceil(value * 100 * (1 - _TOL)) / 100


def need_parts(line: NeedLine) -> tuple[float, str | None]:
    """The quantity (rounded up) and the unit to show: ounces or pounds, teaspoons, tablespoons
    or cups, or a bare count (unit ``None``). The web formatter spells the result."""
    amount = line.amount
    if line.dimension is Dimension.mass:
        if _below(amount, G_PER_LB):
            return _round_up(amount / G_PER_OZ), "oz"
        return _round_up(amount / G_PER_LB), "lb"
    if line.dimension is Dimension.volume:
        if _below(amount, ML_PER_TBSP):
            return _round_up(amount / ML_PER_TSP), "tsp"
        if _below(amount, ML_PER_CUP / 4):
            return _round_up(amount / ML_PER_TBSP), "tbsp"
        return _round_up(amount / ML_PER_CUP), "cup"
    return _round_up(amount), None


def format_need(line: NeedLine) -> str:
    quantity, unit = need_parts(line)
    text = _number(quantity)
    return f"{text} {unit}" if unit else text


def buy_parts(item: GroceryItem) -> tuple[int, str] | None:
    """The pack count and label; the page shows them through the ``amount`` filter."""
    if item.buy_count is None or item.pack_label is None:
        return None
    return item.buy_count, item.pack_label
