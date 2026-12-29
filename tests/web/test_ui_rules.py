"""The UI rules as checks on the rendered pages (ADR 0032 Decision 2, #234 AC-1, AC-8, AC-11).

Every page is rendered through ``TestClient`` over the seeded week; nothing here needs a
network or a key.
"""

import html
import re
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path

import pytest

from mealplanner.profile.models import DEFAULT_PROFILE
from mealplanner.profile.store import save_profile
from tests.web.plan_support import THURSDAY, MakeWithFake, db, without_tabbar
from tests.web.test_grocery import INFO
from tests.web.test_plan_confirm import confirm, hit_exclusion, pick_some
from tests.web.test_plan_selection import option_ids
from tests.web.test_recipe_preview import meal_of, show
from tests.web.test_recipes import planned, set_llm, steps_payload
from tests.web.test_stylesheet import print_block, read_css, rules

TABS = ["This week", "Groceries", "Recipes", "Profile"]
TAB_HREFS = ["/", "/grocery", "/recipes", "/profile"]

# page -> the tab that is current
CURRENT_TAB = {
    "/": "This week",
    "/plan (open)": "This week",
    "/plan (picked)": "This week",
    "/plan (confirmed)": "This week",
    "/plan (unavailable cards)": "This week",
    "/plan/options/{id}/recipe": "This week",
    "/grocery": "Groceries",
    "/recipes (none yet)": "Recipes",
    "/recipes": "Recipes",
    "/recipes/{id}": "Recipes",
    "/profile": "Profile",
    "/profile/edit": "Profile",
    "/profile/history": "Profile",
    "/profile/history/1": "Profile",
}


class Element:
    def __init__(self, tag: str, attrs: dict[str, str | None]) -> None:
        self.tag = tag
        self.attrs = attrs
        self.text: list[str] = []
        self.dish = ""

    @property
    def name(self) -> str:
        label = self.attrs.get("aria-label")
        return label if label else re.sub(r"\s+", " ", "".join(self.text)).strip()

    @property
    def role(self) -> str:
        return "link" if self.tag == "a" else "button"

    @property
    def classes(self) -> set[str]:
        return set((self.attrs.get("class") or "").split())


class Page(HTMLParser):
    """Collects links and buttons with their accessible names. Visually hidden text counts."""

    def __init__(self, source: str) -> None:
        super().__init__()
        self.controls: list[Element] = []
        self.tabs: list[Element] = []
        self._open: list[Element] = []
        self._in_tabbar = 0
        self._heading: tuple[str, list[str]] | None = None
        self._dish = ""
        self._in_article = False
        self.feed(source)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "nav" and a.get("class") == "tabbar":
            self._in_tabbar += 1
        if tag in ("article", "section"):
            self._dish = ""
        if tag == "article":
            self._in_article = "option" in (a.get("class") or "").split()
        # A dish name is a card's h3 or a recipe's title, not the recipe's "Steps" heading.
        if (tag == "h3" and self._in_article) or (
            tag == "h2" and "recipe-title" in (a.get("class") or "")
        ):
            self._heading = (tag, [])
        if tag == "a" and "href" in a or tag == "button":
            el = Element(tag, a)
            el.dish = self._dish
            self._open.append(el)
            self.controls.append(el)
            if self._in_tabbar:
                self.tabs.append(el)

    def handle_endtag(self, tag: str) -> None:
        if tag == "nav" and self._in_tabbar:
            self._in_tabbar -= 1
        if tag == "article":
            self._in_article = False
        if self._heading and tag == self._heading[0]:
            self._dish = re.sub(r"\s+", " ", "".join(self._heading[1])).strip()
            self._heading = None
        if self._open and self._open[-1].tag == tag:
            self._open.pop()

    def handle_data(self, data: str) -> None:
        for el in self._open:
            el.text.append(data)
        if self._heading:
            self._heading[1].append(data)

    @property
    def links(self) -> list[Element]:
        return [c for c in self.controls if c.role == "link"]


@pytest.fixture
def site(make_with_fake: MakeWithFake, tmp_path: Path) -> dict[str, str]:
    client, _fake = make_with_fake()
    client.app.state.grocery_info = INFO  # type: ignore[attr-defined]  # app.state is dynamic
    pages: dict[str, str] = {}

    def grab(label: str, path: str) -> None:
        r = client.get(path)
        assert r.status_code == 200, (label, r.status_code)
        pages[label] = r.text

    for path in ("/", "/profile", "/profile/edit", "/profile/history", "/profile/history/1"):
        grab(path, path)
    grab("/plan (open)", "/plan")

    oid = option_ids(tmp_path, "lunch")[0]
    set_llm(client, [steps_payload(meal_of(tmp_path, oid), "alpha")])
    assert show(client, oid).status_code == 303
    grab("/plan/options/{id}/recipe", f"/plan/options/{oid}/recipe")

    pick_some(client, tmp_path)
    grab("/plan (picked)", "/plan")
    hit_exclusion(tmp_path)  # picked and unpicked cards no longer fit the profile
    grab("/plan (unavailable cards)", "/plan")
    conn = db(tmp_path)
    try:
        save_profile(conn, 1, DEFAULT_PROFILE, now=THURSDAY)  # put the profile back
    finally:
        conn.close()
    assert confirm(client).status_code == 303
    grab("/plan (confirmed)", "/plan")
    grab("/grocery", "/grocery")
    grab("/recipes (none yet)", "/recipes")
    set_llm(client, [steps_payload(m, "bravo") for m in planned(tmp_path)])
    assert client.post("/recipes/generate", follow_redirects=False).status_code == 303
    grab("/recipes", "/recipes")
    grab("/recipes/{id}", f"/recipes/{planned(tmp_path)[0].option_id}")
    return pages


def test_site_covers_every_page(site: dict[str, str]) -> None:
    assert set(site) == set(CURRENT_TAB)


# --- tab bar -----------------------------------------------------------------------------


def test_tab_bar_on_every_page(site: dict[str, str]) -> None:
    for label, body in site.items():
        assert body.count('<nav class="tabbar" aria-label="Main">') == 1, label
        tabs = Page(body).tabs
        assert [t.name for t in tabs] == TABS, label
        assert [t.attrs["href"] for t in tabs] == TAB_HREFS, label
        current = [t.name for t in tabs if t.attrs.get("aria-current") == "page"]
        assert current == [CURRENT_TAB[label]], label
        assert all(t.attrs.get("aria-current") in (None, "page") for t in tabs), label


def test_tab_icons_are_hidden_svg(site: dict[str, str]) -> None:
    nav = re.search(r'<nav class="tabbar".*?</nav>', site["/"], re.S)
    assert nav
    assert len(re.findall(r'<svg[^>]*aria-hidden="true"', nav[0])) == 4


def test_home_links_are_gone(site: dict[str, str]) -> None:
    for label, body in site.items():
        assert "Home" not in [link.name for link in Page(body).links], label


def test_confirmed_plan_names_its_recipes_link(site: dict[str, str]) -> None:
    names = [link.name for link in Page(site["/plan (confirmed)"]).links]
    assert "This week's recipes" in names
    assert names.count("Recipes") == 1  # the tab only


# --- glyphs, inline code -----------------------------------------------------------------


def glyph_problems(body: str) -> list[str]:
    return [
        f"U+{ord(c):04X}"
        for c in html.unescape(body)
        if 0x2190 <= ord(c) <= 0x2BFF or ord(c) >= 0x1F000
    ]


def test_no_emoji_or_glyphs(site: dict[str, str]) -> None:
    for label, body in site.items():
        assert glyph_problems(body) == [], label


@pytest.mark.parametrize(
    "bad", ["&#10003;", "&#x2713;", "✓", "&check;", "\U0001f600", "&#128512;", "→"]
)
def test_glyph_checker_refuses(bad: str) -> None:
    assert glyph_problems(f"<p>Picked {bad}</p>")


APP_JS = '<script src="/static/app.js" defer></script>'
GROCERY_JS = '<script src="/static/grocery.js" defer></script>'


def script_problems(label: str, body: str) -> list[str]:
    """Rules of ADR 0032 Decision 2. A page may carry none of its file (the scripts come later)."""
    problems = []
    if re.search(r"<[a-z][^>]*\sstyle\s*=", body, re.I):
        problems.append("style attribute")
    if re.search(r"<[a-z][^>]*\son[a-z]+\s*=", body, re.I):
        problems.append("event-handler attribute")
    scripts = re.findall(r"<script\b[^>]*>.*?</script>", body, re.S | re.I)
    allowed = {"/plan": APP_JS, "/grocery": GROCERY_JS}.get(label.split(" ")[0])
    if len(scripts) > 1:
        problems.append("more than one script")
    problems.extend(f"script not allowed here: {s}" for s in scripts if s != allowed)
    return problems


def test_no_inline_style_or_script(site: dict[str, str]) -> None:
    for label, body in site.items():
        assert script_problems(label, body) == [], label


def page_with(extra: str) -> str:
    return f"<html><body><p>x</p>{extra}</body></html>"


@pytest.mark.parametrize(
    ("label", "extra", "fails"),
    [
        ("/plan (open)", "", False),
        ("/plan (open)", APP_JS, False),
        ("/plan (confirmed)", APP_JS, False),
        ("/grocery", GROCERY_JS, False),
        ("/", APP_JS, True),
        ("/", GROCERY_JS, True),
        ("/profile", APP_JS, True),
        ("/grocery", APP_JS, True),
        ("/plan (open)", GROCERY_JS, True),
        ("/plan (open)", APP_JS + APP_JS, True),
        ("/grocery", GROCERY_JS + APP_JS, True),
        ("/plan (open)", "<script>alert(1)</script>", True),
        ("/", '<p style="color: red">x</p>', True),
        ("/", '<button onclick="go()">Save</button>', True),
    ],
)
def test_script_checker(label: str, extra: str, fails: bool) -> None:
    assert bool(script_problems(label, page_with(extra))) is fails


def test_buttons_name_the_action(site: dict[str, str]) -> None:
    vague = {"submit", "ok", "go", "send"}
    for label, body in site.items():
        for c in Page(body).controls:
            if c.role == "button":
                assert c.name.lower() not in vague, (label, c.name)


# --- unique names ------------------------------------------------------------------------


def test_no_duplicate_link_names(site: dict[str, str]) -> None:
    for label, body in site.items():
        if label == "/plan/options/{id}/recipe":
            continue  # the preview repeats one back link at top and bottom; it is not a listed page
        seen: set[tuple[str, str]] = set()
        for c in Page(body).controls:
            key = (c.role, c.name)
            assert key not in seen, f"{label}: two {c.role}s named {c.name!r}"
            seen.add(key)


def test_open_plan_has_a_full_slate(site: dict[str, str]) -> None:
    buttons = [c for c in Page(site["/plan (open)"]).controls if "pick" in c.classes]
    assert len(buttons) == 16


def test_per_item_buttons_name_the_dish(site: dict[str, str]) -> None:
    controls = Page(site["/plan (open)"]).controls + Page(site["/plan (picked)"]).controls
    kinds = {"pick": "Pick", "unpick": "Picked", "replace": "Replace", "show-recipe": "Show recipe"}
    seen = set()
    for c in controls:
        for cls, verb in kinds.items():
            if cls in c.classes:
                assert c.dish.startswith("Test meal number"), c.dish
                assert c.name == f"{verb} {c.dish}", c.name
                seen.add(cls)
    assert seen == set(kinds)
    recipes = Page(site["/recipes"])
    regen = [c for c in recipes.controls if "regenerate" in c.classes]
    assert regen
    for c in regen:
        assert c.dish
        assert c.name == f"Regenerate {c.dish}", c.name
    one = [c for c in Page(site["/recipes/{id}"]).controls if "regenerate" in c.classes]
    assert one
    assert all(c.name == f"Regenerate {c.dish}" and c.dish for c in one)


def test_unavailable_cards_have_unique_button_names(site: dict[str, str]) -> None:
    controls = Page(site["/plan (unavailable cards)"]).controls
    unpick = [c.name for c in controls if "unpick" in c.classes]
    replace = [c.name for c in controls if "replace" in c.classes]
    assert unpick, "the page state has no picked unavailable card"
    assert replace, "the page state has no unpicked unavailable card"
    for name in unpick + replace:
        assert re.fullmatch(r"(Unpick|Replace) unavailable option \d+", name), name


def test_visible_text_stays_short(site: dict[str, str]) -> None:
    """The dish is in a visually hidden span, so the visible label stays "Pick"."""
    body = site["/plan (open)"]
    assert re.search(
        r'<button[^>]*class="button pick"[^>]*>(?:<svg.*?</svg>)?Pick'
        r'<span class="visually-hidden">',
        body,
        re.S,
    )


def test_picked_button_text_and_icon(site: dict[str, str]) -> None:
    """The state is carried by the button (text and icon), not by a separate label."""
    body = site["/plan (picked)"]
    buttons = re.findall(r'<button[^>]*class="button unpick"[^>]*>(.*?)</button>', body, re.S)
    assert len(buttons) == 3
    for button in buttons:
        assert re.match(r"<svg.*?</svg>Picked<span", button, re.S)
    assert "picked-label" not in body
    assert "&#10003;" not in body


# --- forms, errors and the profile pages (#243) ------------------------------------------

PROFILE_PAGES = ["/profile", "/profile/edit", "/profile/history", "/profile/history/1"]


def test_profile_page_links_are_not_default_looking(site: dict[str, str]) -> None:
    for label in PROFILE_PAGES:
        page = Page(site[label])
        for link in page.links:
            if link in page.tabs:
                continue
            assert {"button", "row"} & link.classes, (label, link.name)


def test_every_error_summary_is_a_card(site: dict[str, str]) -> None:
    for label, body in site.items():
        for tag in re.findall(r"<[a-z]+[^>]*error-summary[^>]*>", body):
            assert 'class="card error-summary"' in tag, (label, tag)


def test_every_fieldset_is_a_card(site: dict[str, str]) -> None:
    for label, body in site.items():
        for tag in re.findall(r"<fieldset[^>]*>", body):
            assert tag == '<fieldset class="card">', (label, tag)


def test_every_form_control_sits_in_a_field_or_row(site: dict[str, str]) -> None:
    """Number inputs, selects and textareas live in a ``.field`` with a label above; check
    boxes live in a ``.row``. No bare control is left in the default style."""
    for label, body in site.items():
        for kind in ("input", "select", "textarea"):
            for m in re.finditer(rf"<{kind}\b([^>]*)>", body):
                if 'type="hidden"' in m[1]:
                    continue
                before = body[: m.start()]
                opener = max(before.rfind('<div class="field">'), before.rfind('<div class="row'))
                assert opener != -1, (label, m[0])
                assert "</div>" not in before[opener:], (label, m[0])  # still inside that block


def test_no_eyebrow_labels(site: dict[str, str]) -> None:
    for label, body in site.items():
        assert not re.search(r'class="[^"]*(eyebrow|kicker|overline)', body), label
    css = read_css()
    assert not re.search(r"eyebrow|kicker|overline|uppercase", css)


def test_no_repeated_caption(site: dict[str, str]) -> None:
    """A hint or meta line is said once per page: no caption repeated on every card or row."""
    for label in PROFILE_PAGES:
        body = site[label]
        texts = [
            re.sub(r"\s+", " ", t).strip()
            for t in re.findall(
                r'<(?:p|span) class="(?:hint|meta)[^"]*">(.*?)</(?:p|span)>', body, re.S
            )
        ]
        repeated = {t for t in texts if texts.count(t) > 1}
        assert not repeated, (label, repeated)


# --- print -------------------------------------------------------------------------------


def test_print_hides_tab_bar() -> None:
    hidden = [
        s
        for sels, decls in rules(print_block(read_css()))
        if decls.get("display") == "none"
        for s in sels
    ]
    assert ".tabbar" in hidden


def test_tab_bar_is_fixed_and_main_reserves_room() -> None:
    def first(selector: str) -> dict[str, str]:
        return next(d for sels, d in rules(read_css()) if selector in sels)

    assert first(".tabbar")["position"] == "fixed"
    assert first(".tabbar")["bottom"] == "0"
    assert "var(--tabbar-h)" in first("main")["padding-bottom"]
    assert first(".tabbar a")["min-height"] == "44px"


# --- the narrowed tests' helper (ADR 0032 Decision 6) ------------------------------------


def test_without_tabbar_accepts_the_real_bar_and_removes_it(site: dict[str, str]) -> None:
    stripped = without_tabbar(site["/plan (open)"])
    assert 'class="tabbar"' not in stripped
    assert "/grocery" not in stripped


@pytest.mark.parametrize(
    "tweak",
    [
        lambda b: b.replace("</nav>", "<p>Grocery list</p></nav>"),
        lambda b: b.replace("</nav>", '<a href="/grocery/x">More</a></nav>'),
        lambda b: b.replace("</nav>", '<form action="/recipes/1"><button>Go</button></form></nav>'),
        lambda b: b.replace("<span>Recipes</span>", "<span>Recipes and steps</span>"),
        lambda b: b.replace('href="/recipes"', 'href="/recipes/1"'),
    ],
)
def test_without_tabbar_refuses_other_content(
    site: dict[str, str], tweak: Callable[[str], str]
) -> None:
    with pytest.raises(AssertionError):
        without_tabbar(tweak(site["/plan (open)"]))
