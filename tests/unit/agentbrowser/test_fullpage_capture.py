"""The fixed tab bar in a full-page capture (#309), with the fake browser of test_screenshots.

The driver unpins fixed and sticky elements for the full-page shot only, checks for overlap in
that state, and restores them. No browser starts, so this runs in ``make check``.
"""

from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError

from agentbrowser import checks, driver
from agentbrowser.checks import overlap_check
from agentbrowser.evidence import FlowResult
from tests.unit.agentbrowser.test_screenshots import FakeBrowser, FakePage, _flow

BAR = {"element": "nav.tabbar", "text": "Teriyaki chicken bowl", "width": 360, "height": 64}


class ScriptPage(FakePage):
    """A fake that records the order of scripts and shots, and answers the overlap script."""

    url = "http://127.0.0.1:9/p"

    def __init__(self, raises: str | None = None) -> None:
        super().__init__([100], "Hello")
        self.raises = raises
        self.events: list[str] = []
        self.overlaps: list[dict[str, Any]] = []
        self.fail_full = False

    def evaluate(self, script: str, *_: Any) -> Any:
        names = {checks.UNPIN_JS: "unpin", checks.REPIN_JS: "repin", checks.OVERLAP_JS: "overlap"}
        if script in names:
            self.events.append(names[script])
            if names[script] == self.raises:
                raise PlaywrightError("script failed")
            return self.overlaps if script == checks.OVERLAP_JS else None
        if script == checks.MEASURE_JS:
            return {
                "viewport_width": 360,
                "scroll_width": 360,
                "widest": None,
                "body_font_px": 16.0,
                "small_targets": [],
            }
        return self.text

    def screenshot(self, *, full_page: bool = False, timeout: int = 0) -> bytes:
        self.events.append("full" if full_page else "viewport")
        if full_page and self.fail_full:
            raise PlaywrightError("boom")
        return super().screenshot(full_page=full_page, timeout=timeout)


def _run(tmp_path: Path, page: ScriptPage) -> FlowResult:
    browser = FakeBrowser([100])
    browser.page = page  # the scripted fake replaces the plain one
    return driver.run_flow(
        _flow(),
        "http://127.0.0.1:9",
        tmp_path / "out" / "demo",
        name="demo",
        browser=browser,  # type: ignore[arg-type]  # a fake stands in for the browser
    )


def test_unpinned_only_around_the_full_capture_and_restored_after(tmp_path: Path) -> None:
    page = ScriptPage()
    _run(tmp_path, page)
    # the viewport shot of the step is untouched; only the full-page shot is wrapped
    assert page.events == ["viewport", "unpin", "overlap", "full", "repin"]


def test_restored_even_when_the_capture_fails(tmp_path: Path) -> None:
    page = ScriptPage()
    page.fail_full = True
    result = _run(tmp_path, page)
    assert page.events[-1] == "repin"
    assert any("final-full.png" in f for f in result.failures)


def test_an_overlap_in_the_captured_page_fails_the_flow(tmp_path: Path) -> None:
    page = ScriptPage()
    page.overlaps = [BAR]
    result = _run(tmp_path, page)
    assert not result.ok
    assert any(
        "phone check no_overlap failed on /p: nav.tabbar (360 x 64)" in f for f in result.failures
    )


def test_no_overlap_leaves_the_flow_green(tmp_path: Path) -> None:
    result = _run(tmp_path, ScriptPage())
    assert not any("no_overlap" in f for f in result.failures)  # the fake has no headers to see
    assert [r.ok for p in result.pages for r in p.results if r.check == "no_overlap"] == [True]


def test_a_failed_unpin_is_never_a_passing_overlap_check(tmp_path: Path) -> None:
    result = _run(tmp_path, ScriptPage(raises="unpin"))
    assert not result.ok
    assert any("no_overlap failed" in f and "could not be unpinned" in f for f in result.failures)


def test_a_failed_overlap_measurement_is_never_a_passing_check(tmp_path: Path) -> None:
    page = ScriptPage(raises="overlap")
    result = _run(tmp_path, page)
    assert not result.ok
    assert any("no_overlap failed" in f for f in result.failures)
    assert page.events[-1] == "repin"


def test_overlap_check_reports_a_fixed_element_over_text() -> None:
    result = overlap_check([BAR])
    assert result.check == "no_overlap"
    assert not result.ok
    assert result.findings[0].element == "nav.tabbar"
    assert result.findings[0].size == "360 x 64"
    assert "Teriyaki chicken bowl" in result.findings[0].detail


def test_overlap_check_passes_when_nothing_overlaps() -> None:
    assert overlap_check([]).ok
