"""The loading placeholders on /plan, in Chromium at 360x640 (#248, #234 AC-12 and AC-9).

A request is held open by a gate in front of the app. Playwright hangs every page query while a
form navigation is pending, so the page measures itself: an init script listens for the submit
event, waits two frames and logs what it sees to the console, which Playwright delivers
even while the page query hangs.

Excluded from `make check` (needs Chromium; `make browser-install`). Run with:
`uv run pytest tests/e2e/test_plan_loading.py -o addopts=`
"""

import asyncio
import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from playwright.sync_api import Browser, Page, ViewportSize, sync_playwright

from agentbrowser import lifecycle, stub_cli
from mealplanner.app import create_app
from mealplanner.config import Settings
from mealplanner.demo import DEMO_OWNER, FIXED_NOW, build
from mealplanner.demo.client import DEFAULT_LLM_DIR, DemoLLMClient
from mealplanner.demo.photos import DemoPhotoSource
from mealplanner.llm.client import Message, T
from tests.e2e import layout_shift

VIEWPORT: ViewportSize = {"width": 360, "height": 640}
PLACEHOLDERS = ".is-placeholder"
LOADING = "#loading-placeholders"

SNAPSHOT = """
(() => {
  const rect = (el) => {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return [r.x, r.y + scrollY, r.width, r.height];
  };
  const forms = () => document.querySelector("form[action='/plan/generate']");
  const cards = () => Array.from(document.querySelectorAll('article.option'));
  let before = null;
  window.addEventListener('submit', () => {
    const cs = cards();
    before = {form: rect(forms()), second: rect(cs[1]), thirdTop: rect(cs[2]) && rect(cs[2])[1]};
  }, true);
  window.addEventListener('submit', () => {
    const frames = (n, f) => n ? requestAnimationFrame(() => frames(n - 1, f)) : f();
    frames(2, () => {
      const box = document.querySelector('#loading-placeholders');
      const sections = {};
      let current = '';
      if (box) for (const node of box.children) {
        if (node.tagName === 'H2') { current = node.textContent; sections[current] = 0; }
        else if (node.classList.contains('is-placeholder')) sections[current] += 1;
      }
      const cs = cards();
      console.log('SNAP:' + JSON.stringify({
        before,
        after: {form: rect(forms()), second: rect(cs[1]), thirdTop: rect(cs[2]) && rect(cs[2])[1]},
        sections,
        busy: box && box.getAttribute('aria-busy'),
        cards: Array.from(document.querySelectorAll('.is-placeholder')).map(rect),
        media: Array.from(document.querySelectorAll('.is-placeholder .card-media')).map(rect),
        loadingClass: cs[1] ? cs[1].className : null,
        cardBusy: cs[1] ? cs[1].getAttribute('aria-busy') : null,
        hint: document.body.innerText.includes('Finding meals can take a minute'),
        wide: document.documentElement.scrollWidth > innerWidth,
        shift: window.__layoutShift,
      }));
    });
  }, false);
})();
"""

Start = Callable[..., str]

HELD = ("/plan/generate", "/reroll")


class Gate:
    """Holds every POST to the generate and reroll routes until ``release`` is called."""

    def __init__(self) -> None:
        self.open = threading.Event()
        self.waiting = 0

    def held(self) -> bool:
        return self.waiting >= 1

    def release(self) -> None:
        self.open.set()

    def wrap(self, app: Any) -> Any:
        async def gated(scope: Any, receive: Any, send: Any) -> None:
            path = scope.get("path", "")
            if scope["type"] == "http" and scope["method"] == "POST" and path.endswith(HELD):
                self.waiting += 1
                while not self.open.is_set():
                    await asyncio.sleep(0.02)
            await app(scope, receive, send)

        return gated


class FittingDemoClient(DemoLLMClient):
    """The demo client, answering a slate call as the wired stub does: the options of the meal
    type asked for, as many as the form asks (the canned file holds two of each)."""

    def generate(
        self, *, system: str, messages: list[Message], output: type[T], max_tokens: int
    ) -> T:
        prompt = "\n".join(str(m["content"]) for m in messages)
        canned = json.loads((DEFAULT_LLM_DIR / f"{output.__name__}.json").read_text("utf-8"))
        schema = output.model_json_schema()
        fitted = stub_cli._fit(canned, prompt, schema)
        return output.model_validate(fitted)


@pytest.fixture
def gate() -> Gate:
    return Gate()


@pytest.fixture
def gated_url(tmp_path: Path, gate: Gate) -> Iterator[Callable[[str], str]]:
    """Start the demo app in this process, behind the gate, and return a function giving its URL."""
    servers: list[tuple[uvicorn.Server, threading.Thread]] = []

    def factory(scenario: str) -> str:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        data_dir = tmp_path / f"data{len(servers)}"
        build.seed_data_dir(data_dir, scenario)
        settings = Settings(
            host="127.0.0.1",
            port=port,
            data_dir=data_dir,
            allowed_hosts=(),
            owner_login=DEMO_OWNER,
        )
        app = create_app(
            settings,
            llm_client=FittingDemoClient(),
            clock=lambda: FIXED_NOW,
            photo_source=DemoPhotoSource(),
        )
        config = uvicorn.Config(gate.wrap(app), host="127.0.0.1", port=port, log_level="warning")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        deadline = time.time() + 15
        while not server.started and time.time() < deadline:
            time.sleep(0.05)
        assert server.started
        servers.append((server, thread))
        return f"http://127.0.0.1:{port}"

    yield factory
    gate.release()
    for server, thread in servers:
        server.should_exit = True
        thread.join(10)


@pytest.fixture
def start() -> Iterator[Start]:
    """Start an app and return its URL; every app started is stopped afterwards."""
    names: list[str] = []

    def factory(scenario: str, mode: str = "demo") -> str:
        name = f"e2e-loading-{len(names)}"
        names.append(name)
        return lifecycle.start(name, scenario, mode).url

    yield factory
    for name in names:
        lifecycle.stop(name)


@contextmanager
def browser_page(url: str, *, javascript: bool = True) -> Iterator[tuple[Page, list[str]]]:
    page_logs: list[str] = []
    with sync_playwright() as playwright:
        browser: Browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(
            viewport=VIEWPORT,
            has_touch=True,
            java_script_enabled=javascript,
            extra_http_headers={"Tailscale-User-Login": DEMO_OWNER},
        )
        if javascript:
            context.add_init_script(layout_shift.OBSERVER)
            context.add_init_script(SNAPSHOT)
        page = context.new_page()
        page.on(
            "console",
            lambda m: page_logs.append(m.text[5:]) if m.text.startswith("SNAP:") else None,
        )
        page.goto(url + "/plan")
        try:
            yield page, page_logs
        finally:
            browser.close()


def wait_for(condition: Callable[[], bool], what: str) -> None:
    for _ in range(400):
        if condition():
            return
        time.sleep(0.05)
    raise AssertionError(f"never saw: {what}")


def see_the_slate(page: Page) -> None:
    page.get_by_text("Lemon chicken and rice").first.wait_for(timeout=30000)


def fill_counts(page: Page, lunches: str, dinners: str) -> None:
    page.get_by_label("Lunches").fill(lunches)
    page.get_by_label("Dinners").fill(dinners)


def snapshot(page: Page, seen: list[str]) -> dict[str, Any]:
    """What the page logged two frames after the submit."""
    for _ in range(200):
        if seen:
            taken: dict[str, Any] = json.loads(seen[0])
            return taken
        page.wait_for_timeout(50)
    raise AssertionError("the page never logged its snapshot")


def submit_and_hold(page: Page, gate: Gate, button: str) -> None:
    page.get_by_role("button", name=button).click(no_wait_after=True)
    wait_for(gate.held, "the held request")
    time.sleep(0.3)  # the two frames of the snapshot, on the page that is waiting
    gate.release()


def test_generate_shows_placeholders(gated_url: Callable[[str], str], gate: Gate) -> None:
    with browser_page(gated_url("profile")) as (page, logs):
        fill_counts(page, "2", "2")
        submit_and_hold(page, gate, "Find meals")
        seen = snapshot(page, logs)
        assert seen["sections"] == {"Lunches": 2, "Dinners": 2}
        assert seen["busy"] == "true"
        assert len(seen["media"]) == 4
        for _x, _y, width, height in seen["media"]:
            assert abs(height - width * 0.625) <= 1, (width, height)
        assert seen["after"]["form"] == seen["before"]["form"]  # the form did not move
        assert seen["hint"]
        assert seen["shift"] == 0
        see_the_slate(page)  # the navigation finishes and the real cards replace the blocks
        real = page.evaluate(
            "Array.from(document.querySelectorAll('article.option')).map("
            "e => e.getBoundingClientRect().height)"
        )
        assert len(real) == 4
        # The placeholder is the finished card's size: within a text line or two of every card.
        for _x, _y, _width, height in seen["cards"]:
            assert min(abs(height - r) for r in real) <= 24, (height, real)


def test_placeholder_count_follows_form(gated_url: Callable[[str], str], gate: Gate) -> None:
    with browser_page(gated_url("profile")) as (page, logs):
        fill_counts(page, "3", "1")
        submit_and_hold(page, gate, "Find meals")
        assert snapshot(page, logs)["sections"] == {"Lunches": 3, "Dinners": 1}


def test_replace_holds_card_box(gated_url: Callable[[str], str], gate: Gate) -> None:
    with browser_page(gated_url("open_week")) as (page, logs):
        submit_and_hold(page, gate, "Replace Tomato pasta with spinach")
        seen = snapshot(page, logs)
        assert "is-loading" in seen["loadingClass"].split()
        assert seen["cardBusy"] == "true"
        assert seen["after"]["second"] == seen["before"]["second"]  # the card keeps its box
        assert seen["after"]["thirdTop"] == seen["before"]["thirdTop"]  # nothing below moves
        assert seen["shift"] == 0


def test_back_clears_placeholders(start: Start) -> None:
    with browser_page(start("profile", "wired")) as (page, logs):
        fill_counts(page, "2", "2")
        page.get_by_role("button", name="Find meals").click(no_wait_after=True)
        see_the_slate(page)
        page.go_back()
        page.wait_for_load_state()
        assert page.locator(PLACEHOLDERS).count() == 0
        assert page.locator(".is-loading").count() == 0
        assert page.locator("[aria-busy]").count() == 0


def test_works_without_javascript(start: Start) -> None:
    with browser_page(start("profile", "wired"), javascript=False) as (page, logs):
        fill_counts(page, "2", "2")
        page.get_by_role("button", name="Find meals").click(no_wait_after=True)
        see_the_slate(page)
        assert page.locator(PLACEHOLDERS).count() == 0


def test_value_below_min_shows_no_placeholder(start: Start) -> None:
    with browser_page(start("profile")) as (page, _):
        requests: list[Any] = []
        page.on("request", lambda r: requests.append(r) if "/plan/generate" in r.url else None)
        fill_counts(page, "0", "2")
        page.get_by_role("button", name="Find meals").click(no_wait_after=True)
        page.wait_for_timeout(300)
        assert page.locator(PLACEHOLDERS).count() == 0
        assert requests == []


def test_max_counts_show_that_many_placeholders_without_scrolling_sideways(
    gated_url: Callable[[str], str], gate: Gate
) -> None:
    with browser_page(gated_url("profile")) as (page, logs):
        top = int(page.get_by_label("Lunches").get_attribute("max") or "0")
        assert top >= 2
        fill_counts(page, str(top), str(top))
        submit_and_hold(page, gate, "Find meals")
        seen = snapshot(page, logs)
        assert seen["sections"] == {"Lunches": top, "Dinners": top}
        assert not seen["wide"]
