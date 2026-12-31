"""The loading placeholders on /plan and the one script that shows them (#248, #234 AC-12, AC-9).

The browser behaviour (held requests, no layout shift, Back) is in tests/e2e/test_plan_loading.py.
"""

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mealplanner.app import create_app
from mealplanner.config import Settings
from mealplanner.llm.fake import FakeLLMClient
from mealplanner.profile.models import DEFAULT_PROFILE
from mealplanner.profile.store import save_profile
from tests.web.plan_support import CAT, OWNER, THURSDAY, Make, db
from tests.web.test_plan_confirm import confirm, pick_some

APP_JS = '<script src="/static/app.js" defer></script>'
STATIC = Path(__file__).resolve().parents[2] / "src" / "mealplanner" / "web" / "static"
TEMPLATE = re.compile(r'<template id="card-placeholder">(.*?)</template>', re.S)


@pytest.fixture
def fresh(tmp_path: Path) -> Iterator[TestClient]:
    """A client with a profile and no slate yet: the generate form is showing."""
    settings = Settings(
        host="127.0.0.1",
        port=8000,
        data_dir=tmp_path,
        allowed_hosts=(),
        owner_login="owner@example.com",
        photos=False,
    )
    app = create_app(settings, llm_client=FakeLLMClient([]), catalog=CAT, clock=lambda: THURSDAY)
    with TestClient(app, base_url="http://localhost", headers=OWNER) as client:
        conn = db(tmp_path)
        try:
            save_profile(conn, 1, DEFAULT_PROFILE, now=THURSDAY)
        finally:
            conn.close()
        yield client


def placeholder(html: str) -> str:
    found = TEMPLATE.findall(html)
    assert len(found) == 1
    return str(found[0])


def test_placeholder_template_reuses_card(fresh: TestClient, make: Make) -> None:
    open_week = make().get("/plan").text
    for html in (fresh.get("/plan").text, open_week):
        body = placeholder(html).strip()
        root = re.match(r"<div\b([^>]*)>", body)
        assert root is not None
        classes = re.search(r'class="([^"]*)"', root.group(1))
        assert classes is not None
        assert {"card", "is-placeholder"} <= set(classes.group(1).split())
        assert 'aria-hidden="true"' in root.group(1)
        assert 'class="card-media"' in body or re.search(r'class="card-media[ "]', body)


def test_placeholder_has_no_digits_or_text(fresh: TestClient) -> None:
    body = placeholder(fresh.get("/plan").text)
    assert re.sub(r"<[^>]+>", "", body).strip() == ""
    assert not re.search(r"\d", re.sub(r"<[^>]+>", "", body))


def test_placeholder_has_the_card_s_rows(fresh: TestClient) -> None:
    body = placeholder(fresh.get("/plan").text)
    # The same rows as an option card: media box, name, description, meta, the strip, actions.
    for hook in ("card-media", "line-name", "line-text", "strip", "line-details", "actions"):
        assert hook in body, hook
    assert '<dl class="meta">' in body  # the card's own meta cells, so the shared rules size it
    assert "<div><dt" in body
    assert len(re.findall(r'class="strip[ "]', body)) == 1
    assert len(re.findall(r"<div><span", body)) >= 4  # four strip cells


def test_script_only_on_plan(fresh: TestClient, make: Make, tmp_path: Path) -> None:
    pages = {"/plan (no slate)": fresh.get("/plan").text}
    client = make()
    pages["/plan (open)"] = client.get("/plan").text
    for path in ("/", "/grocery", "/recipes", "/profile"):
        assert "app.js" not in client.get(path).text, path
    option_id = re.search(r'id="option-(\d+)"', pages["/plan (open)"])
    assert option_id is not None
    preview = client.get(f"/plan/options/{option_id.group(1)}/recipe")
    assert preview.status_code == 200
    assert "app.js" not in preview.text
    assert "<script" not in preview.text
    pick_some(client, tmp_path)
    assert confirm(client).status_code == 303
    pages["/plan (confirmed)"] = client.get("/plan").text
    for label, html in pages.items():
        assert html.count("<script") == 1, label
        assert APP_JS in html, label


def test_app_js_served(fresh: TestClient) -> None:
    r = fresh.get("/static/app.js")
    assert r.status_code == 200
    assert r.headers["content-type"].split(";")[0] in ("text/javascript", "application/javascript")
    assert r.headers["x-content-type-options"] == "nosniff"


def rule(css: str, selector: str) -> str:
    found = re.findall(rf"(?:^|\n){re.escape(selector)}\s*\{{([^}}]*)\}}", css)
    assert found, selector
    return "\n".join(found)


def test_placeholder_css_is_static() -> None:
    css = (STATIC / "app.css").read_text()
    for selector in (".is-placeholder", ".is-loading"):
        parts = re.findall(rf"[^{{}}]*{re.escape(selector)}[^{{}}]*\{{([^}}]*)\}}", css)
        assert parts, selector
        for body in parts:
            assert not re.search(r"animation|transition|shadow|gradient", body), (selector, body)
    assert "visibility: hidden" in rule(css, ".option.is-loading > *")
    # A card being replaced is filled like the placeholder blocks: --line, from the tokens.
    assert "background: var(--line)" in rule(css, ".option.is-loading")
    assert "--tint" not in rule(css, ".option.is-loading")


def test_app_js_only_adds_classes_and_nodes() -> None:
    js = (STATIC / "app.js").read_text()
    assert "preventDefault" not in js
    for forbidden in ("innerHTML", "eval(", "fetch(", "XMLHttpRequest", "import ", "export "):
        assert forbidden not in js, forbidden
    assert "pageshow" in js
    assert "persisted" in js
