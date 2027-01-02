"""A fixed bar must not be drawn over text in a full-page capture (#309).

Excluded from `make check` (needs Chromium; `make browser-install`). Run with:
`uv run pytest tests/e2e -o addopts=`
"""

import json
from pathlib import Path

from playwright.sync_api import Browser, Page

from agentbrowser import __main__ as cli
from agentbrowser.checks import OVERLAP_JS, REPIN_JS, UNPIN_JS
from agentbrowser.driver import open_browser
from tests.e2e.fixture_server import Server


def _page(browser: Browser, url: str, name: str = "fixed_bar.html") -> Page:
    page = browser.new_context(viewport={"width": 360, "height": 640}).new_page()
    page.goto(url + "/" + name)
    return page


def test_a_pinned_bar_over_a_heading_is_found_without_the_fix(site: Server) -> None:
    with open_browser() as browser:
        page = _page(browser, site.url)
        found = page.evaluate(OVERLAP_JS)
        assert found, "the fixture bar should cover a heading in the stitched capture"
        assert "bar" in found[0]["element"]


def test_unpinned_there_is_no_overlap_and_repinning_restores_the_bar(site: Server) -> None:
    with open_browser() as browser:
        page = _page(browser, site.url)
        page.evaluate(UNPIN_JS)
        assert page.evaluate("() => getComputedStyle(document.getElementById('bar')).position") == (
            "static"
        )
        assert page.evaluate(OVERLAP_JS) == []
        page.evaluate(REPIN_JS)
        assert page.evaluate("() => getComputedStyle(document.getElementById('bar')).position") == (
            "fixed"
        )
        assert page.evaluate("() => document.getElementById('bar').style.position") == ""


def test_a_pinned_bar_over_an_element_with_no_text_is_ignored(site: Server) -> None:
    with open_browser() as browser:
        page = _page(browser, site.url, "fixed_bar_empty.html")
        assert page.evaluate(OVERLAP_JS) == []


def test_the_run_passes_the_overlap_check_and_the_full_shot_is_taller(
    site: Server, tmp_path: Path
) -> None:
    flow_file = tmp_path / "case.json"
    flow_file.write_text(
        json.dumps({"viewport": "360x640", "steps": [{"goto": "/fixed_bar.html"}]})
    )
    out = tmp_path / "out"
    code = cli.main(["browse", "--steps", str(flow_file), "--url", site.url, "--out", str(out)])
    checks = json.loads((out / "case" / "checks.json").read_text())
    overlap = [c for p in checks for c in p["checks"] if c["check"] == "no_overlap"]
    assert overlap
    assert all(c["status"] == "passed" for c in overlap)
    assert code == 0
    png = (out / "case" / "final-full.png").read_bytes()
    height = int.from_bytes(png[20:24], "big")  # IHDR: width at 16..20, height at 20..24
    assert height > 640
