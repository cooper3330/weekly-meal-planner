"""Helpers for the slate page tests: scripted batches over the planning fixture catalog."""

import re
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from markupsafe import escape

from mealplanner.app import DB_FILENAME
from mealplanner.llm.fake import FakeLLMClient
from mealplanner.nutrition.catalog import load_catalog
from mealplanner.web.messages import Problem


def shown(problem: Problem) -> str:
    """How the ``problem`` macro prints a problem (HTML-escaped): the text in bold, then the fix."""
    return f"<strong>{escape(problem.text)}</strong> {escape(problem.fix)}"


ROOT = Path(__file__).resolve().parents[2]
CAT = load_catalog(ROOT / "tests" / "fixtures" / "catalog" / "planning.csv")

OWNER = {"Tailscale-User-Login": "owner@example.com", "Sec-Fetch-Site": "same-origin"}
THURSDAY = datetime(2026, 10, 29, 12, 0, 0, tzinfo=UTC)

# The `make` fixtures in `conftest.py`: a factory for a client over a seeded week.
Make = Callable[..., TestClient]
MakeWithFake = Callable[..., tuple[TestClient, FakeLLMClient]]


def db(tmp_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(tmp_path / DB_FILENAME)
    conn.row_factory = sqlite3.Row
    return conn


# Each meal holds 200 g of "dense" (500 kcal per 100 g); the bits of the index choose extra
# ingredients, so the ingredient-id sets differ and the same-meal rule keeps them apart.
_POOL = ("chicken", "rice", "egg", "olive_oil", "fuel", "chicken_stock")


def option(
    index: int, *, name: str | None = None, extra: tuple[tuple[str, float, str], ...] = ()
) -> dict[str, Any]:
    ids = [p for bit, p in enumerate(_POOL) if index >> bit & 1]
    lines: list[dict[str, Any]] = [{"ingredient_id": "dense", "quantity": 200, "unit": "g"}]
    lines += [{"ingredient_id": i, "quantity": 100, "unit": "g"} for i in ids]
    lines += [{"ingredient_id": i, "quantity": q, "unit": u} for i, q, u in extra]
    return {
        "name": name or f"Test meal number {index}",
        "description": "A meal for tests.",
        "cook_minutes": 30,
        "tags": ["quick"],
        "ingredients": lines,
    }


def batch(*options: dict[str, Any]) -> dict[str, Any]:
    return {"options": list(options)}


def plain_batch(start: int, count: int) -> dict[str, Any]:
    return batch(*(option(i) for i in range(start, start + count)))


def good_slate(lunches: int = 8, dinners: int = 8) -> list[dict[str, Any]]:
    return [plain_batch(0, lunches), plain_batch(32, dinners)]


TABBAR = re.compile(r'<nav class="tabbar" aria-label="Main">(.*?)</nav>', re.S)
TAB_LINKS = [
    ("/", "This week"),
    ("/grocery", "Groceries"),
    ("/recipes", "Recipes"),
    ("/profile", "Profile"),
]


def without_tabbar(html: str) -> str:
    """The page minus its tab bar (ADR 0032 Decision 6), after checking what the bar holds.

    The bar may hold exactly the four tab links and no other element with text, so the
    exemption cannot hide grocery content, recipe steps or a form. Removing it is the one
    change to the "no downstream links" tests; every other assertion stays as it was.
    """
    bars = list(TABBAR.finditer(html))
    assert len(bars) == 1, "expected exactly one tab bar"
    bar = bars[0]
    # The bar's content sits in one inner box of the page width (ADR 0035 Decision 4).
    box = re.fullmatch(r'\s*<div class="tabbar-inner">(.*)</div>\s*', bar[1], re.S)
    assert box, "the tab bar holds one tabbar-inner box"
    inner = box[1]
    links = re.findall(r'<a href="([^"]*)"[^>]*>(.*?)</a>', inner, re.S)
    got = [
        (href, re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", body)).strip()) for href, body in links
    ]
    assert got == TAB_LINKS
    # Nothing but the links: strip them and their icons, and no text or other element is left.
    rest = re.sub(r"<a\b.*?</a>", "", inner, flags=re.S)
    assert not re.search(r"\S", rest), f"unexpected content in the tab bar: {rest!r}"
    return html.replace(bar[0], "")
