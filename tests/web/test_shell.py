import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import mealplanner.web as web_pkg
from mealplanner.app import create_app
from mealplanner.config import load_settings

VIEWPORT = '<meta name="viewport" content="width=device-width, initial-scale=1">'


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = load_settings(
        {
            "MEALPLANNER_PHOTOS": "off",
            "MEALPLANNER_DATA_DIR": str(tmp_path),
            "MEALPLANNER_OWNER_LOGIN": "owner@example.com",
        }
    )
    with TestClient(
        create_app(settings),
        base_url="http://localhost",
        headers={"Tailscale-User-Login": "owner@example.com"},
    ) as c:
        yield c


def test_home_renders(client: TestClient) -> None:
    r = client.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert VIEWPORT in r.text


def test_base_links_only_app_css(client: TestClient) -> None:
    html = client.get("/").text
    # The two font preloads (ADR 0036) come before the one stylesheet; all are same-origin.
    assert re.findall(r'<link[^>]*href="([^"]*)"', html) == [
        "/static/fonts/bricolage-grotesque-400.woff2",
        "/static/fonts/bricolage-grotesque-700.woff2",
        "/static/app.css",
    ]
    assert "<script" not in html


def test_healthz(client: TestClient) -> None:
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


@pytest.mark.parametrize("path", ["/", "/healthz", "/nope", "/static/app.css"])
def test_security_headers(client: TestClient, path: str) -> None:
    r = client.get(path)
    assert r.headers["content-security-policy"] == "default-src 'self'; frame-ancestors 'none'"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_security_headers_on_unhandled_exception_500(tmp_path: Path) -> None:
    settings = load_settings(
        {
            "MEALPLANNER_PHOTOS": "off",
            "MEALPLANNER_DATA_DIR": str(tmp_path),
            "MEALPLANNER_OWNER_LOGIN": "owner@example.com",
        }
    )
    app = create_app(settings)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("boom")

    with TestClient(
        app,
        base_url="http://localhost",
        headers={"Tailscale-User-Login": "owner@example.com"},
        raise_server_exceptions=False,
    ) as c:
        r = c.get("/boom")
    assert r.status_code == 500
    assert r.headers["content-security-policy"] == "default-src 'self'; frame-ancestors 'none'"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_static_css_served(client: TestClient) -> None:
    r = client.get("/static/app.css")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/css")


def _has_external_url(blob: bytes) -> bool:
    return bool(re.search(rb"https?://", blob) or re.search(rb"""(?:["'(=\s])//[\w.-]""", blob))


@pytest.mark.parametrize(
    ("blob", "found"),
    [
        (b"wOF2\x00\x01 plain bytes", False),
        (b"wOF2\x00\xff\xfe https://example.com/x\x00", True),  # in a binary file
        (b"\x00\x01 http://example.com", True),
        (b'<script src="//cdn.example.com/a.js">', True),
        (b"a // comment-free text", False),
    ],
)
def test_external_url_check_reads_binary(blob: bytes, found: bool) -> None:
    assert _has_external_url(blob) is found


def test_no_external_urls(client: TestClient) -> None:
    root = Path(web_pkg.__file__).parent
    # Bytes, not text: the font files are binary and are scanned like every other served file.
    blobs = [
        p.read_bytes()
        for sub in ("templates", "static")
        for p in (root / sub).rglob("*")
        if p.is_file()
    ]
    blobs.append(client.get("/").content)
    assert len(blobs) >= 3
    for blob in blobs:
        assert not _has_external_url(blob)


def test_entrypoint_uses_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    import uvicorn

    from mealplanner import __main__ as entry

    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: calls.append((a, k)))
    monkeypatch.setenv("MEALPLANNER_PORT", "8123")
    monkeypatch.delenv("MEALPLANNER_HOST", raising=False)
    entry.main()
    assert len(calls) == 1
    kwargs = calls[0][1]
    assert kwargs["host"] != "0.0.0.0"
    assert kwargs["host"] == "127.0.0.1"
    assert kwargs["port"] == 8123
