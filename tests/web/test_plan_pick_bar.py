"""The sticky pick bar and the Lunches/Dinners switch on the open /plan (#234 AC-4, AC-5, AC-12).

Task #239. The bar repeats ``view.summary``; nothing here computes a second total.
"""

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mealplanner.app import create_app
from mealplanner.config import load_settings
from mealplanner.llm.fake import FakeLLMClient
from mealplanner.planning.selection import load_selection_view
from mealplanner.planning.week import week_start_for
from mealplanner.profile.models import DEFAULT_PROFILE
from mealplanner.profile.store import save_profile
from mealplanner.web import format as fmt
from tests.web.plan_support import CAT, OWNER, THURSDAY, Make, db
from tests.web.test_plan_confirm import confirm
from tests.web.test_plan_selection import option_ids, pick
from tests.web.test_stylesheet import read_css, rules

NUTRIENTS = ("kcal", "protein", "carbs", "fat")


def _one(found: re.Match[str] | None) -> str:
    assert found
    return found[1]


def bar_of(page: str) -> str:
    found = re.search(r'<div class="pickbar">.*?</dl>\s*</div>\s*</div>', page, re.S)
    assert found, "no pick bar"
    return found[0]


def bar_count(page: str) -> str:
    return _one(re.search(r'data-pickbar="count">([^<]*)<', bar_of(page)))


def totals_in(fragment: str) -> tuple[str, ...]:
    return tuple(_one(re.search(rf'data-nutrient="{k}">([^<]*)<', fragment)) for k in NUTRIENTS)


def bar_totals(page: str) -> tuple[str, ...]:
    total = re.search(r'data-pickbar="total".*?</dl>', bar_of(page), re.S)
    assert total
    return totals_in(total[0])


def summary_totals(page: str) -> tuple[str, ...]:
    total = re.search(r'data-summary="total".*?</dl>', page, re.S)
    assert total
    return totals_in(total[0])


def summary_count(page: str) -> str:
    return _one(re.search(r'data-summary="count">([^<]*)<', page))


def assert_matches_summary(page: str) -> None:
    assert bar_count(page) == summary_count(page)
    assert bar_totals(page) == summary_totals(page)


def test_pick_bar_matches_summary(make: Make, tmp_path: Path) -> None:
    client = make()
    lunches = option_ids(tmp_path, "lunch")
    dinners = option_ids(tmp_path, "dinner")
    page = client.get("/plan").text
    assert_matches_summary(page)
    assert bar_count(page) == "0"
    chosen = [lunches[0], dinners[0], lunches[1]]
    for n, oid in enumerate(chosen, start=1):
        assert pick(client, oid).status_code == 303
        page = client.get("/plan").text
        assert_matches_summary(page)
        assert bar_count(page) == str(n)
        assert bar_totals(page) != ("0", "0.0", "0.0", "0.0")
    gone = client.post(f"/plan/options/{chosen[0]}/unpick", follow_redirects=False)
    assert gone.status_code == 303
    page = client.get("/plan").text
    assert_matches_summary(page)
    assert bar_count(page) == "2"


def test_pick_bar_two_rows(make: Make, tmp_path: Path) -> None:
    """AC-30: a title row (count and link), then the card's strip with exactly four cells."""
    client = make()
    for picks in (0, 2):
        for oid in option_ids(tmp_path, "lunch")[:picks]:
            assert pick(client, oid).status_code == 303
        page = client.get("/plan").text
        bar = bar_of(page)
        title = re.search(r'<div class="pickbar-title">(.*?)</div>', bar, re.S)
        assert title
        assert 'class="pickbar-count"' in title[1]
        assert re.findall(r"<a [^>]*>(.*?)</a>", title[1], re.S) == ["Review picks"]
        assert bar.index("pickbar-title") < bar.index('<dl class="strip')
        strip = re.search(r'<dl class="strip"[^>]* data-pickbar="total">(.*?)</dl>', bar, re.S)
        assert strip, "the totals are the same strip as a card's"
        assert len(re.findall(r"<div>\s*<dt>", strip[1])) == 4
        assert re.findall(r"<dt>(\w+)</dt>", strip[1]) == ["Calories", "Protein", "Carbs", "Fat"]
        conn = db(tmp_path)
        try:
            view = load_selection_view(conn, CAT, 1, week_start_for(THURSDAY.astimezone().date()))
        finally:
            conn.close()
        assert view is not None
        t = view.summary.total
        assert bar_totals(page) == (
            fmt.calories(t.kcal),
            fmt.grams(t.protein_g),
            fmt.grams(t.carbs_g),
            fmt.grams(t.fat_g),
        )
        assert bar_count(page) == str(picks)
        assert bar_totals(page) == summary_totals(page)
    # With no picks the bar still has four cells of 0, the same as the summary.


def test_pick_bar_zero_picks_has_four_cells(make: Make) -> None:
    page = make().get("/plan").text
    assert bar_totals(page) == ("0", "0.0", "0.0", "0.0") == summary_totals(page)


def test_pick_bar_singular_and_zero(make: Make, tmp_path: Path) -> None:
    client = make()
    page = client.get("/plan").text
    assert re.search(r"<span[^>]*>0</span> meals picked", bar_of(page))
    assert bar_totals(page) == ("0", "0.0", "0.0", "0.0")
    assert "Traceback" not in page
    lunches = option_ids(tmp_path, "lunch")
    pick(client, lunches[0])
    bar = bar_of(client.get("/plan").text)
    assert re.search(r"<span[^>]*>1</span> meal picked", bar)
    assert "meals picked" not in bar
    pick(client, lunches[1])
    assert re.search(r"<span[^>]*>2</span> meals picked", bar_of(client.get("/plan").text))


def test_no_pick_bar_when_confirmed(make: Make, tmp_path: Path) -> None:
    client = make()
    pick(client, option_ids(tmp_path, "lunch")[0])
    assert 'class="pickbar"' in client.get("/plan").text
    assert confirm(client).status_code == 303
    confirmed = client.get("/plan").text
    assert "pickbar" not in confirmed
    assert 'aria-label="Meal type"' not in confirmed
    assert "Review picks" not in confirmed


@pytest.fixture
def no_slate(tmp_path: Path) -> Iterator[TestClient]:
    settings = load_settings(
        {
            "MEALPLANNER_PHOTOS": "off",
            "MEALPLANNER_DATA_DIR": str(tmp_path),
            "MEALPLANNER_OWNER_LOGIN": "owner@example.com",
        }
    )
    app = create_app(settings, llm_client=FakeLLMClient([]), catalog=CAT, clock=lambda: THURSDAY)
    with TestClient(app, base_url="http://localhost", headers=OWNER) as client:
        conn = db(tmp_path)
        try:
            save_profile(conn, 1, DEFAULT_PROFILE, now=THURSDAY)
        finally:
            conn.close()
        yield client


def test_no_pick_bar_without_slate(no_slate: TestClient) -> None:
    page = no_slate.get("/plan").text
    assert "Find meals" in page
    assert "pickbar" not in page
    assert 'aria-label="Meal type"' not in page


def test_review_picks_links_to_summary(make: Make) -> None:
    page = make().get("/plan").text
    link = re.search(r'<a [^>]*href="#summary"[^>]*>(.*?)</a>', bar_of(page), re.S)
    assert link
    assert re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", link[1])).strip() == "Review picks"
    assert 'class="button primary"' in link[0]  # the one primary of the page
    assert page.count('id="summary"') == 1
    assert page.count('href="#summary"') == 1
    assert "Confirm this week's picks" in page


def test_section_switch(make: Make, tmp_path: Path) -> None:
    client = make()
    pick(client, option_ids(tmp_path, "lunch")[0])
    pick(client, option_ids(tmp_path, "dinner")[0])
    page = client.get("/plan").text
    nav = re.search(r'<nav aria-label="Meal type">(.*?)</nav>', page, re.S)
    assert nav
    links = re.findall(r'<a [^>]*href="([^"]*)"[^>]*>(.*?)</a>', nav[1], re.S)
    assert [(h, re.sub(r"\s+", " ", t).strip()) for h, t in links] == [
        ("#lunches", "Lunches, 1 of 5"),
        ("#dinners", "Dinners, 1 of 5"),
    ]
    assert re.search(r'<section[^>]*id="lunches"', page)
    assert re.search(r'<section[^>]*id="dinners"', page)
    assert "Lunches: 1 of 5 picked" in page  # the headings are unchanged


def test_section_switch_counts_follow_picks(make: Make, tmp_path: Path) -> None:
    page = make().get("/plan").text
    assert "Lunches, 0 of 5" in page
    assert "Dinners, 0 of 5" in page


def css_rule(selector: str) -> dict[str, str]:
    merged: dict[str, str] = {}
    for sels, decls in rules(read_css()):
        if selector in sels:
            merged.update(decls)
    return merged


def test_bars_have_reserved_heights() -> None:
    assert css_rule(".pickbar")["height"] == "var(--pickbar-h)"
    assert css_rule(".tabbar")["height"] == "var(--tabbar-h)"
    pickbar = css_rule(".pickbar")
    assert pickbar["position"] == "sticky"
    assert pickbar["bottom"] == "var(--tabbar-h)"


def test_open_plan_reserves_room_for_both_bars() -> None:
    padding = css_rule("main.has-pickbar")["padding-bottom"]
    assert "var(--tabbar-h)" in padding
    assert "var(--pickbar-h)" in padding


def test_open_plan_main_carries_the_class(make: Make) -> None:
    page = make().get("/plan").text
    assert '<main class="has-pickbar">' in page


def test_other_pages_do_not_reserve_pickbar_room(make: Make) -> None:
    client = make()
    assert "has-pickbar" not in client.get("/profile").text
    assert client.post("/plan/confirm", follow_redirects=False).status_code == 303
    assert "has-pickbar" not in client.get("/plan").text


def test_pick_bar_says_each_total_is_one_serving_of_each_pick() -> None:
    """#315: the bar's totals add up one serving of each pick, and the bar says so."""
    from pathlib import Path

    source = (
        Path(__file__).parents[2] / "src/mealplanner/web/templates/_pick_bar.html"
    ).read_text()
    assert "One serving of each" in source
