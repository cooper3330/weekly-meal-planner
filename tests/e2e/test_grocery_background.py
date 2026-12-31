"""Background saving of grocery check-offs, in Chromium at 360x640 (#249, #234 AC-23 to AC-27).

Requests are held, delayed, failed or counted with ``page.route``. Every check that reloads or
opens a second context first waits for the save's response, so it never races the save. Held
requests are released within a few seconds.

Excluded from `make check` (needs Chromium; `make browser-install`). Run with:
`uv run pytest tests/e2e/test_grocery_background.py -o addopts=`
"""

import time
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import parse_qs

import pytest
from playwright.sync_api import (
    Browser,
    BrowserContext,
    Page,
    Request,
    Response,
    Route,
    ViewportSize,
    expect,
    sync_playwright,
)

from agentbrowser import lifecycle
from mealplanner.demo import DEMO_OWNER
from tests.e2e import layout_shift

HEADERS = {"Tailscale-User-Login": DEMO_OWNER}
PHONE = ViewportSize(width=360, height=640)
RETRY = "Not saved. Check your connection, then tap to try again."
CHANGED = "Not saved. This week's list changed."
POSTS = "**/grocery/items/*"


@pytest.fixture
def app() -> Iterator[str]:
    handle = lifecycle.start("grocery-background", "confirmed_week")
    try:
        yield handle.url
    finally:
        lifecycle.stop("grocery-background")


@pytest.fixture
def browser() -> Iterator[Browser]:
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def context(browser: Browser, *, js: bool = True) -> BrowserContext:
    ctx = browser.new_context(viewport=PHONE, extra_http_headers=HEADERS, java_script_enabled=js)
    ctx.add_init_script(layout_shift.OBSERVER)
    return ctx


class Posts:
    """Counts the background and plain posts, and decides each one's fate per item.

    A mode is "pass", "hold" (kept until ``release``), an int status, "abort", or a list of
    those, used one per attempt (the last one repeats).
    """

    def __init__(self, page: Page) -> None:
        self.log: list[tuple[float, str, str]] = []
        self.answers: list[tuple[str, int]] = []
        self.modes: dict[str, Any] = {}
        self.held: dict[str, list[Route]] = {}
        page.route(POSTS, self.handle)
        page.on("response", self.on_response)

    def on_response(self, response: Response) -> None:
        if "/grocery/items/" in response.url and response.request.method == "POST":
            self.answers.append((response.url.rsplit("/", 1)[1], response.status))

    def handle(self, route: Route, request: Request) -> None:
        item = request.url.rsplit("/", 1)[1]
        checked = parse_qs(request.post_data or "")["checked"][0]
        self.log.append((time.monotonic(), item, checked))
        mode = self.modes.get(item, "pass")
        if isinstance(mode, list):
            mode = mode.pop(0) if len(mode) > 1 else mode[0]
        if mode == "pass":
            route.continue_()
        elif mode == "hold":
            self.held.setdefault(item, []).append(route)
        elif mode == "abort":
            route.abort()
        else:
            route.fulfill(status=int(mode), body="refused", content_type="text/plain")

    def release(self, item: str) -> None:
        for route in self.held.pop(item, []):
            route.continue_()

    def sent(self, item: str) -> list[str]:
        return [c for _, i, c in self.log if i == item]

    def saved(self, item: str) -> int:
        return sum(1 for i, s in self.answers if i == item and s == 204)


def wait_until(page: Page, condition: Callable[[], bool], seconds: float = 8.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out waiting"
        page.wait_for_timeout(50)


def rows(page: Page) -> list[tuple[str, str]]:
    """(ingredient id, name) of every row, top to bottom."""
    found: list[list[str]] = page.evaluate(
        """() => [...document.querySelectorAll('li.item')].map(
            li => [li.dataset.item, li.querySelector('.item-name').textContent.trim()])"""
    )
    return [(a, b) for a, b in found]


def tap(page: Page, name: str) -> None:
    page.get_by_text(name, exact=True).click()


def box_of(page: Page, name: str) -> Any:
    return page.get_by_role("checkbox", name=f"Check off {name}")


def row(page: Page, item: str) -> Any:
    return page.locator(f"#item-{item}")


def geometry(page: Page, item: str) -> tuple[float, float, float]:
    """The row's top and height in the document, and the next row's top."""
    found: list[float] = page.evaluate(
        """id => {
            const li = document.getElementById('item-' + id);
            const r = li.getBoundingClientRect();
            const next = li.nextElementSibling || li.closest('section').nextElementSibling;
            const n = next ? next.getBoundingClientRect().top + scrollY : 0;
            return [r.top + scrollY, r.height, n];
        }""",
        item,
    )
    return (found[0], found[1], found[2])


def open_list(browser: Browser, app: str) -> tuple[BrowserContext, Page, Posts]:
    ctx = context(browser)
    page = ctx.new_page()
    posts = Posts(page)
    page.goto(app + "/grocery")
    return ctx, page, posts


def checked_after_reload(page: Page, name: str) -> bool:
    page.reload()
    return bool(
        page.get_by_role("checkbox", name=f"Uncheck {name}").count() == 1
        and page.get_by_role("checkbox", name=f"Check off {name}").count() == 0
    )


def test_tap_is_instant_and_page_stays(app: str, browser: Browser) -> None:
    _, page, posts = open_list(browser, app)
    item, name = rows(page)[len(rows(page)) // 2]
    page.evaluate(
        "id => document.getElementById('item-' + id).scrollIntoView({block: 'center'})", item
    )
    navigations: list[str] = []
    page.on("framenavigated", lambda frame: navigations.append(frame.url))
    url, y = page.url, page.evaluate("scrollY")
    before = geometry(page, item)
    posts.modes[item] = "hold"  # prove the flip does not wait for the answer
    tap(page, name)
    expect(page.get_by_role("checkbox", name=f"Uncheck {name}")).to_be_checked()
    decoration = page.get_by_text(name, exact=True).evaluate(
        "e => getComputedStyle(e).textDecorationLine"
    )
    assert decoration == "line-through"
    wait_until(page, lambda: len(posts.log) == 1)
    posts.release(item)
    wait_until(page, lambda: posts.saved(item) == 1)
    assert page.url == url
    assert page.evaluate("scrollY") == y
    assert geometry(page, item) == before
    assert navigations == []


def test_quick_taps_on_several_items_all_save(app: str, browser: Browser) -> None:
    ctx, page, posts = open_list(browser, app)
    (a, na), (b, nb), (c, nc) = rows(page)[:3]
    posts.modes[a] = "hold"
    for name in (na, nb, nc):
        tap(page, name)
        expect(page.get_by_role("checkbox", name=f"Uncheck {name}")).to_be_checked()
    wait_until(page, lambda: len(posts.log) == 3)  # all three in flight, none waiting
    assert posts.saved(a) == 0
    posts.release(a)
    wait_until(page, lambda: sum(posts.saved(i) for i in (a, b, c)) == 3)
    assert all(checked_after_reload(page, n) for n in (na, nb, nc))
    other = context(browser).new_page()
    other.goto(app + "/grocery")
    for name in (na, nb, nc):
        expect(other.get_by_role("checkbox", name=f"Uncheck {name}")).to_be_checked()
    ctx.close()


def test_slow_save_does_not_block_others(app: str, browser: Browser) -> None:
    _, page, posts = open_list(browser, app)
    (a, na), (b, nb) = rows(page)[:2]
    posts.modes[a] = "hold"
    tap(page, na)
    wait_until(page, lambda: len(posts.log) == 1)
    page.wait_for_timeout(2000)
    tap(page, nb)
    wait_until(page, lambda: posts.saved(b) == 1)
    assert posts.saved(a) == 0
    posts.release(a)
    wait_until(page, lambda: posts.saved(a) == 1)
    assert checked_after_reload(page, na)
    assert checked_after_reload(page, nb)


@pytest.mark.parametrize(
    ("taps", "follow_up", "final"),
    [(2, ["0"], False), (3, [], True), (4, ["0"], False)],
)
def test_same_item_taps_are_serialised(
    app: str, browser: Browser, taps: int, follow_up: list[str], final: bool
) -> None:
    _, page, posts = open_list(browser, app)
    item, name = rows(page)[0]
    posts.modes[item] = "hold"
    tap(page, name)
    wait_until(page, lambda: len(posts.log) == 1)
    for _ in range(taps - 1):
        page.get_by_text(name, exact=True).click()
    page.wait_for_timeout(500)
    assert posts.sent(item) == ["1"]  # one request in flight, the others only record a target
    posts.modes[item] = "pass"
    posts.release(item)
    wait_until(page, lambda: posts.saved(item) == 1 + len(follow_up))
    page.wait_for_timeout(500)
    assert posts.sent(item) == ["1", *follow_up]
    if final:
        assert checked_after_reload(page, name)
    else:
        assert not checked_after_reload(page, name)
        expect(box_of(page, name)).to_be_visible()


def fail_item(page: Page, posts: Posts, item: str, mode: Any, attempts: int) -> None:
    posts.modes[item] = mode
    wait_until(page, lambda: len(posts.sent(item)) >= attempts, seconds=10)


def test_failed_save_retries_then_not_saved(app: str, browser: Browser) -> None:
    _, page, posts = open_list(browser, app)
    all_rows = rows(page)
    (item, name), (_, next_name) = all_rows[0], all_rows[1]
    before = geometry(page, item)
    top_next = page.get_by_text(next_name, exact=True).bounding_box()
    posts.modes[item] = 500
    tap(page, name)
    wait_until(page, lambda: len(posts.sent(item)) == 3, seconds=10)
    stamps = [t for t, i, _ in posts.log if i == item]
    assert 0.8 <= stamps[1] - stamps[0] <= 2.0
    assert 2.8 <= stamps[2] - stamps[1] <= 4.5
    sign = page.get_by_role("button", name=f"{RETRY} {name}")
    expect(sign).to_be_visible()
    assert len(posts.sent(item)) == 3
    li = row(page, item)
    assert li.get_attribute("data-save") == "failed"
    assert li.get_attribute("data-checked") == "true"
    assert li.evaluate("e => getComputedStyle(e).outlineStyle") == "none"
    row_box, sign_box = li.bounding_box(), sign.bounding_box()
    assert row_box
    assert sign_box
    assert sign_box["y"] >= row_box["y"] - 0.5
    assert sign_box["y"] + sign_box["height"] <= row_box["y"] + row_box["height"] + 0.5
    assert sign_box["x"] >= row_box["x"]
    assert sign_box["x"] + sign_box["width"] <= row_box["x"] + row_box["width"] + 0.5
    box = page.get_by_role("checkbox", name=f"Uncheck {name}")
    expect(box).to_have_accessible_description(RETRY)
    status = page.locator("#save-status").inner_text()
    assert RETRY in status
    assert name in status
    assert page.evaluate(layout_shift.READ) == 0
    assert geometry(page, item)[:2] == before[:2]
    assert page.get_by_text(next_name, exact=True).bounding_box() == top_next
    posts.modes[item] = "pass"
    sign.click()
    expect(page.get_by_role("button", name=f"{RETRY} {name}")).to_have_count(0)
    expect(page.locator(f"#check-{item}")).not_to_have_attribute("aria-describedby", "x")
    assert page.locator(f"#check-{item}").get_attribute("aria-describedby") is None
    expect(box).to_be_checked()
    wait_until(page, lambda: posts.saved(item) == 1)
    assert checked_after_reload(page, name)


def test_two_failures_each_row_shows_its_sign(app: str, browser: Browser) -> None:
    _, page, posts = open_list(browser, app)
    (a, na), (b, nb) = rows(page)[:2]
    posts.modes[a] = 500
    posts.modes[b] = 500
    tap(page, na)
    tap(page, nb)
    sign_a = page.get_by_role("button", name=f"{RETRY} {na}")
    sign_b = page.get_by_role("button", name=f"{RETRY} {nb}")
    expect(sign_a).to_be_visible(timeout=10000)
    expect(sign_b).to_be_visible(timeout=10000)
    posts.modes[a] = "pass"
    sign_a.click()
    expect(sign_a).to_have_count(0)
    expect(sign_b).to_be_visible()
    posts.modes[b] = "pass"
    sign_b.click()
    expect(sign_b).to_have_count(0)
    assert page.locator(".save-failed").count() == 0


@pytest.mark.parametrize("status", [500, 409])
def test_sign_fits_short_and_tall_rows(app: str, browser: Browser, status: int) -> None:
    _, page, posts = open_list(browser, app)
    heights = [(geometry(page, i)[1], i, n) for i, n in rows(page)]
    heights.sort()
    for _, item, name in (heights[0], heights[-1]):
        before = geometry(page, item)
        posts.modes[item] = status
        tap(page, name)
        text = RETRY if status == 500 else CHANGED
        expect(page.locator(f"#save-failed-{item}")).to_have_text(text, timeout=10000)
        assert geometry(page, item) == before
        li = row(page, item).bounding_box()
        sign = row(page, item).locator(".save-failed").bounding_box()
        assert li
        assert sign
        assert sign["y"] >= li["y"] - 0.5
        assert sign["y"] + sign["height"] <= li["y"] + li["height"] + 0.5
        for part in (".save-text", "a.reload, button.retry"):
            inner = row(page, item).locator(f".save-failed {part}").first.bounding_box()
            assert inner
            assert inner["y"] >= sign["y"] - 0.5
            assert inner["y"] + inner["height"] <= sign["y"] + sign["height"] + 0.5
            assert inner["y"] >= li["y"] - 0.5
            assert inner["x"] + inner["width"] <= li["x"] + li["width"] + 0.5
        control = row(page, item).locator("a.reload, button.retry").first.bounding_box()
        assert control
        assert control["height"] >= 44 - 0.5
        assert (
            row(page, item)
            .locator(".save-failed")
            .evaluate("e => e.scrollHeight <= e.clientHeight")
        )
        covered = page.evaluate(
            """id => {
                const b = document.getElementById('check-' + id).getBoundingClientRect();
                const top = document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2);
                return top && top.closest('button') && top.closest('button').id;
            }""",
            item,
        )
        assert covered == f"check-{item}"


def test_tap_on_sign_does_not_toggle(app: str, browser: Browser) -> None:
    _, page, posts = open_list(browser, app)
    item, name = rows(page)[0]
    posts.modes[item] = 409
    tap(page, name)
    text = page.locator(f"#save-failed-{item}")
    expect(text).to_be_visible()
    sent = len(posts.log)
    text.click()
    page.wait_for_timeout(300)
    expect(page.get_by_role("checkbox", name=f"Uncheck {name}")).to_be_checked()
    assert len(posts.log) == sent


def test_one_failure_then_success_shows_no_sign(app: str, browser: Browser) -> None:
    _, page, posts = open_list(browser, app)
    item, name = rows(page)[0]
    posts.modes[item] = [500, "pass"]
    tap(page, name)
    wait_until(page, lambda: posts.saved(item) == 1, seconds=6)
    assert page.get_by_text("Not saved").count() == 0
    assert page.locator(".save-failed").count() == 0
    assert checked_after_reload(page, name)


@pytest.mark.parametrize("status", [409, 403, 422])
def test_refusal_shows_reload_link(app: str, browser: Browser, status: int) -> None:
    _, page, posts = open_list(browser, app)
    (a, na), (b, nb) = rows(page)[:2]
    posts.modes[a] = status
    posts.modes[b] = status
    tap(page, na)
    tap(page, nb)
    expect(page.locator(f"#save-failed-{a}")).to_have_text(CHANGED)
    link_a = page.get_by_role("link", name=f"Reload the page for {na}")
    link_b = page.get_by_role("link", name=f"Reload the page for {nb}")
    expect(link_a).to_be_visible()
    expect(link_b).to_be_visible()
    assert page.locator("button.retry").count() == 0
    page.wait_for_timeout(1500)
    assert len(posts.sent(a)) == 1  # not retried
    with page.expect_navigation():  # the link loads the page again, not just the row
        link_a.click()
    assert page.url.endswith(f"/grocery#item-{a}")
    expect(box_of(page, na)).to_be_visible()  # the stored state: not ticked


def test_aborted_connection_counts_as_failure(app: str, browser: Browser) -> None:
    _, page, posts = open_list(browser, app)
    item, name = rows(page)[0]
    posts.modes[item] = "abort"
    tap(page, name)
    wait_until(page, lambda: len(posts.sent(item)) == 3, seconds=10)
    expect(page.get_by_role("button", name=f"{RETRY} {name}")).to_be_visible(timeout=5000)
    assert len(posts.sent(item)) == 3


def test_retry_does_not_toggle(app: str, browser: Browser) -> None:
    _, page, posts = open_list(browser, app)
    (a, na), (b, nb) = rows(page)[:2]
    posts.modes[a] = 500
    tap(page, na)
    wait_until(page, lambda: len(posts.sent(a)) == 3, seconds=10)
    button = page.get_by_role("button", name=f"{RETRY} {na}")
    expect(button).to_be_visible(timeout=10000)
    posts.modes[a] = "pass"
    sent = len(posts.log)
    button.click()
    wait_until(page, lambda: posts.saved(a) == 1)
    assert len(posts.log) == sent + 1
    assert posts.log[-1][1:] == (a, "1")
    assert page.locator("li.item[data-checked='true']").count() == 1
    expect(box_of(page, nb)).to_be_visible()


def test_missing_script_falls_back_to_form_post(app: str, browser: Browser) -> None:
    ctx = context(browser)
    page = ctx.new_page()
    page.route("**/static/grocery.js", lambda route: route.fulfill(status=404, body="no"))
    page.goto(app + "/grocery")
    item, name = rows(page)[0]
    with page.expect_navigation():
        tap(page, name)
    assert page.url.endswith(f"/grocery#item-{item}")
    expect(page.get_by_role("checkbox", name=f"Uncheck {name}")).to_be_checked()


def test_throwing_script_falls_back_to_form_post(app: str, browser: Browser) -> None:
    ctx = context(browser)
    page = ctx.new_page()
    page.route(
        "**/static/grocery.js",
        lambda route: route.fulfill(
            status=200, content_type="text/javascript", body="throw new Error('broken');"
        ),
    )
    page.goto(app + "/grocery")
    item, name = rows(page)[0]
    with page.expect_navigation():
        tap(page, name)
    assert page.url.endswith(f"/grocery#item-{item}")
    expect(page.get_by_role("checkbox", name=f"Uncheck {name}")).to_be_checked()


def test_handler_error_posts_tapped_state(app: str, browser: Browser) -> None:
    ctx = context(browser)
    ctx.add_init_script("window.fetch = function () { throw new Error('no fetch'); };")
    page = ctx.new_page()
    page.goto(app + "/grocery")
    item, name = rows(page)[0]
    with page.expect_navigation():
        tap(page, name)
    expect(page.get_by_role("checkbox", name=f"Uncheck {name}")).to_be_checked()
    with page.expect_navigation():
        tap(page, name)
    expect(box_of(page, name)).to_be_visible()
    assert page.url.endswith(f"/grocery#item-{item}")


def test_javascript_off_still_saves(app: str, browser: Browser) -> None:
    page = context(browser, js=False).new_page()
    page.goto(app + "/grocery")
    name = "Spinach (raw)"
    page.get_by_role("checkbox", name=f"Check off {name}").click()
    expect(page.get_by_role("checkbox", name=f"Uncheck {name}")).to_be_visible()
    page.reload()
    expect(page.get_by_role("checkbox", name=f"Uncheck {name}")).to_be_visible()


def test_second_device_sees_tick(app: str, browser: Browser) -> None:
    _, page, posts = open_list(browser, app)
    item, name = rows(page)[0]
    tap(page, name)
    wait_until(page, lambda: posts.saved(item) == 1)
    other = context(browser).new_page()
    other.goto(app + "/grocery")
    expect(other.get_by_role("checkbox", name=f"Uncheck {name}")).to_be_checked()


def test_no_layout_shift_while_saving(app: str, browser: Browser) -> None:
    _, page, posts = open_list(browser, app)
    item, name = rows(page)[0]
    tap(page, name)
    wait_until(page, lambda: posts.saved(item) == 1)
    page.wait_for_timeout(300)
    assert page.evaluate(layout_shift.READ) == 0
