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


def test_numbers_tabular_and_centred(page: Page) -> None:
    """AC-40 and #315: every nutrient figure is tabular, and each strip cell is centred.

    The owner chose centred strips over right-aligned ones (an exception to rule 1.4). A
    figure's centre is the centre of its rendered text (a Range over the dd); it must equal
    the centre of its column, and the label under it must share that centre.
    """
    found = page.evaluate(
        """() => {
          const tabular = [...document.querySelectorAll('[data-nutrient]')]
            .map((el) => getComputedStyle(el).fontVariantNumeric);
          const mid = (el) => {
            const range = document.createRange();
            range.selectNodeContents(el);
            const r = range.getBoundingClientRect();
            return (r.left + r.right) / 2;
          };
          const edges = [...document.querySelectorAll('.strip')].map((strip) =>
            [...strip.querySelectorAll('div')].map((cell) => {
              const box = cell.getBoundingClientRect();
              return [mid(cell.querySelector('dd')) - (box.left + box.right) / 2,
                      mid(cell.querySelector('dt')) - (box.left + box.right) / 2,
                      box.width];
            }));
          return { tabular, edges };
        }"""
    )
    # Four cards, the pick bar and the summary's two strips: seven strips of four figures.
    assert len(found["tabular"]) >= 7 * 4
    assert all("tabular-nums" in v for v in found["tabular"]), set(found["tabular"])
    edges = found["edges"]
    assert len(edges) >= 7, len(edges)  # four cards, the pick bar and the summary's two
    for card in edges:
        assert len(card) == 4
        for value, label, _width in card:
            assert abs(value) <= 1.0, ("value off the column centre", card)
            assert abs(label) <= 1.0, ("label off the column centre", card)
        widths = [width for _value, _label, width in card]
        assert max(widths) - min(widths) <= 1.0, ("columns not equally wide", card)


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


PICKBAR_BOXES = """() => {
  const box = (e) => { const r = e.getBoundingClientRect(); return {l: r.left, r: r.right,
    t: r.top, b: r.bottom, w: r.width, h: r.height, mid: (r.top + r.bottom) / 2}; };
  const bar = document.querySelector('.pickbar');
  const count = box(bar.querySelector('.pickbar-count'));
  const note = box(bar.querySelector('.pickbar-note'));
  // The count and its "One serving of each" line make one block beside the link.
  const title = {l: Math.min(count.l, note.l), r: Math.max(count.r, note.r), t: count.t,
    b: note.b, w: 0, h: note.b - count.t, mid: (count.t + note.b) / 2};
  const link = bar.querySelector('a');
  const cells = [...bar.querySelectorAll('.strip > div')];
  return {
    bar: box(bar), title, link: box(link), cells: cells.map(box),
    overflow: [...bar.querySelectorAll('*')]
      .filter((e) => e.scrollWidth > e.clientWidth)
      .map((e) => e.className || e.tagName),
    inner: box(bar.querySelector('.pickbar-inner')),
    pickbarH: parseFloat(getComputedStyle(document.documentElement)
      .getPropertyValue('--pickbar-h')),
  };
}"""


def _check_pick_bar_two_rows(page: Page, where: str) -> None:
    m = page.evaluate(PICKBAR_BOXES)
    # Row 1: the count and the link share one line.
    assert abs(m["title"]["mid"] - m["link"]["mid"]) <= 2, (where, m["title"], m["link"])
    assert m["title"]["r"] <= m["link"]["l"], (where, "the link sits right of the count")
    # Row 2: four equal cells on one row, below row 1.
    assert len(m["cells"]) == 4, where
    widths = [c["w"] for c in m["cells"]]
    assert max(widths) - min(widths) <= 1, (where, widths)
    assert max(c["t"] for c in m["cells"]) - min(c["t"] for c in m["cells"]) <= 1, where
    assert min(c["t"] for c in m["cells"]) >= m["link"]["b"] - 1, where
    assert m["overflow"] == [], (where, m["overflow"])
    # Both rows sit inside the bar (--pickbar-h is the measured two-row height).
    assert m["title"]["t"] >= m["bar"]["t"], where
    assert max(c["b"] for c in m["cells"]) <= m["bar"]["b"], (where, m["bar"])
    assert abs(m["bar"]["h"] - m["pickbarH"]) <= 1, (where, m["bar"]["h"], m["pickbarH"])
    # No total is cut off: each value is inside its cell and inside the viewport.
    assert all(c["l"] >= 0 and c["r"] <= VIEWPORT["width"] for c in m["cells"]), where


def test_pick_bar_layout_at_360(page: Page) -> None:
    """AC-30: two rows at 360 px, with the app font loaded."""
    page.evaluate("async () => { await document.fonts.ready; }")
    assert page.evaluate("document.fonts.check('700 16px \"Bricolage Grotesque\"')")
    _check_pick_bar_two_rows(page, "2 picks")


def test_pick_bar_layout_at_360_with_ten_picks(big_page: Page) -> None:
    """The same, with a two-digit count. The open_week scenario holds only four meals, so
    this uses the 28-meal week of ``big_url`` (built from the same scenario file)."""
    big_page.evaluate("async () => { await document.fonts.ready; }")
    for noun in ("lunches", "dinners"):
        for _ in range(4):  # one pick each is seeded; the limit is 5 per section
            big_page.locator(f"section#{noun} button.pick:not([disabled])").first.click()
            big_page.wait_for_load_state()
    assert "10 meals picked" in big_page.inner_text(".pickbar")
    _check_pick_bar_two_rows(big_page, "10 picks")


def test_switch_keeps_place_on_reload(page: Page) -> None:
    """AC-33: the switch is a fragment link, so reload keeps the place and Back undoes it."""
    page.get_by_role("link", name="Dinners, 1 of 5").click()
    assert page.url.endswith("#dinners")
    page.reload()
    top = page.evaluate("document.getElementById('dinners').getBoundingClientRect().top")
    assert -1 <= top < 100, top
    heading = page.get_by_role("heading", name="Dinners: 1 of 5 picked")
    assert heading.is_visible()
    page.go_back()
    assert "#" not in page.url


def test_section_switch_jumps_to_the_heading(page: Page) -> None:
    page.get_by_role("link", name="Dinners, 1 of 5").click()
    top = page.evaluate("document.getElementById('dinners').getBoundingClientRect().top")
    assert 0 <= top < 100
    page.get_by_role("link", name="Review picks").click()
    top = page.evaluate("document.getElementById('summary').getBoundingClientRect().top")
    assert -1 <= top < 100
