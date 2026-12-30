"""One page frame on every page, in Chromium (#234 AC-38, ADR 0035 Decision 4).

Every feature-map page is visited in its own scenario at 360x640 and at 1024x768. The left edge
of the title, of each card, of the pick bar's content, of the tab bar's content and of each
form field (a ``.field`` block: the inputs inside a fieldset card are inset by the card's
padding by design) is the same within 1 px, and the content width is the same on every page.
The measuring happens after ``load``; it does not wait for ``document.fonts.ready`` (ADR 0036
Decision 5).

Excluded from `make check` (needs Chromium; `make browser-install`). Run with:
`uv run pytest tests/e2e/test_page_frame.py -o addopts=`
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Page, ViewportSize, sync_playwright

from agentbrowser import lifecycle
from agentbrowser.feature_map import Feature, load
from mealplanner.demo import DEMO_OWNER

MAP = Path(__file__).parent / "feature-map.json"
PHONE = ViewportSize(width=360, height=640)
DESKTOP = ViewportSize(width=1024, height=768)

MEASURE = """() => {
  const left = (e) => Math.round(e.getBoundingClientRect().left * 10) / 10;
  const all = (sel) => [...document.querySelectorAll(sel)];
  const main = document.querySelector('main');
  const pad = parseFloat(getComputedStyle(main).paddingLeft);
  const edges = [['h1', all('h1').map(left)]];
  edges.push(['card', all('.card, .option, .summary').map(left)]);
  edges.push(['field', all('.field').map(left)]);
  edges.push(['pick bar', all('.pickbar-inner > *:first-child').map(left)]);
  edges.push(['tab bar', all('.tabbar-inner > a:first-child').map(left)]);
  return {
    edges,
    width: Math.round((main.getBoundingClientRect().width - 2 * pad) * 10) / 10,
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth,
  };
}"""


def pages() -> list[tuple[str, str, list[Any]]]:
    """(label, scenario, steps) for each feature-map page, plus the open /plan with its pick bar."""
    fmap = load(MAP)
    found = [(f.name, f.scenario, _reach(f)) for f in fmap.features]
    found.append(("plan-open-slate", "open_week", [("goto", "/plan")]))
    return found


def _reach(feature: Feature) -> list[Any]:
    steps: list[Any] = []
    for step in feature.reach:
        if step.kind == "goto":
            steps.append(("goto", step.goto))
        elif step.kind == "click":
            steps.append(("click", step.click))
        else:
            raise AssertionError(f"{feature.name}: reach step {step.kind} is not handled here")
    return steps


def visit(page: Page, base: str, steps: list[Any]) -> None:
    for kind, arg in steps:
        if kind == "goto":
            page.goto(base + arg)
        else:
            assert arg.role, arg
            assert arg.name, arg
            page.get_by_role(arg.role, name=arg.name, exact=True).click()
            page.wait_for_load_state("load")


def measure_all(viewport: ViewportSize) -> Iterator[tuple[str, dict[str, Any]]]:
    by_scenario: dict[str, list[tuple[str, list[Any]]]] = {}
    for label, scenario, steps in pages():
        by_scenario.setdefault(scenario, []).append((label, steps))
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            for scenario, entries in by_scenario.items():
                handle = lifecycle.start("e2e-page-frame", scenario)
                try:
                    context = browser.new_context(
                        viewport=viewport,
                        has_touch=True,
                        extra_http_headers={"Tailscale-User-Login": DEMO_OWNER},
                    )
                    page = context.new_page()
                    for label, steps in entries:
                        visit(page, handle.url, steps)
                        yield label, page.evaluate(MEASURE)
                    context.close()
                finally:
                    lifecycle.stop("e2e-page-frame")
        finally:
            browser.close()


@pytest.mark.parametrize("viewport", [PHONE, DESKTOP], ids=["360x640", "1024x768"])
def test_same_left_edge_and_width(viewport: ViewportSize) -> None:
    results = list(measure_all(viewport))
    assert len(results) >= 9
    expected = (viewport["width"] - 32) if viewport["width"] < 640 + 32 else 640 - 32
    for label, measured in results:
        edges = dict(measured["edges"])
        assert len(edges["h1"]) == 1, label
        edge = edges["h1"][0]
        for name, lefts in edges.items():
            for left in lefts:
                assert abs(left - edge) <= 1, (label, name, left, edge)
        assert abs(measured["width"] - expected) <= 1, (label, measured["width"], expected)
    # the pick bar and the field blocks were really measured somewhere
    assert any(dict(m["edges"])["pick bar"] for _, m in results)
    assert any(dict(m["edges"])["field"] for _, m in results)
    assert all(dict(m["edges"])["tab bar"] for _, m in results)


def test_no_horizontal_scroll_after_frame_change() -> None:
    for label, measured in measure_all(PHONE):
        assert measured["scrollWidth"] <= measured["innerWidth"], (label, measured)


LEGENDS = """() => [...document.querySelectorAll('fieldset > legend')].map((l) => {
  const f = l.parentElement.getBoundingClientRect();
  const r = l.getBoundingClientRect();
  return {text: l.textContent.trim(), top: r.top, bottom: r.bottom,
          fieldTop: f.top, fieldBottom: f.bottom};
})"""


@pytest.mark.parametrize("viewport", [PHONE, DESKTOP], ids=["360x640", "1024x768"])
def test_legend_sits_inside_its_card(viewport: ViewportSize) -> None:
    """A fieldset's legend lies fully inside the card, never across its top edge (#264)."""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        handle = lifecycle.start("e2e-page-frame", "profile")
        try:
            context = browser.new_context(
                viewport=viewport, extra_http_headers={"Tailscale-User-Login": DEMO_OWNER}
            )
            page = context.new_page()
            page.goto(handle.url + "/profile/edit")
            legends = page.evaluate(LEGENDS)
        finally:
            lifecycle.stop("e2e-page-frame")
            browser.close()
    assert len(legends) >= 2
    for legend in legends:
        assert legend["top"] >= legend["fieldTop"] + 8, legend
        assert legend["bottom"] <= legend["fieldBottom"], legend
