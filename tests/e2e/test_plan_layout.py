"""The pick bar and the last card on the open /plan, in Chromium at 360x640 (#234 AC-4, AC-5).

Excluded from `make check` (needs Chromium; `make browser-install`). Run with:
`uv run pytest tests/e2e/test_plan_layout.py -o addopts=`
"""

import json
import socket
import threading
import time
from collections.abc import Iterator
from itertools import combinations
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from playwright.sync_api import Page, ViewportSize, sync_playwright

from agentbrowser import lifecycle
from mealplanner.demo import DEMO_OWNER, build

VIEWPORT: ViewportSize = {"width": 360, "height": 640}
WORDS = [
    "alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf",
    "hotel", "india", "juliet", "kilo", "lima", "mike", "november",
]  # fmt: skip
POOL = [
    ("chicken_breast_raw", 100, "g"),
    ("rice_white_long_raw", 60, "g"),
    ("onion_raw", 50, "g"),
    ("pepper_bell_red_raw", 80, "g"),
    ("broccoli_raw", 100, "g"),
    ("spinach_raw", 40, "g"),
    ("pasta_dry", 60, "g"),
]


@pytest.fixture
def demo_url() -> Iterator[str]:
    handle = lifecycle.start("e2e-plan-layout", "open_week")
    try:
        yield handle.url
    finally:
        lifecycle.stop("e2e-plan-layout")


def _page(url: str) -> Iterator[Page]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(
            viewport=VIEWPORT,
            has_touch=True,
            extra_http_headers={"Tailscale-User-Login": DEMO_OWNER},
        )
        page = context.new_page()
        page.goto(url + "/plan")
        yield page
        browser.close()


@pytest.fixture
def page(demo_url: str) -> Iterator[Page]:
    yield from _page(demo_url)


def _meals(prefix: str, count: int, start: int) -> list[dict[str, Any]]:
    # Lunches and dinners use different ingredient sets, or the same-meal rule rejects them.
    subsets = [c for n in (2, 3) for c in combinations(POOL, n)][start : start + count]
    return [
        {
            "name": f"{prefix} {WORDS[i]} plate",  # digits do not count in the name key
            "description": "A seeded meal for the layout test.",
            "cook_minutes": 30,
            "tags": ["quick"],
            "ingredients": [{"ingredient_id": a, "quantity": q, "unit": u} for a, q, u in subset]
            + [{"ingredient_id": "oil_olive", "quantity": 6, "unit": "tbsp"}],  # keeps kcal >= 150
        }
        for i, subset in enumerate(subsets)
    ]


@pytest.fixture
def big_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """A demo app with 14 lunches and 14 dinners, built in this process (no scenario file)."""
    scenario = json.loads((build.SCENARIOS_DIR / "open_week.json").read_text())
    scenario["week"]["lunches"] = _meals("Lunch", 14, 0)
    scenario["week"]["dinners"] = _meals("Dinner", 14, 14)
    scenario["week"]["picks"] = ["Lunch alpha plate", "Dinner alpha plate"]
    scenarios = tmp_path / "scenarios"
    scenarios.mkdir()
    (scenarios / "big.json").write_text(json.dumps(scenario))
    monkeypatch.setattr(build, "SCENARIOS_DIR", scenarios)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = build.build_demo_app(tmp_path / "data", "big", port=port)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    assert server.started
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(10)


@pytest.fixture
def big_page(big_url: str) -> Iterator[Page]:
    yield from _page(big_url)


BAR = "document.querySelector('.pickbar').getBoundingClientRect()"


def _wait_for_end(page: Page) -> None:
    """Poll in Python: the app's CSP forbids the string form of ``wait_for_function``."""
    for _ in range(100):
        if page.evaluate(
            "() => scrollY + innerHeight >= document.documentElement.scrollHeight - 1"
        ):
            return
        page.wait_for_timeout(50)
    raise AssertionError("the page never reached its end")


def _assert_bar_in_view(page: Page, where: str) -> None:
    box = page.evaluate(f"(() => {{ const r = {BAR}; return [r.top, r.bottom, innerHeight]; }})()")
    top, bottom, height = box
    assert 0 <= top < bottom <= height, (where, box)
    assert "meals picked" in page.inner_text(".pickbar"), where


def _check_visible_at_any_scroll(page: Page) -> None:
    page.evaluate("window.scrollTo(0, 0)")
    _assert_bar_in_view(page, "top")
    total = page.evaluate("document.documentElement.scrollHeight")
    page.evaluate(f"window.scrollTo(0, {total // 2})")
    _assert_bar_in_view(page, "middle")
    page.keyboard.press("End")
    _wait_for_end(page)
    _assert_bar_in_view(page, "end")


def _check_last_card_buttons_clear(page: Page) -> None:
    page.keyboard.press("End")
    _wait_for_end(page)
    result = page.evaluate(
        """() => {
          const bar = document.querySelector('.pickbar').getBoundingClientRect();
          const cards = document.querySelectorAll('article.option');
          const buttons = [...cards[cards.length - 1].querySelectorAll('button')];
          return {
            barTop: bar.top,
            buttons: buttons.map((b) => {
              const r = b.getBoundingClientRect();
              const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
              return {name: b.innerText, bottom: r.bottom, top: r.top, hit: b.contains(hit)};
            }),
          };
        }"""
    )
    assert result["buttons"], "the last card has no buttons"
    for b in result["buttons"]:
        assert b["top"] >= 0, b
        assert b["bottom"] <= result["barTop"] + 0.5, (b, result["barTop"])
        assert b["hit"], b


def test_pick_bar_visible_at_any_scroll(page: Page) -> None:
    _check_visible_at_any_scroll(page)
    assert "2 meals picked" in page.inner_text(".pickbar")


def test_last_card_buttons_above_bars(page: Page) -> None:
    _check_last_card_buttons_clear(page)


def test_big_slate_pick_bar_visible_at_any_scroll(big_page: Page) -> None:
    assert big_page.locator("article.option").count() == 28
    _check_visible_at_any_scroll(big_page)


def test_big_slate_last_card_buttons_above_bars(big_page: Page) -> None:
    _check_last_card_buttons_clear(big_page)


def test_one_filled_control_at_360(page: Page) -> None:
    """AC-36: every rendered element is counted, not only those in the viewport."""
    filled = page.evaluate(
        """() => {
          const green = getComputedStyle(document.documentElement)
            .getPropertyValue('--green').trim();
          const probe = document.createElement('span');
          probe.style.color = green;
          document.body.appendChild(probe);
          const rgb = getComputedStyle(probe).color;
          probe.remove();
          return [...document.querySelectorAll('body *')]
            .filter((e) => {
              const r = e.getBoundingClientRect();
              const s = getComputedStyle(e);
              return s.backgroundColor === rgb && r.width > 0 && r.height > 0
                && s.visibility !== 'hidden';
            })
            .map((e) => e.innerText.trim());
        }"""
    )
    assert filled == ["Review picks"], filled


def test_section_switch_jumps_to_the_heading(page: Page) -> None:
    page.get_by_role("link", name="Dinners, 1 of 5").click()
    top = page.evaluate("document.getElementById('dinners').getBoundingClientRect().top")
    assert 0 <= top < 100
    page.get_by_role("link", name="Review picks").click()
    top = page.evaluate("document.getElementById('summary').getBoundingClientRect().top")
    assert -1 <= top < 100
