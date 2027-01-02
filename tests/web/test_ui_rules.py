"""The UI rules as checks on the rendered pages (ADR 0032 Decision 2, #234 AC-1, AC-8, AC-11).

Every page is rendered through ``TestClient`` over the seeded week; nothing here needs a
network or a key.
"""

import html
import re
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from mealplanner.app import create_app
from mealplanner.config import load_settings
from mealplanner.llm.errors import LLMUnavailableError
from mealplanner.llm.fake import FakeLLMClient
from mealplanner.nutrition.exclusions import ExclusionTerm
from mealplanner.planning.week import week_start_for
from mealplanner.profile.models import DEFAULT_PROFILE
from mealplanner.profile.store import save_profile
from mealplanner.web import format as fmt
from mealplanner.web import messages
from tests.web.plan_support import (
    CAT,
    OWNER,
    ROOT,
    THURSDAY,
    MakeWithFake,
    batch,
    db,
    good_slate,
    option,
    without_tabbar,
)
from tests.web.test_grocery import INFO
from tests.web.test_plan_confirm import confirm, hit_exclusion, pick_some
from tests.web.test_plan_selection import option_ids
from tests.web.test_recipe_preview import meal_of, show
from tests.web.test_recipes import JUNK, planned, set_llm, steps_payload
from tests.web.test_stylesheet import print_block, read_css, rules

TABS = ["This week", "Groceries", "Recipes", "Profile"]
TAB_HREFS = ["/", "/grocery", "/recipes", "/profile"]

# page -> the tab that is current
CURRENT_TAB = {
    "/": "This week",
    "/ (no profile)": "This week",
    "/ (no slate)": "This week",
    "/ (picked)": "This week",
    "/ (unavailable picks)": "This week",
    "/ (confirmed)": "This week",
    "/ (confirmed unavailable)": "This week",
    "/plan (open)": "This week",
    "/plan (picked)": "This week",
    "/plan (confirmed)": "This week",
    "/plan (unavailable cards)": "This week",
    "/plan/options/{id}/recipe": "This week",
    "/plan/options/{id}/recipe (none yet)": "This week",
    "/grocery": "Groceries",
    "/recipes (open week)": "Recipes",
    "/recipes (no meals)": "Recipes",
    "/recipes (unavailable)": "Recipes",
    "/recipes (none yet)": "Recipes",
    "/recipes": "Recipes",
    "/recipes/{id}": "Recipes",
    "/profile": "Profile",
    "/profile/edit": "Profile",
    "/profile/history": "Profile",
    "/profile/history/1": "Profile",
    "/profile/learned (empty)": "Profile",
    "/profile/learned": "Profile",
    # The error states (#267, AC-42): each failure, drawn beside its source.
    "/profile/edit (field error)": "Profile",
    "/plan (generate failed)": "This week",
    "/plan (reroll failed)": "This week",
    "/plan (limit below picks)": "This week",
    "/recipes/{id} (make failed)": "Recipes",
    # The week pages (#297, ADR 0038).
    "/weeks": "This week",
    "/weeks/{week_start}": "This week",
    "/weeks/{week_start} (rated)": "This week",
    "/weeks/{week_start} (unavailable meals)": "This week",
    "/weeks/{week_start} (note too long)": "This week",
    "/weeks/{week_start} (editing)": "This week",
    "/weeks/{week_start} (key point error)": "This week",
    "/weeks/{week_start} (not summarized)": "This week",
}
ERROR_STATES = [
    "/weeks/{week_start} (key point error)",
    "/weeks/{week_start} (not summarized)",
    "/profile/edit (field error)",
    "/plan (generate failed)",
    "/plan (reroll failed)",
    "/plan (limit below picks)",
    "/recipes/{id} (make failed)",
    "/weeks/{week_start} (note too long)",
]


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

    def keep(label: str, r: Response, status: int = 200) -> None:
        assert r.status_code == status, (label, r.status_code)
        pages[label] = r.text

    def grab(label: str, path: str) -> None:
        keep(label, client.get(path))

    for path in ("/", "/profile", "/profile/edit", "/profile/history", "/profile/history/1"):
        grab(path, path)
    grab("/profile/learned (empty)", "/profile/learned")
    # A profile field error: Servings 0 is refused with a 400 and nothing is saved.
    bad_profile = {
        "servings": "0",
        "max_cook_minutes": "30",
        "skill": "beginner",
        "repeat_after_weeks": "2",
        "preferences": "",
    }
    keep("/profile/edit (field error)", client.post("/profile", data=bad_profile), 400)
    keep("/plan (generate failed)", failed_generate(tmp_path / "generate"), 502)
    keep("/ (no profile)", fresh_home(tmp_path / "no-profile", profile=False))
    keep("/ (no slate)", fresh_home(tmp_path / "no-slate", profile=True))
    keep("/recipes (no meals)", no_meals_recipes(tmp_path / "no-meals"))
    grab("/plan (open)", "/plan")
    grab("/recipes (open week)", "/recipes")
    # A failed Replace: the model is down, so the card says so (and no other card does).
    set_llm(client, [LLMUnavailableError("down")])
    dinner = option_ids(tmp_path, "dinner")[0]
    keep("/plan (reroll failed)", client.post(f"/plan/options/{dinner}/reroll"), 503)

    oid = option_ids(tmp_path, "lunch")[0]
    set_llm(client, [steps_payload(meal_of(tmp_path, oid), "alpha")])
    assert show(client, oid).status_code == 303
    grab("/plan/options/{id}/recipe", f"/plan/options/{oid}/recipe")
    unseen = option_ids(tmp_path, "dinner")[1]
    grab("/plan/options/{id}/recipe (none yet)", f"/plan/options/{unseen}/recipe")

    pick_some(client, tmp_path)
    grab("/plan (picked)", "/plan")
    grab("/ (picked)", "/")
    # A limit below the picks: two lunches are picked, so a limit of 0 is refused (409).
    below = client.post("/plan/limits", data={"lunch_limit": "0", "dinner_limit": "5"})
    keep("/plan (limit below picks)", below, 409)
    hit_exclusion(tmp_path)  # picked and unpicked cards no longer fit the profile
    grab("/plan (unavailable cards)", "/plan")
    grab("/ (unavailable picks)", "/")
    conn = db(tmp_path)
    try:
        save_profile(conn, 1, DEFAULT_PROFILE, now=THURSDAY)  # put the profile back
    finally:
        conn.close()
    assert confirm(client).status_code == 303
    grab("/plan (confirmed)", "/plan")
    grab("/ (confirmed)", "/")
    week = week_start_for(THURSDAY.astimezone().date()).isoformat()
    grab("/weeks", "/weeks")
    grab("/weeks/{week_start}", f"/weeks/{week}")
    meal_id = planned(tmp_path)[0].option_id
    feedback = f"/weeks/{week}/meals/{meal_id}/feedback"
    assert client.post(feedback, data={"rating": "like"}, follow_redirects=False).status_code == 303
    note = {"rating": "like", "note": "Loved the sauce."}
    set_llm(client, [{"tags": [{"direction": "likes", "kind": "ingredient", "subject": "sauce"}]}])
    assert client.post(feedback, data=note, follow_redirects=False).status_code == 303
    grab("/weeks/{week_start} (rated)", f"/weeks/{week}")
    # Key points (#298): one drawn as an edit form, a refused edit, and a failed summary.
    conn = db(tmp_path)
    try:
        tag_id = conn.execute("SELECT id FROM note_tags").fetchone()["id"]
    finally:
        conn.close()
    grab("/weeks/{week_start} (editing)", f"/weeks/{week}?edit={tag_id}")
    refused = {"direction": "likes", "kind": "dish", "subject": "a<b"}
    keep(
        "/weeks/{week_start} (key point error)",
        client.post(f"/feedback/tags/{tag_id}", data=refused),
        400,
    )
    other_meal = f"/weeks/{week}/meals/{planned(tmp_path)[1].option_id}/feedback"
    assert (
        client.post(other_meal, data={"rating": "dislike"}, follow_redirects=False).status_code
        == 303
    )
    set_llm(client, [LLMUnavailableError("down")])
    failed = {"rating": "dislike", "note": "Too bland."}
    assert client.post(other_meal, data=failed, follow_redirects=False).status_code == 303
    grab("/weeks/{week_start} (not summarized)", f"/weeks/{week}")
    grab("/profile/learned", "/profile/learned")  # a used dish and a used key point
    clear = {"rating": "none"}  # later states are drawn without the failed summary
    assert client.post(other_meal, data=clear, follow_redirects=False).status_code == 303
    too_long = {"rating": "like", "note": "x" * 501}
    keep("/weeks/{week_start} (note too long)", client.post(feedback, data=too_long), 400)
    grab("/grocery", "/grocery")
    grab("/recipes (none yet)", "/recipes")
    set_llm(client, [steps_payload(m, "bravo") for m in planned(tmp_path)])
    assert client.post("/recipes/generate", follow_redirects=False).status_code == 303
    grab("/recipes", "/recipes")
    first = planned(tmp_path)[0].option_id
    grab("/recipes/{id}", f"/recipes/{first}")
    # A failed "Make a new recipe": the model sends nothing usable, and the old recipe stays.
    set_llm(client, [JUNK] * 3)
    regenerate = client.post(f"/recipes/{first}/regenerate", follow_redirects=False)
    keep("/recipes/{id} (make failed)", regenerate, 502)
    # A planned meal that no longer fits: the week's recipes say so, and the home row links on.
    hit_exclusion(tmp_path)
    grab("/recipes (unavailable)", "/recipes")
    grab("/ (confirmed unavailable)", "/")
    grab("/weeks/{week_start} (unavailable meals)", f"/weeks/{week}")
    return pages


def fresh_home(data_dir: Path, *, profile: bool) -> Response:
    """The home page of a data directory with no slate, with or without a saved profile."""
    data_dir.mkdir()
    settings = load_settings(
        {
            "MEALPLANNER_PHOTOS": "off",
            "MEALPLANNER_DATA_DIR": str(data_dir),
            "MEALPLANNER_OWNER_LOGIN": "owner@example.com",
        }
    )
    app = create_app(settings, llm_client=FakeLLMClient([]), catalog=CAT, clock=lambda: THURSDAY)
    with TestClient(app, base_url="http://localhost", headers=OWNER) as other:
        if profile:
            conn = db(data_dir)
            try:
                save_profile(conn, 1, DEFAULT_PROFILE, now=THURSDAY)
            finally:
                conn.close()
        response: Response = other.get("/")
        return response


def no_meals_recipes(data_dir: Path) -> Response:
    """A confirmed week with no picks: /recipes says no meals are planned."""
    data_dir.mkdir()
    settings = load_settings(
        {
            "MEALPLANNER_PHOTOS": "off",
            "MEALPLANNER_DATA_DIR": str(data_dir),
            "MEALPLANNER_OWNER_LOGIN": "owner@example.com",
        }
    )
    fake = FakeLLMClient(good_slate(1, 1))
    app = create_app(settings, llm_client=fake, catalog=CAT, clock=lambda: THURSDAY)
    with TestClient(app, base_url="http://localhost", headers=OWNER) as other:
        conn = db(data_dir)
        try:
            save_profile(conn, 1, DEFAULT_PROFILE, now=THURSDAY)
        finally:
            conn.close()
        form = {"lunch_count": "1", "dinner_count": "1"}
        assert other.post("/plan/generate", data=form, follow_redirects=False).status_code == 303
        assert confirm(other).status_code == 303
        response: Response = other.get("/recipes")
        return response


def failed_generate(data_dir: Path) -> Response:
    """Find meals on a fresh week where every option is refused: a 502 beside the form."""
    data_dir.mkdir()
    settings = load_settings(
        {
            "MEALPLANNER_PHOTOS": "off",
            "MEALPLANNER_DATA_DIR": str(data_dir),
            "MEALPLANNER_OWNER_LOGIN": "owner@example.com",
        }
    )
    soy = batch(option(5, name="Soy Glazed Bowl", extra=(("soy_sauce", 1, "tbsp"),)))
    app = create_app(
        settings, llm_client=FakeLLMClient([soy] * 3), catalog=CAT, clock=lambda: THURSDAY
    )
    no_soy = DEFAULT_PROFILE.model_copy(update={"exclusions": frozenset({ExclusionTerm.soy})})
    with TestClient(app, base_url="http://localhost", headers=OWNER) as other:
        conn = db(data_dir)
        try:
            save_profile(conn, 1, no_soy, now=THURSDAY)
        finally:
            conn.close()
        response: Response = other.post(
            "/plan/generate", data={"lunch_count": "1", "dinner_count": "1"}
        )
        return response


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
        assert c.name == f"Make a new recipe {c.dish}", c.name
    one = [c for c in Page(site["/recipes/{id}"]).controls if "regenerate" in c.classes]
    assert one
    assert all(c.name == f"Make a new recipe {c.dish}" and c.dish for c in one)


def test_unavailable_cards_have_unique_button_names(site: dict[str, str]) -> None:
    controls = Page(site["/plan (unavailable cards)"]).controls
    unpick = [c.name for c in controls if "unpick" in c.classes]
    replace = [c.name for c in controls if "replace" in c.classes]
    assert unpick, "the page state has no picked unavailable card"
    assert replace, "the page state has no unpicked unavailable card"
    for name in unpick + replace:
        assert re.fullmatch(r"(Remove pick|Replace) unavailable option \d+", name), name


def test_visible_text_stays_short(site: dict[str, str]) -> None:
    """The dish is in a visually hidden span, so the visible label stays "Pick"."""
    body = site["/plan (open)"]
    assert re.search(
        r'<button[^>]*class="button tonal pick"[^>]*>(?:<svg.*?</svg>)?Pick'
        r'<span class="visually-hidden">',
        body,
        re.S,
    )


def test_picked_button_text_and_icon(site: dict[str, str]) -> None:
    """The state is carried by the button (text and icon), not by a separate label."""
    body = site["/plan (picked)"]
    buttons = re.findall(r'<button[^>]*class="button tonal unpick"[^>]*>(.*?)</button>', body, re.S)
    assert len(buttons) == 3
    for button in buttons:
        assert re.match(r"<svg.*?</svg>Picked<span", button, re.S)
    assert "picked-label" not in body
    assert "&#10003;" not in body


# --- forms, errors and the profile pages (#243) ------------------------------------------

PROFILE_PAGES = [
    "/profile",
    "/profile/edit",
    "/profile/history",
    "/profile/history/1",
    "/profile/learned",
]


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


def repeated_captions(body: str) -> set[str]:
    texts = [
        re.sub(r"\s+", " ", t).strip()
        for t in re.findall(
            r'<(?:p|span) class="(?:hint|meta)[^"]*">(.*?)</(?:p|span)>', body, re.S
        )
    ]
    return {t for t in texts if texts.count(t) > 1}


def test_no_repeated_caption(site: dict[str, str]) -> None:
    """A hint or meta line is said once per page: no caption repeated on every card or row.

    Every page in the site is checked, the recipe pages too (#240 put them in columns).
    """
    for label, body in site.items():
        assert not repeated_captions(body), (label, repeated_captions(body))


def test_caption_checker_does_not_over_match(tmp_path: Path) -> None:
    """A slate with one card per section has nothing to repeat, and the checker says so."""
    settings = load_settings(
        {
            "MEALPLANNER_PHOTOS": "off",
            "MEALPLANNER_DATA_DIR": str(tmp_path),
            "MEALPLANNER_OWNER_LOGIN": "owner@example.com",
        }
    )
    fake = FakeLLMClient(good_slate(1, 1))
    app = create_app(settings, llm_client=fake, catalog=CAT, clock=lambda: THURSDAY)
    with TestClient(app, base_url="http://localhost", headers=OWNER) as client:
        conn = db(tmp_path)
        try:
            save_profile(conn, 1, DEFAULT_PROFILE, now=THURSDAY)
        finally:
            conn.close()
        form = {"lunch_count": "1", "dinner_count": "1"}
        assert client.post("/plan/generate", data=form, follow_redirects=False).status_code == 303
        body = client.get("/plan").text
    assert body.count("<article") == 2
    assert repeated_captions(body) == set()
    two = '<p class="hint">Same</p><p class="hint">Same</p><p class="meta">Other</p>'
    assert repeated_captions(two) == {"Same"}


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


# --- the page frame and the component system (#264, ADR 0035) ----------------------------

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}


class Node:
    def __init__(self, tag: str, attrs: dict[str, str | None], parent: "Node | None") -> None:
        self.tag = tag
        self.attrs = attrs
        self.parent = parent
        self.children: list[Node] = []
        self.data: list[str] = []

    @property
    def classes(self) -> set[str]:
        return set((self.attrs.get("class") or "").split())

    def walk(self) -> list["Node"]:
        found: list[Node] = []
        for child in self.children:
            found.append(child)
            found.extend(child.walk())
        return found

    @property
    def text(self) -> str:
        parts = ["".join(self.data), *(c.text for c in self.children)]
        return re.sub(r"\s+", " ", "".join(parts)).strip()

    @property
    def previous(self) -> "Node | None":
        if self.parent is None:
            return None
        siblings = self.parent.children
        i = siblings.index(self)
        return siblings[i - 1] if i else None


class Tree(HTMLParser):
    def __init__(self, source: str) -> None:
        super().__init__()
        self.root = Node("#root", {}, None)
        self._cur = self.root
        self.feed(source)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, dict(attrs), self._cur)
        self._cur.children.append(node)
        if tag not in VOID:
            self._cur = node

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._cur.children.append(Node(tag, dict(attrs), self._cur))

    def handle_endtag(self, tag: str) -> None:
        node: Node | None = self._cur
        while node is not None and node.tag != tag:
            node = node.parent
        if node is not None and node.parent is not None:
            self._cur = node.parent

    def handle_data(self, data: str) -> None:
        self._cur.data.append(data)


def tree(source: str) -> Node:
    return Tree(source).root


def find(root: Node, tag: str) -> list[Node]:
    return [n for n in root.walk() if n.tag == tag]


# Title block (AC-38)


def test_every_page_starts_with_title_block(site: dict[str, str]) -> None:
    for label, body in site.items():
        root = tree(body)
        (main,) = find(root, "main")
        assert main.children, label
        assert main.children[0].tag == "h1", (label, main.children[0].tag)
        assert len(find(root, "h1")) == 1, label
        subs = [c for c in main.children if "sub" in c.classes]
        assert all(s.tag == "p" and s.previous is main.children[0] for s in subs), label


def test_pages_open_main_with_the_macro() -> None:
    """Every template that extends the layout calls ``title_block`` before anything else."""
    pages = [p for p in TEMPLATES.glob("*.html") if '{% extends "base.html" %}' in p.read_text()]
    assert len(pages) >= 9
    for page in pages:
        source = page.read_text()
        assert re.search(r"\{% block content %\}\s*(\{%[^%]*%\}\s*)*\{\{ title_block\(", source), (
            page.name
        )
        assert "<h1" not in source, page.name


# Borders (AC-37)


def draws_line(node: Node) -> bool:
    """An element drawn with a line on all four sides (a hidden input draws nothing)."""
    if node.tag == "input":
        return node.attrs.get("type") != "hidden"
    if node.tag in ("select", "textarea"):
        return True
    classes = node.classes
    return "check" in classes or ("option" in classes and bool({"picked", "unavailable"} & classes))


def is_divider(node: Node) -> bool:
    before = node.previous
    return before is not None and any(
        c in node.classes and c in before.classes for c in ("row", "item", "recipe-item")
    )


def bordered_problems(source: str) -> list[str]:
    problems: list[str] = []
    for node in tree(source).walk():
        if draws_line(node):
            name = f"{node.tag}.{'.'.join(sorted(node.classes))}"
            problems.extend(
                f"{name} holds {inner.tag}"
                for inner in node.walk()
                if draws_line(inner) or is_divider(inner)
            )
    return problems


def test_no_bordered_container_holds_bordered_children(site: dict[str, str]) -> None:
    for label, body in site.items():
        assert bordered_problems(body) == [], label


def check_row(name: str) -> str:
    return (
        f'<li class="item"><form><button class="check" role="checkbox">{name}</button></form></li>'
    )


@pytest.mark.parametrize(
    ("fragment", "fails"),
    [
        (f'<ul class="items">{check_row("a")}{check_row("b")}</ul>', False),
        ('<div class="card"><div class="field"><input type="number"></div></div>', False),
        (
            (
                '<article class="option picked"><form><input type="hidden" name="x">'
                "<button>Pick</button></form></article>"
            ),
            False,
        ),
        ('<article class="option picked"><input type="number"></article>', True),
        (
            (
                '<article class="option picked">'
                '<div class="row">a</div><div class="row">b</div></article>'
            ),
            True,
        ),
        ('<article class="option unavailable"><select><option>a</option></select></article>', True),
        ('<ul class="items">' + check_row("a") + "</ul>", False),
    ],
)
def test_bordered_checker(fragment: str, fails: bool) -> None:
    assert bool(bordered_problems(fragment)) is fails


# One primary per page (AC-36, ADR 0035 Decision 2)

# The week page's filled buttons are the submits of a note (ADR 0035 Decision 2, amended by
# ADR 0038): each starts with one of these names (the meal's name follows, visually hidden).
SUBMITS = ("Save note", "Summarize again", "Save key point")

PRIMARY: dict[str, Any] = {
    "/": "Choose this week's meals",
    "/ (no profile)": "Choose this week's meals",
    "/ (no slate)": "Choose this week's meals",
    "/ (picked)": "Choose this week's meals",
    "/ (unavailable picks)": "Choose this week's meals",
    "/ (confirmed)": "Choose this week's meals",
    "/ (confirmed unavailable)": "Choose this week's meals",
    "/plan (open)": "Review picks",
    "/plan (picked)": "Review picks",
    "/plan (unavailable cards)": "Review picks",
    "/plan (confirmed)": "Grocery list",
    "/plan/options/{id}/recipe": "Back to this week's options",
    "/plan/options/{id}/recipe (none yet)": "Show recipe",
    "/grocery": "Back to this week's plan",
    "/recipes (open week)": "Go to this week's plan",
    "/recipes (no meals)": "Back to this week's plan",
    "/recipes (unavailable)": "Go to this week's plan",
    "/recipes (none yet)": "Get recipes",
    "/recipes": "Back to this week's plan",
    "/recipes/{id}": "All recipes",
    "/profile": "Edit",
    "/profile/edit": "Save profile",
    "/profile/history": "Back to your profile",
    "/profile/history/1": "Your profile",
    # No primary: "Back to your profile" is a text link (owner's UI review of #303, rule 3.6).
    "/profile/learned (empty)": None,
    "/profile/learned": None,
    "/profile/edit (field error)": "Save profile",
    "/plan (generate failed)": "Find meals",
    "/plan (reroll failed)": "Review picks",
    "/plan (limit below picks)": "Review picks",
    "/recipes/{id} (make failed)": "All recipes",
    "/weeks": "Back to this week's plan",
    "/weeks/{week_start}": SUBMITS,
    "/weeks/{week_start} (rated)": SUBMITS,
    "/weeks/{week_start} (unavailable meals)": SUBMITS,
    "/weeks/{week_start} (note too long)": SUBMITS,
    "/weeks/{week_start} (editing)": SUBMITS,
    "/weeks/{week_start} (key point error)": SUBMITS,
    "/weeks/{week_start} (not summarized)": SUBMITS,
}


def primaries(body: str) -> list[str]:
    return [c.name for c in Page(body).controls if "primary" in c.classes]


def test_primary_map_covers_every_page_state(site: dict[str, str]) -> None:
    assert set(site) == set(PRIMARY)


def test_one_primary_per_page(site: dict[str, str]) -> None:
    for label, body in site.items():
        if PRIMARY[label] is SUBMITS:
            continue
        expected = [] if PRIMARY[label] is None else [PRIMARY[label]]
        assert primaries(body) == expected, label


def test_the_learned_page_has_no_primary_and_a_text_link_back(site: dict[str, str]) -> None:
    for label in ("/profile/learned (empty)", "/profile/learned"):
        back = [c for c in Page(site[label]).controls if c.name == "Back to your profile"]
        assert len(back) == 1, label
        assert "text" in back[0].classes, label
        assert back[0].attrs["href"] == "/profile", label


def test_the_only_primaries_on_a_week_page_are_submits(site: dict[str, str]) -> None:
    """ADR 0035 Decision 2, amended (#298): a note's submit buttons are primaries, so a week page
    with several open notes has several. Nothing else on it is primary, and "All weeks" is a text
    link."""
    seen = 0
    for label, body in site.items():
        if PRIMARY[label] is not SUBMITS:
            continue
        found = primaries(body)
        seen += len(found)
        assert all(name.startswith(SUBMITS) for name in found), (label, found)
        all_weeks = [c for c in Page(body).controls if c.name == "All weeks"]
        assert len(all_weeks) == 1, label
        assert "text" in all_weeks[0].classes, label
    assert seen >= 4


RECIPE_PAGES = [label for label in PRIMARY if label.startswith(("/recipes", "/plan/options"))]


def test_recipe_pages_one_primary(site: dict[str, str]) -> None:
    assert len(RECIPE_PAGES) >= 8
    for label in RECIPE_PAGES:
        assert primaries(site[label]) == [PRIMARY[label]], label


HOME_STATES = [label for label in CURRENT_TAB if label == "/" or label.startswith("/ (")]


def images(node: Node) -> list[Node]:
    """An image is an ``<img>`` or the plate tile; ``svg.icon`` glyphs are not images."""
    return [n for n in node.walk() if n.tag == "img" or (n.tag == "svg" and "plate" in n.classes)]


def test_home_has_one_image_below_title(site: dict[str, str]) -> None:
    assert len(HOME_STATES) == 7
    for label in HOME_STATES:
        (main,) = find(tree(site[label]), "main")
        found = images(main)
        assert len(found) == 1, label  # picks with photos still show one image
        order = main.walk()
        h1 = next(n for n in order if n.tag == "h1")
        assert order.index(h1) < order.index(found[0]), label
        for row in (n for n in order if n.tag == "a" and "row" in n.classes):
            assert images(row) == [], label  # a pick is text only


def test_one_primary_when_every_meal_is_picked(
    make_with_fake: MakeWithFake, tmp_path: Path
) -> None:
    client, _fake = make_with_fake()
    for meal in ("lunch", "dinner"):
        for oid in option_ids(tmp_path, meal)[:5]:
            assert (
                client.post(f"/plan/options/{oid}/pick", follow_redirects=False).status_code == 303
            )
    body = client.get("/plan").text
    assert body.count("Picked<span") == 10
    assert primaries(body) == ["Review picks"]


def test_one_primary_in_the_generate_error_state(tmp_path: Path) -> None:
    settings = load_settings(
        {
            "MEALPLANNER_PHOTOS": "off",
            "MEALPLANNER_DATA_DIR": str(tmp_path),
            "MEALPLANNER_OWNER_LOGIN": "owner@example.com",
        }
    )
    fake = FakeLLMClient([batch()] * 3)
    app = create_app(settings, llm_client=fake, catalog=CAT, clock=lambda: THURSDAY)
    with TestClient(app, base_url="http://localhost", headers=OWNER) as client:
        conn = db(tmp_path)
        try:
            save_profile(conn, 1, DEFAULT_PROFILE, now=THURSDAY)
        finally:
            conn.close()
        body = client.post("/plan/generate", data={"lunch_count": "8", "dinner_count": "8"}).text
    assert "error-summary" in body
    assert primaries(body) == ["Find meals"]


# Three button variants (AC-36)

TEMPLATES = ROOT / "src" / "mealplanner" / "web" / "templates"
VARIANTS = {"primary", "tonal", "text"}


def variant_problems(classes: set[str]) -> list[str]:
    problems = []
    if "secondary" in classes:
        problems.append("secondary")
    if "button" in classes and len(classes & VARIANTS) != 1:
        problems.append(f"needs exactly one of {sorted(VARIANTS)}: {sorted(classes)}")
    return problems


def test_only_three_button_variants(site: dict[str, str]) -> None:
    for label, body in site.items():
        for node in tree(body).walk():
            assert variant_problems(node.classes) == [], (label, node.tag)


def test_only_three_button_variants_in_every_template() -> None:
    """Covers page states the ``site`` fixture does not render (no profile, open week, ...)."""
    seen = 0
    for path in TEMPLATES.glob("*.html"):
        for classes in re.findall(r'class="([^"]*)"', path.read_text()):
            found = set(classes.split())
            assert variant_problems(found) == [], (path.name, classes)
            seen += "button" in found
    assert seen > 15


@pytest.mark.parametrize(
    ("classes", "fails"),
    [
        ("button primary", False),
        ("button tonal pick", False),
        ("button text", False),
        ("button", True),
        ("button primary tonal", True),
        ("button secondary", True),
        ("button tonal secondary", True),
        ("card", False),
    ],
)
def test_variant_checker(classes: str, fails: bool) -> None:
    assert bool(variant_problems(set(classes.split()))) is fails


def test_switch_is_text_links(site: dict[str, str]) -> None:
    (nav,) = [
        n
        for n in find(tree(site["/plan (open)"]), "nav")
        if n.attrs.get("aria-label") == "Meal type"
    ]
    assert [c.tag for c in nav.children] == ["a", "a"]
    assert [c.attrs["href"] for c in nav.children] == ["#lunches", "#dinners"]
    assert [c.text for c in nav.children] == ["Lunches, 0 of 5", "Dinners, 0 of 5"]
    assert all({"button", "text"} <= c.classes for c in nav.children)
    assert find(nav, "button") == []


# --- the icon set (#270, ADR 0035 Decision 16) --------------------------------------------

ICONS = ["home_plate", "basket", "pot", "sprout", "tick", "add", "chevron", "like", "dislike"]
TAB_ICONS = ["home_plate", "basket", "pot", "sprout"]
TEMPLATES = ROOT / "src" / "mealplanner" / "web" / "templates"


def test_icon_set_is_the_nine() -> None:
    from jinja2 import Environment, FileSystemLoader

    source = (TEMPLATES / "_icons.html").read_text(encoding="utf-8")
    assert re.findall(r"{%\s*macro\s+(\w+)\(", source) == ICONS
    template = Environment(loader=FileSystemLoader(TEMPLATES)).get_template("_icons.html")
    for name in ICONS:
        svg = str(getattr(template.module, name)())
        assert svg.count("<svg") == 1, name
        assert re.match(
            rf'<svg class="icon" data-icon="{name}" viewBox="0 0 24 24" '
            r'aria-hidden="true" focusable="false">',
            svg,
        ), name
        assert "stroke" not in svg, name
        assert "<path" in svg or "<circle" in svg, name


def test_every_svg_is_from_the_set(site: dict[str, str]) -> None:
    for label, body in site.items():
        for tag in re.findall(r"<svg\b[^>]*>", body):
            if 'class="plate"' in tag:
                continue
            assert 'class="icon"' in tag, (label, tag)
            assert 'aria-hidden="true"' in tag, (label, tag)
            found = re.search(r'data-icon="(\w+)"', tag)
            assert found, (label, tag)
            assert found[1] in ICONS, (label, tag)


def test_tab_icons_are_the_set(site: dict[str, str]) -> None:
    for label, body in site.items():
        nav = re.search(r'<nav class="tabbar".*?</nav>', body, re.S)
        assert nav, label
        links = re.findall(r"<a\b.*?</a>", nav[0], re.S)
        assert [re.findall(r'data-icon="(\w+)"', link) for link in links] == [
            [n] for n in TAB_ICONS
        ], label


def test_pick_and_check_icons(site: dict[str, str]) -> None:
    pick = re.findall(
        r'<button[^>]*class="button tonal pick"[^>]*>(.*?)</button>', site["/plan (open)"], re.S
    )
    assert pick
    assert all('data-icon="add"' in b for b in pick)
    picked = re.findall(
        r'<button[^>]*class="button tonal unpick"[^>]*>(.*?)</button>', site["/plan (picked)"], re.S
    )
    assert picked
    assert all('data-icon="tick"' in b for b in picked)
    checks = re.findall(r'<button[^>]*class="check"[^>]*>(.*?)</button>', site["/grocery"], re.S)
    assert checks
    assert all('data-icon="tick"' in b for b in checks)


def test_no_icon_is_an_arrow_in_a_button(site: dict[str, str]) -> None:
    for label, body in site.items():
        for button in re.findall(r"<button\b.*?</button>", body, re.S):
            assert 'data-icon="chevron"' not in button, label


# --- columns, not separators (#266, ADR 0035 Decision 7, AC-29) ----------------------------

KEPT_ATTRS = re.compile(r'\b(?:aria-label|alt|title|placeholder)="([^"]*)"')
SEPARATOR = re.compile(r"[·•|]| / |[A-Za-z]/[A-Za-z]")
COMMA_CONTAINERS = {"meta", "strip", "totals", "pickbar", "amount"}
# The model's own words are prose, not a list of values, so they are not scanned.
PROSE = {"description", "steps"}


def template_text(source: str) -> str:
    """A template's own words: no Jinja, no comments, and a tag keeps only what a user sees."""
    text = re.sub(r"\{#.*?#\}", " ", source, flags=re.S)
    text = re.sub(r"\{\{.*?\}\}", " ", text, flags=re.S)
    text = re.sub(r"\{%.*?%\}", " ", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    return re.sub(
        r"</?[a-zA-Z][^>]*>", lambda m: " " + " ".join(KEPT_ATTRS.findall(m[0])) + " ", text
    )


def separator_problems(text: str) -> list[str]:
    return [m[0] for m in SEPARATOR.finditer(text)]


def prose(node: Node) -> bool:
    cur: Node | None = node
    while cur is not None:
        if cur.classes & PROSE:
            return True
        cur = cur.parent
    return False


def text_nodes(root: Node) -> list[str]:
    return [
        d
        for n in [root, *root.walk()]
        if not prose(n) and n.tag not in ("script", "style")
        for d in n.data
        if d.strip()
    ]


def comma_problems(source: str) -> list[str]:
    return [
        f"{n.tag}.{'.'.join(sorted(n.classes))}: {n.text}"
        for n in tree(source).walk()
        if n.classes & COMMA_CONTAINERS and ", " in n.text and not prose(n)
    ]


def page_separator_problems(label: str, body: str) -> list[str]:
    problems = [f"{label}: {p!r}" for t in text_nodes(tree(body)) for p in separator_problems(t)]
    problems += [f"{label}: {p}" for p in comma_problems(body)]
    return problems


def test_no_separator_characters_in_templates() -> None:
    seen = 0
    for path in sorted(TEMPLATES.glob("*.html")):
        seen += 1
        assert separator_problems(template_text(path.read_text())) == [], path.name
    assert seen >= 15


def test_no_separator_characters(site: dict[str, str]) -> None:
    for label, body in site.items():
        assert page_separator_problems(label, body) == [], label


@pytest.mark.parametrize("bad", ["30 min · quick", "quick | vegan", "lunch/dinner", "a • b"])
def test_separator_checker_refuses(bad: str) -> None:
    assert separator_problems(bad)
    assert separator_problems(template_text(f"<p>{bad}</p>"))


@pytest.mark.parametrize("good", ["1/2 cup", "1/2", "30 min", "Lunches, 1 of 5"])
def test_separator_checker_allows(good: str) -> None:
    assert separator_problems(good) == []


def test_separator_checker_strips_what_it_should() -> None:
    # An href and a class are not words; an aria-label is; Jinja and comments are not text.
    assert separator_problems(template_text('<a href="/plan/limits" class="a/b">Go</a>')) == []
    assert separator_problems(template_text('<a aria-label="lunch/dinner">Go</a>'))
    stripped = template_text("{# a/b #}{{ x/y }}{% if a/b %}<p>ok</p>{% endif %}")
    assert separator_problems(stripped) == []
    assert separator_problems(template_text("<!-- a | b --><p>ok</p>")) == []


def test_comma_checker_refuses_a_value_list() -> None:
    assert comma_problems('<dl class="strip"><div><dd>412 kcal, 31 g</dd></div></dl>')
    assert comma_problems('<p class="meta">30 min, quick</p>')
    assert comma_problems('<div class="pickbar"><p>1 meal, picked</p></div>')
    assert comma_problems('<li class="item"><div class="amount">1 lb, 2 oz</div></li>')


def test_comma_checker_allows_prose() -> None:
    assert comma_problems('<p class="description">Rice, chicken and peas</p>') == []
    assert comma_problems("<p>Lunches, 1 of 5</p>") == []
    assert comma_problems('<ol class="steps"><li>Chop, then fry</li></ol>') == []
    description = tree('<p class="description">a | b</p>')
    assert text_nodes(description) == []


# --- view state lives in the URL (#266, ADR 0035 Decision 11, AC-33) ----------------------
# The Lunches/Dinners switch is a jump to a fragment, not a view (ADR 0035's reading of AC-33):
# both sections are always on the page. A real view or filter must use the query.


def in_summary(node: Node) -> bool:
    cur: Node | None = node
    while cur is not None:
        if cur.tag == "summary":
            return True
        cur = cur.parent
    return False


def node_view_problems(n: Node) -> list[str]:
    problems = []
    if n.attrs.get("role") == "tab":
        problems.append("role=tab")
    if "aria-expanded" in n.attrs and not in_summary(n):
        problems.append(f"aria-expanded on {n.tag}")
    if n.tag == "section" and "hidden" in n.attrs:
        problems.append("hidden section")
    href = n.attrs.get("href") or ""
    carries_view = re.search(r"(?:^|[?&#])(?:meal|view)=", href)
    if n.tag == "a" and carries_view and "?" not in href.split("#")[0]:
        problems.append(f"view only in the fragment: {href}")
    return problems


def view_state_problems(source: str) -> list[str]:
    root = tree(source)
    problems = [p for n in root.walk() for p in node_view_problems(n)]
    for nav in (n for n in root.walk() if n.attrs.get("aria-label") == "Meal type"):
        problems.extend(
            f"switch link {a.attrs.get('href')}"
            for a in find(nav, "a")
            if not (a.attrs.get("href") or "").startswith(("#", "?"))
        )
    return problems


def test_view_state_lives_in_the_url(site: dict[str, str]) -> None:
    for label, body in site.items():
        assert view_state_problems(body) == [], label
    navs = list(find(tree(site["/plan (open)"]), "nav"))
    assert "Meal type" in [n.attrs.get("aria-label") for n in navs]


@pytest.mark.parametrize(
    "bad",
    [
        '<button aria-expanded="false">Dinners</button>',
        '<div role="tab">Dinners</div>',
        '<section id="dinners" hidden>x</section>',
        '<nav aria-label="Meal type"><a href="/plan/dinners">Dinners</a></nav>',
        '<a href="/plan#meal=dinner">Dinners</a>',
    ],
)
def test_view_state_checker_refuses(bad: str) -> None:
    assert view_state_problems(bad)


@pytest.mark.parametrize(
    "good",
    [
        '<details><summary aria-expanded="false">Ingredients</summary></details>',
        '<nav aria-label="Meal type"><a href="#d">D</a><a href="?meal=lunch">L</a></nav>',
        '<a href="/plan?meal=dinner#dinners">Dinners</a>',
        '<section id="dinners">x</section>',
    ],
)
def test_view_state_checker_allows(good: str) -> None:
    assert view_state_problems(good) == []


# --- the one change-limit control per section (#266, ADR 0035 Decision 11, AC-31) ----------


def section_header(section: Node) -> Node:
    (h2,) = find(section, "h2")
    header = h2.parent
    assert header is not None
    assert header is not section, "the h2 sits in a header element"
    return header


LIMIT_STATES = (
    "/plan (open)",
    "/plan (picked)",
    "/plan (unavailable cards)",
    "/plan (reroll failed)",
    "/plan (limit below picks)",
)


def test_change_limit_in_each_section_header(site: dict[str, str]) -> None:
    states = 0
    for label, body in site.items():
        root = tree(body)
        forms = [f for f in find(root, "form") if f.attrs.get("action") == "/plan/limits"]
        if label not in LIMIT_STATES:
            assert forms == [], label  # no slate, or the confirmed page: no limit control
            continue
        states += 1
        assert len(forms) == 2, label
        inside_headers: list[Node] = []
        for noun, mine, theirs in (
            ("lunches", "lunch_limit", "dinner_limit"),
            ("dinners", "dinner_limit", "lunch_limit"),
        ):
            (section,) = [s for s in find(root, "section") if s.attrs.get("id") == noun]
            header = section_header(section)
            (form,) = [f for f in find(header, "form") if f.attrs.get("action") == "/plan/limits"]
            inside_headers.append(form)
            assert form.attrs.get("method") == "post"
            numbers = [i for i in find(form, "input") if i.attrs.get("type") == "number"]
            hidden = [i for i in find(form, "input") if i.attrs.get("type") == "hidden"]
            assert [i.attrs["name"] for i in numbers] == [mine], label
            assert [i.attrs["name"] for i in hidden] == [theirs], label
            (field,) = find(form, "label")
            assert field.text == f"{noun.capitalize()} limit"
            assert field.attrs["for"] == numbers[0].attrs["id"]
            (button,) = find(form, "button")
            assert {"button", "tonal", "set-limits"} <= button.classes
        names = [c.name for c in Page(body).controls if "set-limits" in c.classes]
        assert names == ["Change limit for lunches", "Change limit for dinners"], label
        assert all(any(f is g for g in inside_headers) for f in forms), label
    assert states == len(LIMIT_STATES)


# --- numbers and dates through one formatter (#267, ADR 0035 Decision 8, AC-40) -------------

JINJA_TAG = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.S)
JINJA_OUTPUT = re.compile(r"\{\{(.*?)\}\}", re.S)
INLINE_FORMATTING = re.compile(r"\bround\b|format\(|strftime|\|\s*int\b|\|\s*float\b|\"%|'%")
FILTER_NAMES = set(fmt.FILTERS)
# Names that hold a shown number, date or amount: printed only through one of the filters.
SHOWN_VALUES = re.compile(
    r"\b(?:week_start|week_label|created_at|saved|cook_minutes|prep_minutes|total_minutes"
    r"|max_cook_minutes|quantity|need|amount|kcal|protein|carbs|fat)\b"
)
NUTRIENT_ELEMENT = re.compile(r"<[a-z]+\b[^>]*\bdata-nutrient=[^>]*>(.*?)</", re.S)


def formatting_problems(source: str) -> list[str]:
    """What breaks AC-40 in one template: inline formatting, or a shown value without a filter."""
    problems = [
        f"inline formatting: {tag}"
        for tag in JINJA_TAG.findall(source)
        if INLINE_FORMATTING.search(tag)
    ]
    for inner in NUTRIENT_ELEMENT.findall(source):
        shown = JINJA_OUTPUT.findall(inner)
        if not shown or not all(
            any(re.search(rf"\|\s*{name}\b", s) for name in ("calories", "grams")) for s in shown
        ):
            problems.append(f"data-nutrient without calories or grams: {inner.strip()}")
    # Only text position counts: a form field's own value (an attribute) is not shown text.
    text_only = re.sub(r"<[a-zA-Z/][^>]*>", " ", source)
    for expr in JINJA_OUTPUT.findall(text_only):
        words = re.sub(r"\"[^\"]*\"|'[^']*'", "", expr)  # a quoted name is not a value
        if SHOWN_VALUES.search(words) and not any(
            re.search(rf"\|\s*{name}\b", expr) for name in FILTER_NAMES
        ):
            problems.append(f"shown value without a filter: {expr.strip()}")
    return problems


def test_templates_format_only_through_filters() -> None:
    seen = 0
    for path in sorted(TEMPLATES.glob("*.html")):
        seen += 1
        assert formatting_problems(path.read_text()) == [], path.name
    assert seen >= 15


@pytest.mark.parametrize(
    "bad",
    [
        '{{ "%.1f"|format(x) }}',
        "{{ x|round }}",
        "{{ x|round(1) }}",
        '{{ d.strftime("%a") }}',
        "{{ x|int }}",
        "{{ x | float }}",
        "{% set s = '%d' %}",
        '<span data-nutrient="kcal">{{ n.kcal }}</span>',
        '<span data-nutrient="fat">{{ n.fat|grams }} {{ n.fat }}</span>',
        '<span data-nutrient="fat">12.3</span>',
        "<p>{{ week_start }}</p>",
        "<p>{{ card.cook_minutes }} min</p>",
        "<p>Saved {{ current.created_at }}</p>",
        "<li>{{ need }}</li>",
    ],
)
def test_formatting_checker_refuses(bad: str) -> None:
    assert formatting_problems(bad)


@pytest.mark.parametrize(
    "good",
    [
        '<span data-nutrient="kcal">{{ n.kcal|calories }}</span>',
        '<span data-nutrient="fat">{{ n.fat|grams }}</span>',
        "<p>{{ week_start|week }}</p>",
        "<p>{{ card.cook_minutes|minutes }}</p>",
        "<p>Saved {{ current.created_at|day }}</p>",
        "<li>{{ quantity|amount(unit) }}</li>",
        "<p>Serves {{ recipe.servings }}</p>",  # a plain count is not formatted
        "{# round and strftime in a comment #}<p>x</p>",
    ],
)
def test_formatting_checker_allows(good: str) -> None:
    assert formatting_problems(good) == []


NUMBER = re.compile(r"-?\d+(?:\.\d)?")


def test_rendered_numbers_and_dates_have_one_format(site: dict[str, str]) -> None:
    seen = 0
    for label, body in site.items():
        root = tree(body)
        for node in find(root, "span"):
            kind = node.attrs.get("data-nutrient")
            if kind is None:
                continue
            seen += 1
            pattern = r"\d+" if kind == "kcal" else r"\d+\.\d"
            assert re.fullmatch(pattern, node.text), (label, kind, node.text)
        words = " ".join(text_nodes(root))
        assert not re.search(r"\d{4}-\d{2}-\d{2}", words), label  # no ISO date or stamp
        assert not re.search(r"\bUTC\b", words), label
        for found in re.findall(r"Week of (\S+ \S+ \S+)", words):
            assert re.fullmatch(r"[A-Z][a-z]{2} \d{1,2} [A-Z][a-z]{2}", found), (label, found)
    assert seen > 100


def test_week_label_reads_mon_2_nov(site: dict[str, str]) -> None:
    # THURSDAY is 2026-10-29; the week starts on Monday 2 Nov.
    for label in ("/plan (open)", "/grocery", "/recipes"):
        assert "Week of Mon 2 Nov" in " ".join(text_nodes(tree(site[label]))), label


def test_number_cells_are_tabular_and_aligned() -> None:
    css = read_css()
    covered: set[str] = set()
    for sels, decls in rules(css):
        if decls.get("font-variant-numeric") == "tabular-nums":
            covered.update(sels)
    for selector in ("[data-nutrient]", ".strip dd", ".pickbar-count", ".amount", ".need"):
        assert selector in covered, selector
    strip = next(d for sels, d in rules(css) if ".strip div" in sels)
    # Issue #315: the four-column strips are the owner's exception, centred in their columns.
    assert strip["text-align"] == "center"
    facts = next(d for sels, d in rules(css) if ".facts div" in sels)
    assert facts["text-align"] == "center"
    amount = next(d for sels, d in rules(css) if ".amount" in sels and "text-align" in d)
    assert amount["text-align"] == "right"


# --- plain words (#267, ADR 0035 Decision 9, AC-41) -----------------------------------------

# Whole words, case-insensitive, with the stem rule: "Generating" and "regenerated" are
# caught, "general" is not (a stem ends where the word's own letters stop matching).
BANNED = [
    r"kcal",
    r"generat\w*",
    r"regenerat\w*",
    r"unpick\w*",
    r"set limits",
    r"seamless\w*",
    r"effortless\w*",
    r"unlock\w*",
    r"supercharge\w*",
    r"elevat\w*",
    r"cutting-edge",
    r"game-changing",
    r"welcome\w*",
    r"hello",
    r"good morning",
    r"something went wrong",
    r"error\w*",
    r"invalid\w*",
]
BANNED_WORDS = re.compile(r"(?<![\w-])(?:" + "|".join(BANNED) + r")(?![\w-])", re.I)


def banned_in(text: str) -> list[str]:
    return [m[0] for m in BANNED_WORDS.finditer(text)]


def words_of_page(body: str) -> str:
    """What a visitor sees or hears on a rendered page: text nodes and the kept attributes."""
    root = tree(body)
    parts = [d for n in [root, *root.walk()] if n.tag not in ("script", "style") for d in n.data]
    for n in root.walk():
        parts.extend(
            str(n.attrs[name])
            for name in ("aria-label", "alt", "title", "placeholder")
            if n.attrs.get(name)
        )
    return " ".join(p for p in parts if p and p.strip())


def messages_strings() -> list[str]:
    """Every string literal in messages.py, apart from docstrings."""
    import ast

    module = ast.parse((ROOT / "src" / "mealplanner" / "web" / "messages.py").read_text())
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(module)
        if isinstance(node, ast.Module | ast.FunctionDef | ast.ClassDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    return [
        n.value
        for n in ast.walk(module)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings
    ]


def test_no_banned_words_in_templates() -> None:
    seen = 0
    for path in sorted(TEMPLATES.glob("*.html")):
        seen += 1
        assert banned_in(template_text(path.read_text())) == [], path.name
    assert seen >= 15


def test_no_banned_words_in_messages() -> None:
    strings = messages_strings()
    assert len(strings) > 30
    for s in strings:
        assert banned_in(s) == [], s
    for p in messages.all_problems():
        assert banned_in(str(p)) == [], p


def test_no_banned_words(site: dict[str, str]) -> None:
    """AC-41: the templates' own text, the error strings and every rendered page."""
    for label, body in site.items():
        assert banned_in(words_of_page(body)) == [], label


@pytest.mark.parametrize(
    "bad",
    [
        "<span>412 kcal</span>",
        "<p>Welcome back</p>",
        "<p>Hello there</p>",
        "<h1>Good morning</h1>",
        "<h2>Error</h2>",
        "<p>Invalid input</p>",
        "<p>Something went wrong</p>",
        "<button>Generate options</button>",
        "<p>Generating can take a minute</p>",
        "<button>Regenerate</button>",
        '<button aria-label="Unpick {{ name }}">Remove pick</button>',
        "<button>Set limits</button>",
        "<p>Unlock your week, seamlessly</p>",
        "<li>Stir well; the sauce is regenerated as it cooks.</li>",  # a model-written step
        "<p>3 errors</p>",
    ],
)
def test_banned_words_checker_refuses(bad: str) -> None:
    assert banned_in(template_text(bad)) or banned_in(words_of_page(bad))


@pytest.mark.parametrize(
    "good",
    [
        '<button class="unpick">Remove pick</button>',
        '<div class="error-summary" id="error-1">Nothing was saved.</div>',
        "{# Generate the cards #}<p>ok</p>",
        "<p>{{ kcal }} {% if generate %}x{% endif %}</p>",
        "<p>A general plan</p>",
        "<p>Calories</p>",
        '<a href="/plan/generate" class="generate">Find meals</a>',
    ],
)
def test_banned_words_checker_allows(good: str) -> None:
    assert banned_in(template_text(good)) == []
    if "{#" not in good and "{{" not in good:
        assert banned_in(words_of_page(good)) == []


def test_banned_words_checker_reads_what_a_user_sees() -> None:
    # A class and an href are never read; an aria-label is.
    assert banned_in(template_text('<button class="regenerate" data-x="kcal">Make</button>')) == []
    assert banned_in(words_of_page('<button class="unpick">Remove pick</button>')) == []
    assert banned_in(words_of_page('<img alt="kcal chart" src="/x.png">')) == ["kcal"]
    assert (
        banned_in(words_of_page("<p>one</p><script>generate()</script>")) == []
    )  # code, not words


COPY = {
    "/plan (generate failed)": [
        "Find meals",
        "Finding meals can take a minute. Stay on this page.",
        "Why some meals were left out",
    ],
    "/plan (open)": ["Calories", "Protein", "Carbs", "Fat", "Change limit"],
    "/plan (unavailable cards)": ["Remove pick", "Remove it to confirm."],
    "/recipes": ["Make a new recipe", "Calories"],
    "/recipes/{id}": ["Make a new recipe", "Calories"],
    "/profile": ["Don't repeat for (weeks)"],
    "/profile/edit": ["Don't repeat for (weeks)"],
}


def test_copy_list_applied(site: dict[str, str]) -> None:
    """Each "Becomes" string of ADR 0035 Decision 9 is on its page, in the right state."""
    for label, wanted in COPY.items():
        words = re.sub(r"\s+", " ", words_of_page(site[label]))
        for phrase in wanted:
            assert phrase in words, (label, phrase)


# --- errors say what failed and what to do, beside the source (#267, AC-42) -----------------

FIX_VERBS = "Check|Tap|Reload|Lower|Raise|Choose|Go|Try|Set|Remove|Confirm|Reopen|Type|Pick"


def test_every_problem_has_a_fix() -> None:
    found = messages.all_problems()
    assert len(found) >= 25
    for p in found:
        assert p.text.strip(), p
        assert p.fix.strip(), p
        assert p.text.endswith("."), p
        assert p.fix.endswith("."), p
        assert re.match(rf"(?:{FIX_VERBS})\b", p.fix), p


def test_all_problems_lists_every_problem_constant() -> None:
    listed = {id(p) for p in messages.all_problems()}
    for name, value in vars(messages).items():
        if isinstance(value, messages.Problem):
            assert id(value) in listed, name
        if (
            isinstance(value, dict)
            and value
            and all(isinstance(v, messages.Problem) for v in value.values())
        ):
            assert all(id(v) in listed for v in value.values()), name


def test_grocery_save_messages_are_exact() -> None:
    """The two messages #249 renders (ADR 0035 Decision 10)."""
    assert str(messages.GROCERY_NOT_SAVED_OFFLINE) == (
        "Not saved. Check your connection, then tap to try again."
    )
    assert (
        messages.Problem("Not saved. This week's list changed.", "Reload the page.")
        == messages.GROCERY_NOT_SAVED_CHANGED
    )


def test_model_messages_are_exact() -> None:
    """The two model-unreachable messages use plain words (#304, UI rule 4.6)."""
    unreachable = messages.model_unreachable("find meals", "Find meals")
    assert unreachable.text == "Couldn't find meals."
    assert unreachable.fix == (
        "Check that Claude is reachable and signed in, then tap Find meals again."
    )
    unavailable = messages.model_unavailable("write a recipe", "Get recipes")
    assert unavailable.text == "Couldn't write a recipe."
    assert unavailable.fix == "Check that Claude is reachable, then tap Get recipes again."


def test_no_message_says_bridge() -> None:
    for problem in messages.all_problems():
        assert "bridge" not in str(problem).lower()
    assert "bridge" not in (messages.__doc__ or "").lower()
    for text in messages_strings():
        assert "bridge" not in text.lower()


def test_macro_draws_text_in_bold_then_the_fix() -> None:
    from mealplanner.web.routes import templates

    macro = vars(templates.env.get_template("_problem.html").module)["problem"]
    out = str(macro(messages.Problem("Couldn't do it.", "Tap again."), "x-problem"))
    assert (
        out
        == '<p class="problem" id="x-problem"><strong>Couldn&#39;t do it.</strong> Tap again.</p>'
    )
    assert "svg" not in out  # no icon: ADR 0035 Decision 16 has no warning sign


ALLOWED_IN_ALERT = ("Set up your profile", "Why some meals were left out")
ERROR_BLOCK = re.compile(r'<div class="[^"]*\berror-summary\b[^"]*"[^>]*>(.*?)</div>', re.S)


def test_no_template_writes_error_text() -> None:
    """The words of an error live in messages.py; a template only places the macro."""
    seen = 0
    for path in sorted(TEMPLATES.glob("*.html")):
        source = path.read_text()
        for block in ERROR_BLOCK.findall(source):
            seen += 1
            assert "problem(" in block, (path.name, block)
            left = re.sub(r"\s+", " ", template_text(block)).strip()
            for allowed in ALLOWED_IN_ALERT:
                left = left.replace(allowed, "")
            assert left.strip() == "", (path.name, left)
        assert "field-error" not in source, path.name  # the old per-field wording is gone
    assert seen >= 8


def test_errors_render_through_the_macro(site: dict[str, str]) -> None:
    for label, body in site.items():
        root = tree(body)
        alerts = [n for n in root.walk() if n.attrs.get("role") == "alert"]
        for alert in alerts:
            assert find_problems(alert), (label, alert.text)
        for problem in all_problem_nodes(root):
            kids = [c for c in problem.children if c.tag != "#text"]
            assert problem.tag == "p", label
            assert [k.tag for k in kids] == ["strong"], (label, problem.text)
            assert kids[0].text.endswith("."), (label, problem.text)
            assert problem.text.endswith("."), (label, problem.text)
        if label in ERROR_STATES:
            assert all_problem_nodes(root), label
        else:
            # A state with no failure draws no problem, except the "no longer fits" states.
            for problem in all_problem_nodes(root):
                assert "no longer fits your profile" in problem.text, (label, problem.text)


def all_problem_nodes(root: Node) -> list[Node]:
    return [n for n in root.walk() if "problem" in n.classes]


def find_problems(node: Node) -> list[Node]:
    return [n for n in node.walk() if "problem" in n.classes]


def problems_in(root: Node, ancestor_tag: str, **attrs: str) -> list[Node]:
    return [
        p
        for a in root.walk()
        if a.tag == ancestor_tag and all(a.attrs.get(k) == v for k, v in attrs.items())
        for p in find_problems(a)
    ]


def test_error_beside_its_source(site: dict[str, str]) -> None:
    # A failed Replace: the problem is inside that card, and no other card shows one.
    root = tree(site["/plan (reroll failed)"])
    articles = [a for a in find(root, "article") if "option" in a.classes]
    with_problem = [a for a in articles if find_problems(a)]
    assert len(with_problem) == 1
    assert len(all_problem_nodes(root)) == 1
    (failed,) = with_problem
    assert "Replace" in " ".join(b.text for b in find(failed, "button"))
    assert "this meal" in find_problems(failed)[0].text

    # A failed limit: inside that section's header, none in the other.
    root = tree(site["/plan (limit below picks)"])
    (lunches,) = [s for s in find(root, "section") if s.attrs.get("id") == "lunches"]
    (dinners,) = [s for s in find(root, "section") if s.attrs.get("id") == "dinners"]
    assert len(find_problems(section_header(lunches))) == 1
    assert find_problems(section_header(dinners)) == []
    assert len(all_problem_nodes(root)) == 1
    assert "lunches" in find_problems(lunches)[0].text

    # A profile field error: right after its field.
    root = tree(site["/profile/edit (field error)"])
    (field_error,) = [n for n in root.walk() if n.attrs.get("id") == "servings-error"]
    before = field_error.previous
    assert before is not None
    assert before.tag == "input"
    assert before.attrs.get("id") == "servings"
    summary = [n for n in root.walk() if "error-summary" in n.classes]
    assert len(summary) == 1
    assert [a.attrs["href"] for a in find(summary[0], "a")] == ["#servings"]

    # A failed Find meals: inside the generate form, above its button.
    root = tree(site["/plan (generate failed)"])
    (form,) = [f for f in find(root, "form") if f.attrs.get("action") == "/plan/generate"]
    assert len(find_problems(form)) == 1
    button = find(form, "button")[-1]
    order = list(form.walk())
    assert order.index(find_problems(form)[0]) < order.index(button)

    # A failed Make a new recipe: inside that recipe's section.
    root = tree(site["/recipes/{id} (make failed)"])
    (recipe,) = [s for s in find(root, "section") if "recipe-item" in s.classes]
    assert len(find_problems(recipe)) == 1
    assert "Make a new recipe" in find_problems(recipe)[0].text
    assert len(all_problem_nodes(root)) == 1


def test_error_states_keep_the_old_recipe_and_options(site: dict[str, str]) -> None:
    """A failure never wipes what was there: the cards and the old recipe are still shown."""
    assert find(tree(site["/plan (reroll failed)"]), "article")
    assert 'class="recipe"' in site["/recipes/{id} (make failed)"]
    assert 'class="option' not in site["/plan (generate failed)"]


def test_limit_below_picks_uses_the_singular_for_one_pick() -> None:
    assert "picked 1 lunch," in messages.limit_below_picks("lunches", 1).text
    assert "picked 1 dinner," in messages.limit_below_picks("dinners", 1).text
    assert "picked 3 lunches," in messages.limit_below_picks("lunches", 3).text


# --- guards for rules the app already keeps (#271, ADR 0035 Decision 15) -------------------

TOAST_WORDS = ("toast", "snackbar", "flash", "popup", "saved")
ALERT_CLASSES = {"error-summary", "problem"}


def toast_problems(body: str) -> list[str]:
    problems = []
    for n in tree(body).walk():
        names = [*n.classes, n.attrs.get("id") or ""]
        problems += [
            f"{n.tag} {name}" for name in names if any(w in name.lower() for w in TOAST_WORDS)
        ]
        role = (n.attrs.get("role") or "").lower()
        if role == "alert" and not n.classes & ALERT_CLASSES:
            problems.append(f"{n.tag} role=alert outside an error")
        if role == "dialog" or n.tag == "dialog":
            problems.append(f"{n.tag} dialog")
    return problems


def test_no_toast_or_popup(site: dict[str, str]) -> None:
    for label, body in site.items():
        assert toast_problems(body) == [], label


@pytest.mark.parametrize(
    "bad",
    [
        '<div class="toast">Saved</div>',
        '<div class="card snackbar">x</div>',
        '<p id="flash-message">x</p>',
        '<div class="popup">x</div>',
        '<span class="saved">Saved</span>',
        '<div role="alert">Saved</div>',
        "<dialog open>x</dialog>",
        '<div role="dialog">x</div>',
    ],
)
def test_toast_checker_refuses(bad: str) -> None:
    assert toast_problems(bad)


@pytest.mark.parametrize(
    "good",
    [
        '<div class="card error-summary" role="alert"><p class="problem">x</p></div>',
        '<p class="problem" role="alert">x</p>',
        '<div class="save-failed"><span class="save-text">x</span></div>',
    ],
)
def test_toast_checker_allows(good: str) -> None:
    assert toast_problems(good) == []


ARROWS = "←→↑↓⟶»›"


def is_button(n: Node) -> bool:
    return (
        n.tag == "button"
        or (n.tag == "a" and "button" in n.classes)
        or (n.attrs.get("role") or "").lower() == "button"
    )


def arrow_problems(body: str) -> list[str]:
    problems = []
    for n in tree(body).walk():
        if not is_button(n):
            continue
        # The parser turns &rarr;, &raquo; and &rsaquo; into the glyphs before we look.
        problems += [f"glyph {c}" for c in ARROWS if c in n.text]
        problems += ["chevron icon" for d in n.walk() if d.attrs.get("data-icon") == "chevron"]
    return problems


def test_no_arrow_in_buttons(site: dict[str, str]) -> None:
    for label, body in site.items():
        assert arrow_problems(body) == [], label


def test_no_arrow_in_button_templates() -> None:
    button = re.compile(r"<button\b.*?</button>|<a\b[^>]*\bbutton\b[^>]*>.*?</a>", re.S)
    for path in sorted(TEMPLATES.glob("*.html")):
        for m in button.finditer(path.read_text(encoding="utf-8")):
            text = html.unescape(m[0])
            assert not any(c in text for c in ARROWS), path.name
            assert "chevron" not in text, path.name


@pytest.mark.parametrize(
    "bad",
    [
        "<button>Next →</button>",
        "<button>Next &rarr;</button>",
        "<button>More &raquo;</button>",
        "<button>More &rsaquo;</button>",
        "<button>Up ↑</button>",
        '<a class="button primary" href="/">Go ⟶</a>',
        '<div role="button">Back ←</div>',
        '<button>Open <svg class="icon" data-icon="chevron"></svg></button>',
    ],
)
def test_arrow_checker_refuses(bad: str) -> None:
    assert arrow_problems(bad)


@pytest.mark.parametrize(
    "good",
    [
        "<button>Pick</button>",
        '<a class="button text" href="/">Back to the week</a>',
        '<details><summary>More <svg class="icon" data-icon="chevron"></svg></summary></details>',
        "<p>Next &rarr;</p>",
    ],
)
def test_arrow_checker_allows(good: str) -> None:
    assert arrow_problems(good) == []


def ol_problems(body: str) -> list[str]:
    problems = []
    for ol in find(tree(body), "ol"):
        if "steps" not in ol.classes:
            problems.append("ol that is not a steps list")
            continue
        parent, inside = ol.parent, False
        while parent is not None:
            inside = inside or "recipe" in parent.classes
            parent = parent.parent
        if not inside:
            problems.append("steps list outside a recipe")
    return problems


def test_ol_only_for_recipe_steps(site: dict[str, str]) -> None:
    seen = 0
    for label, body in site.items():
        assert ol_problems(body) == [], label
        seen += len(find(tree(body), "ol"))
    assert seen  # the recipe pages do hold steps
    for path in sorted(TEMPLATES.glob("*.html")):
        if path.name != "_recipe.html":
            assert "<ol" not in path.read_text(encoding="utf-8"), path.name


@pytest.mark.parametrize(
    "bad",
    [
        "<ol><li>One</li></ol>",
        '<ol class="numbered"><li>One</li></ol>',
        '<section class="card"><ol class="steps"><li>One</li></ol></section>',
    ],
)
def test_ol_checker_refuses(bad: str) -> None:
    assert ol_problems(bad)


@pytest.mark.parametrize(
    "good",
    [
        "<ul><li>One</li></ul>",
        '<article class="recipe"><ol class="steps"><li>One</li></ol></article>',
    ],
)
def test_ol_checker_allows(good: str) -> None:
    assert ol_problems(good) == []


SPARKLE = ("sparkle", "magic", "star")


def sparkle_problems(body: str) -> list[str]:
    problems: list[str] = []
    for tag in re.findall(r"<(?:svg|path|use|symbol|g)\b[^>]*>", body, re.I):
        attrs = re.findall(r'\b(?:data-icon|id|class)="([^"]*)"', tag)
        problems.extend(a for a in attrs if any(w in a.lower() for w in SPARKLE))
    return problems


def test_no_sparkle_icon(site: dict[str, str]) -> None:
    source = (TEMPLATES / "_icons.html").read_text(encoding="utf-8")
    macros = re.findall(r"{%\s*macro\s+(\w+)\(", source)
    assert macros
    assert [m for m in macros if any(w in m.lower() for w in SPARKLE)] == []
    for label, body in site.items():
        assert sparkle_problems(body) == [], label


@pytest.mark.parametrize(
    "bad",
    [
        '<svg class="icon" data-icon="sparkle"></svg>',
        '<svg class="icon" data-icon="magic_wand"></svg>',
        '<svg id="star-icon"></svg>',
        '<svg class="icon star"></svg>',
    ],
)
def test_sparkle_checker_refuses(bad: str) -> None:
    assert sparkle_problems(bad)


@pytest.mark.parametrize(
    "good", ['<svg class="icon" data-icon="tick"></svg>', '<svg class="plate"></svg>']
)
def test_sparkle_checker_allows(good: str) -> None:
    assert sparkle_problems(good) == []


def test_grocery_and_row_amounts_stay_right_aligned() -> None:
    """#315: only the four-column strips are centred; lists of amounts keep the right edge."""
    css = read_css()
    for selector in (".row-calories", ".amount"):
        decls = next(d for sels, d in rules(css) if selector in sels and "text-align" in d)
        assert decls["text-align"] == "right", selector


def test_card_ingredients_are_a_plain_list_with_no_bullets() -> None:
    """#315: the open list on a card has no bullet markers and no stray gap under it."""
    decls = next(d for sels, d in rules(read_css()) if ".option .ingredients" in sels)
    assert decls["list-style"] == "none"
    assert decls["padding-left"] == "0"
    assert decls["margin"] == "0"
