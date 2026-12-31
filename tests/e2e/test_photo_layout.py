"""Photos on /plan in Chromium at 360x640 (#234 AC-12, AC-16; task #247).

Excluded from `make check` (needs Chromium; `make browser-install`). Run with:
`uv run pytest tests/e2e/test_photo_layout.py -o addopts=`

The layout-shift test does not wait for ``document.fonts.ready``: it measures the first,
uncached load as written (ADR 0036 Decision 5).
"""

from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, ViewportSize, sync_playwright

from agentbrowser import lifecycle
from mealplanner.demo import DEMO_OWNER
from tests.e2e import layout_shift

VIEWPORT: ViewportSize = {"width": 360, "height": 640}
HEADING = "document.querySelector('article.option h3').getBoundingClientRect().toJSON()"
IMAGES_DONE = """() => [...document.images].every((i) => i.complete && i.naturalWidth > 0)"""


@pytest.fixture
def demo_url() -> Iterator[str]:
    handle = lifecycle.start("e2e-photo-layout", "photos_week")
    try:
        yield handle.url
    finally:
        lifecycle.stop("e2e-photo-layout")


@pytest.fixture
def page(demo_url: str) -> Iterator[Page]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(
            viewport=VIEWPORT,
            has_touch=True,
            extra_http_headers={"Tailscale-User-Login": DEMO_OWNER},
        )
        context.add_init_script(layout_shift.OBSERVER)
        yield context.new_page()
        browser.close()


def _wait_for_images(page: Page) -> None:
    """Poll in Python: the app's CSP forbids the string form of ``wait_for_function``."""
    # Lazy images below the fold only load once scrolled near, so walk down the page.
    height = page.evaluate("document.documentElement.scrollHeight")
    for y in range(0, height + 640, 320):
        page.evaluate(f"window.scrollTo(0, {y})")
        page.wait_for_timeout(50)
    for _ in range(200):
        if page.evaluate(IMAGES_DONE):
            page.evaluate("window.scrollTo(0, 0)")
            return
        page.wait_for_timeout(50)
    raise AssertionError("the photos never finished loading")


def test_no_layout_shift_with_photos(page: Page, demo_url: str) -> None:
    """AC-12: the 8:5 box and the img's width and height hold the space, so nothing moves."""
    page.goto(demo_url + "/plan")
    before = page.evaluate(HEADING)
    _wait_for_images(page)
    assert page.evaluate(f"({layout_shift.READ})()") == 0
    after = page.evaluate(HEADING)
    assert after == before
    assert page.locator(".card-media img").count() == 4


def test_photos_cropped_to_box(page: Page, demo_url: str) -> None:
    """AC-16: each box is 8:5 and each photo exactly fills it (cropped, not stretched)."""
    page.goto(demo_url + "/plan")
    _wait_for_images(page)
    found = page.evaluate(
        """() => [...document.querySelectorAll('.card-media')].map((box) => {
          const b = box.getBoundingClientRect();
          const img = box.querySelector('img');
          const i = img.getBoundingClientRect();
          return {w: b.width, h: b.height, iw: i.width, ih: i.height,
                  fit: getComputedStyle(img).objectFit};
        })"""
    )
    assert len(found) == 4
    for box in found:
        assert abs(box["h"] / box["w"] - 0.625) * box["w"] <= 1, box
        assert abs(box["iw"] - box["w"]) <= 1, box
        assert abs(box["ih"] - box["h"]) <= 1, box
        assert box["fit"] == "cover", box
