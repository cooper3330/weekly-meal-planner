"""``expect_status`` through the real ``run_flow`` with a fake browser (#259): no browser starts."""

from pathlib import Path
from typing import Any

from agentbrowser import driver
from agentbrowser.evidence import FlowResult
from agentbrowser.flow import Flow

from .test_screenshots import FakeBrowser, FakePage

BASE = "http://127.0.0.1:9"


class Obj:
    """A hashable stand-in for a Playwright request or response."""

    def __init__(self, **fields: Any) -> None:
        self.__dict__.update(fields)


class RespondingPage(FakePage):
    """A page whose navigations answer with the next status in ``statuses``."""

    def __init__(self, statuses: list[int]) -> None:
        super().__init__([100], "Hello")
        self.statuses = statuses
        self.handlers: dict[str, Any] = {}

    def on(self, event: str, handler: Any) -> None:
        self.handlers[event] = handler

    def goto(self, url: str, **_: Any) -> None:
        request = Obj(url=url, method="GET", resource_type="fetch", failure=None)
        response = Obj(url=url, request=request, status=self.statuses.pop(0), headers={})
        self.handlers["request"](request)
        self.handlers["response"](response)


def _run(tmp_path: Path, steps: list[dict[str, Any]], statuses: list[int]) -> FlowResult:
    flow = Flow.model_validate({"viewport": "360x640", "steps": steps})
    browser = FakeBrowser([100])
    browser.page = RespondingPage(statuses)
    return driver.run_flow(
        flow,
        BASE,
        tmp_path / "out",
        name="demo",
        browser=browser,  # type: ignore[arg-type]  # a fake stands in for the browser
    )


def test_a_step_that_names_the_status_it_gets_passes(tmp_path: Path) -> None:
    result = _run(tmp_path, [{"goto": "/profile", "expect_status": 400}], [400])
    assert result.failures == []


def test_without_the_key_the_same_status_fails_the_flow(tmp_path: Path) -> None:
    result = _run(tmp_path, [{"goto": "/profile"}], [400])
    assert result.failures == [
        "step 1 (goto): request failed: GET http://127.0.0.1:9/profile -> 400"
    ]


def test_a_later_step_getting_the_status_again_still_fails(tmp_path: Path) -> None:
    steps: list[dict[str, Any]] = [{"goto": "/a", "expect_status": 400}, {"goto": "/b"}]
    result = _run(tmp_path, steps, [400, 400])
    assert result.failures == ["step 2 (goto): request failed: GET http://127.0.0.1:9/b -> 400"]


def test_the_status_never_arriving_fails_the_flow(tmp_path: Path) -> None:
    result = _run(tmp_path, [{"goto": "/profile", "expect_status": 400}], [200])
    assert result.failures == ["step 1 (goto): expected a 400 response but none arrived"]
