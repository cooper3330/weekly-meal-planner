"""The self-hosted font (#234 AC-35, ADR 0036): files, budget, licence, CSS, preloads, serving.

Offline: nothing here needs a network or a key.
"""

import hashlib
import re

import pytest
from fastapi.testclient import TestClient

from tests.web import test_shell, test_ui_rules
from tests.web.plan_support import ROOT
from tests.web.test_stylesheet import read_css, rules, strip_comments

# The fixtures of the shell and UI-rule tests, shared by name.
client = test_shell.client
site = test_ui_rules.site

FONT_DIR = ROOT / "src" / "mealplanner" / "web" / "static" / "fonts"
LICENCE_DIR = ROOT / "docs" / "licences" / "bricolage-grotesque"
FILES = ["bricolage-grotesque-400.woff2", "bricolage-grotesque-700.woff2"]
PER_FILE = 40 * 1024
TOTAL = 80 * 1024


def budget_problems(sizes: list[int]) -> list[str]:
    problems = [f"file of {s} bytes is over {PER_FILE}" for s in sizes if s > PER_FILE]
    if sum(sizes) > TOTAL:
        problems.append(f"total {sum(sizes)} is over {TOTAL}")
    return problems


def font_face_problems(css: str) -> list[str]:
    css = strip_comments(css)
    blocks = re.findall(r"@font-face\s*\{([^{}]*)\}", css)
    problems = [] if len(blocks) == 2 else [f"{len(blocks)} @font-face rules, not 2"]
    weights = []
    for body in blocks:
        decls = {p.strip(): v.strip() for p, v in re.findall(r"([\w-]+)\s*:\s*([^;]+)", body)}
        if decls.get("font-display") != "optional":
            problems.append(f"font-display is {decls.get('font-display')}")
        if not re.fullmatch(
            r'url\("/static/fonts/[\w.-]+\.woff2"\) format\("woff2"\)', decls.get("src", "")
        ):
            problems.append(f"src is {decls.get('src')}")
        if decls.get("font-family") != '"Bricolage Grotesque"':
            problems.append(f"font-family is {decls.get('font-family')}")
        weights.append(decls.get("font-weight"))
    if sorted(w or "" for w in weights) != ["400", "700"]:
        problems.append(f"weights are {weights}")
    return problems


def preload_problems(page: str) -> list[str]:
    links = re.findall(r"<link\b[^>]*>", page)
    preloads = [link for link in links if re.search(r'rel="preload"', link)]
    problems = [] if len(preloads) == 2 else [f"{len(preloads)} preloads, not 2"]
    hrefs = []
    for link in preloads:
        href = re.search(r'href="([^"]*)"', link)
        hrefs.append(href[1] if href else "")
        if not href or not href[1].startswith("/static/fonts/"):
            problems.append(f"preload href: {link}")
        if 'as="font"' not in link or 'type="font/woff2"' not in link:
            problems.append(f"preload type: {link}")
        if not re.search(r"\scrossorigin(\s|>|=)", link):
            problems.append(f"preload without crossorigin: {link}")
    if sorted(hrefs) != sorted(f"/static/fonts/{f}" for f in FILES):
        problems.append(f"preload files: {hrefs}")
    sheet = page.find('href="/static/app.css"')
    first = [page.find(f'href="/static/fonts/{f}"') for f in FILES]
    if sheet == -1 or any(i == -1 or i > sheet for i in first):
        problems.append("preloads are not before the stylesheet")
    return problems


def test_font_files_present_and_woff2() -> None:
    for name in FILES:
        assert (FONT_DIR / name).read_bytes()[:4] == b"wOF2", name


def test_font_budget() -> None:
    sizes = [(FONT_DIR / name).stat().st_size for name in FILES]
    assert budget_problems(sizes) == []


@pytest.mark.parametrize(
    "sizes",
    [[41 * 1024], [39 * 1024, 42 * 1024], [39 * 1024, 39 * 1024, 3 * 1024]],
)
def test_budget_checker_refuses(sizes: list[int]) -> None:
    assert budget_problems(sizes)


def test_budget_checker_allows_the_limits() -> None:
    assert budget_problems([40 * 1024, 40 * 1024]) == []


def test_font_licence_in_repo() -> None:
    text = (LICENCE_DIR / "OFL.txt").read_text(encoding="utf-8")
    assert "SIL OPEN FONT LICENSE Version 1.1" in text
    assert not (FONT_DIR / "OFL.txt").exists()  # outside static/, so every served file is scanned


def test_font_checksums_match_readme() -> None:
    readme = (LICENCE_DIR / "README.md").read_text(encoding="utf-8")
    for name in FILES:
        data = (FONT_DIR / name).read_bytes()
        row = re.search(rf"`{re.escape(name)}`\s*\|\s*([\d,]+)\s*\|\s*`([0-9a-f]{{64}})`", readme)
        assert row, name
        assert int(row[1].replace(",", "")) == len(data), name
        assert row[2] == hashlib.sha256(data).hexdigest(), name


def test_font_face_rules() -> None:
    assert font_face_problems(read_css()) == []


@pytest.mark.parametrize(
    "bad",
    [
        (
            '@font-face{font-family:"Bricolage Grotesque";font-weight:400;font-display:swap;'
            'src:url("/static/fonts/a.woff2") format("woff2");}'
            '@font-face{font-family:"Bricolage Grotesque";font-weight:700;font-display:optional;'
            'src:url("/static/fonts/b.woff2") format("woff2");}'
        ),
        (
            '@font-face{font-family:"Bricolage Grotesque";font-weight:400;font-display:optional;'
            'src:url("https://example.com/a.woff2") format("woff2");}'
            '@font-face{font-family:"Bricolage Grotesque";font-weight:700;font-display:optional;'
            'src:url("/static/fonts/b.woff2") format("woff2");}'
        ),
        (
            '@font-face{font-family:"Bricolage Grotesque";font-weight:400;font-display:optional;'
            'src:url("/static/fonts/a.woff2") format("woff2");}'
        ),
    ],
)
def test_font_face_checker_refuses(bad: str) -> None:
    assert font_face_problems(bad)


def test_body_font_stack_ends_generic() -> None:
    found = [
        d["font-family"] for sel, d in rules(read_css()) if "body" in sel and "font-family" in d
    ]
    assert found == ['"Bricolage Grotesque", system-ui, sans-serif']


def test_no_other_font_family() -> None:
    css = strip_comments(read_css())
    families = re.findall(r"font-family\s*:\s*([^;}]+)", css)
    # the two @font-face names, the body stack, and monospace only if one exists today
    # (and "inherit", which names no family: form controls follow the body)
    allowed = {
        "inherit",
        '"Bricolage Grotesque"',
        '"Bricolage Grotesque", system-ui, sans-serif',
        "monospace",
    }
    assert {f.strip() for f in families} <= allowed, families


def test_font_preloads(site: dict[str, str]) -> None:
    for label, body in site.items():
        assert preload_problems(body) == [], label


def test_preload_checker_refuses_missing_crossorigin(site: dict[str, str]) -> None:
    body = site["/"].replace(" crossorigin>", ">", 1)
    assert preload_problems(body)


def test_preload_checker_refuses_extra_preload(site: dict[str, str]) -> None:
    body = site["/"].replace("</head>", '<link rel="preload" href="/x.js" as="script"></head>')
    assert preload_problems(body)


@pytest.mark.parametrize("name", FILES)
def test_font_served(client: TestClient, name: str) -> None:
    r = client.get(f"/static/fonts/{name}")
    assert r.status_code == 200
    assert r.headers["content-type"] == "font/woff2"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.content[:4] == b"wOF2"


@pytest.mark.parametrize("selector", ["button", "input", "select", "textarea"])
def test_controls_follow_the_body_font(selector: str) -> None:
    found = [
        d["font-family"] for sel, d in rules(read_css()) if selector in sel and "font-family" in d
    ]
    assert found == ["inherit"]
