"""Grocery rows in a real browser (#241): tap anywhere on a row, saved ticks, no JavaScript.

Excluded from `make check` (needs Chromium; `make browser-install`). Run with:
`uv run pytest tests/e2e/test_grocery_rows.py -o addopts=`
"""

from collections.abc import Iterator

import pytest
from playwright.sync_api import Browser, BrowserContext, Page, ViewportSize, sync_playwright

from agentbrowser import lifecycle
from mealplanner.demo import DEMO_OWNER

HEADERS = {"Tailscale-User-Login": DEMO_OWNER}
PHONE = ViewportSize(width=360, height=640)
ITEM = "Broccoli (raw)"
OTHER = "Spinach (raw)"


@pytest.fixture
def app() -> Iterator[str]:
    handle = lifecycle.start("grocery-rows", "confirmed_week")
    try:
        yield handle.url
    finally:
        lifecycle.stop("grocery-rows")


@pytest.fixture
def browser() -> Iterator[Browser]:
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def context(browser: Browser, *, js: bool = True) -> BrowserContext:
    return browser.new_context(viewport=PHONE, extra_http_headers=HEADERS, java_script_enabled=js)


def row_of(page: Page, name: str) -> tuple[str, int]:
    """The row's aisle heading and its index among all rows."""
    found: tuple[str, int] = page.evaluate(
        """name => {
            const items = [...document.querySelectorAll('li.item')];
            const li = items.find(i => i.querySelector('.item-name').textContent.trim() === name);
            return [li.closest('section').querySelector('h2').textContent.trim(),
                    items.indexOf(li)];
        }""",
        name,
    )
    return (found[0], found[1])


def decoration(page: Page, name: str) -> str:
    return str(
        page.get_by_text(name, exact=True).evaluate("e => getComputedStyle(e).textDecorationLine")
    )


def test_tap_row_text_toggles(app: str, browser: Browser) -> None:
    # The plain form post (JavaScript off) goes back to the row; with the script on, a tap
    # does not navigate (tests/e2e/test_grocery_background.py).
    page = context(browser, js=False).new_page()
    page.goto(app + "/grocery")
    before = row_of(page, ITEM)
    page.get_by_text(ITEM, exact=True).click()
    page.wait_for_url("**/grocery#item-*")
    box = page.get_by_role("checkbox", name=f"Uncheck {ITEM}")
    assert box.get_attribute("aria-checked") == "true"
    assert decoration(page, ITEM) == "line-through"
    assert row_of(page, ITEM) == before
    row = page.locator("li.item", has=page.get_by_text(ITEM, exact=True))
    # The #item-... fragment scrolled the page to the row (it can sit a pixel above the top).
    row_box = row.bounding_box()
    assert row_box is not None
    assert -1 <= row_box["y"] < PHONE["height"]
    page.get_by_text(ITEM, exact=True).click()
    page.get_by_role("checkbox", name=f"Check off {ITEM}").wait_for()
    assert decoration(page, ITEM) == "none"


def test_tick_survives_reload_and_second_device(app: str, browser: Browser) -> None:
    page = context(browser).new_page()
    page.goto(app + "/grocery")
    # The save runs in the background: wait for its answer before reloading.
    with page.expect_response(lambda r: r.request.method == "POST" and r.status == 204):
        page.get_by_role("checkbox", name=f"Check off {ITEM}").click()
    page.get_by_role("checkbox", name=f"Uncheck {ITEM}").wait_for()
    page.reload()
    page.get_by_role("checkbox", name=f"Uncheck {ITEM}").wait_for()
    other = context(browser).new_page()
    other.goto(app + "/grocery")
    other.get_by_role("checkbox", name=f"Uncheck {ITEM}").wait_for()


def test_tick_saves_with_javascript_off(app: str, browser: Browser) -> None:
    page = context(browser, js=False).new_page()
    page.goto(app + "/grocery")
    page.get_by_role("checkbox", name=f"Check off {OTHER}").click()
    page.get_by_role("checkbox", name=f"Uncheck {OTHER}").wait_for()
    page.reload()
    page.get_by_role("checkbox", name=f"Uncheck {OTHER}").wait_for()


def test_check_box_tap_height(app: str, browser: Browser) -> None:
    page = context(browser).new_page()
    page.goto(app + "/grocery")
    boxes = page.locator(".check")
    assert boxes.count() > 0
    for i in range(boxes.count()):
        size = boxes.nth(i).bounding_box()
        assert size is not None
        assert size["height"] >= 44
        assert size["width"] >= 44


def test_print_media(app: str, browser: Browser) -> None:
    page = context(browser).new_page()
    page.goto(app + "/grocery")
    page.get_by_role("checkbox", name=f"Check off {ITEM}").click()
    page.get_by_role("checkbox", name=f"Uncheck {ITEM}").wait_for()
    page.emulate_media(media="print")
    assert not page.locator(".check").first.is_visible()
    assert not page.locator(".tabbar").is_visible()
    name = page.get_by_text(ITEM, exact=True)
    assert name.evaluate("e => getComputedStyle(e).color") == "rgb(0, 0, 0)"
    assert decoration(page, ITEM) == "none"
