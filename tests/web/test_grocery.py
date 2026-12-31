import html as html_lib
import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from mealplanner.app import DB_FILENAME, create_app
from mealplanner.config import load_settings
from mealplanner.grocery.aisles import Aisle
from mealplanner.grocery.display import format_need
from mealplanner.grocery.info import load_grocery_info
from mealplanner.grocery.models import Dimension, NeedLine
from mealplanner.llm.fake import FakeLLMClient
from mealplanner.nutrition.exclusions import ExclusionTerm
from mealplanner.planning.generate import generate_slate
from mealplanner.planning.week import week_start_for
from mealplanner.profile.models import DEFAULT_PROFILE
from mealplanner.profile.store import save_profile
from mealplanner.web import messages
from tests.web.plan_support import (
    CAT,
    OWNER,
    ROOT,
    batch,
    db,
    option,
    plain_batch,
    shown,
    without_tabbar,
)
from tests.web.test_plan_selection import DAY_NAMES

INFO = load_grocery_info(CAT, ROOT / "tests" / "fixtures" / "grocery" / "planning.csv")
THURSDAY = datetime(2026, 10, 29, 12, 0, 0, tzinfo=UTC)
CSS = ROOT / "src" / "mealplanner" / "web" / "static" / "app.css"

Make = Callable[..., TestClient]


def lunches() -> dict[str, Any]:
    # Meal 6 holds egg in grams (from option 6) and 2 eggs counted, so egg has two need lines.
    items = [option(i) for i in range(8)]
    items[6] = option(6, name="Egg Rice Bowl", extra=(("egg", 2, "each"),))
    # A pinch of oil: a tiny need still buys the smallest pack.
    items[7] = option(7, name="Pinch Meal", extra=(("olive_oil", 0.125, "tsp"),))
    return batch(*items)


@pytest.fixture
def make(tmp_path: Path) -> Iterator[Make]:
    clients: list[TestClient] = []

    def factory(*, profile: bool = True) -> TestClient:
        settings = load_settings(
            {
                "MEALPLANNER_PHOTOS": "off",
                "MEALPLANNER_DATA_DIR": str(tmp_path),
                "MEALPLANNER_OWNER_LOGIN": "owner@example.com",
            }
        )
        # A client with nothing scripted fails on any call: the grocery list never reaches it.
        app = create_app(
            settings, llm_client=FakeLLMClient([]), catalog=CAT, clock=lambda: THURSDAY
        )
        app.state.grocery_info = INFO
        client = TestClient(app, base_url="http://localhost", headers=OWNER)
        client.__enter__()
        clients.append(client)
        conn = db(tmp_path)
        try:
            week = week_start_for(THURSDAY.astimezone().date())
            if profile:
                save_profile(conn, 1, DEFAULT_PROFILE, now=THURSDAY)
                seed = FakeLLMClient([lunches(), plain_batch(32, 8)])
                generate_slate(conn, seed, CAT, 1, week_start=week, now=THURSDAY)
        finally:
            conn.close()
        return client

    yield factory
    for c in clients:
        c.__exit__(None, None, None)


def option_id(tmp_path: Path, name: str) -> int:
    conn = db(tmp_path)
    try:
        rows = conn.execute(
            "SELECT id, data FROM slate_options WHERE user_id = 1 AND replaced_at IS NULL"
        ).fetchall()
    finally:
        conn.close()
    return int(next(r["id"] for r in rows if f'"{name}"' in r["data"]))


def pick_confirm(client: TestClient, tmp_path: Path, *names: str) -> None:
    for n in names:
        r = client.post(f"/plan/options/{option_id(tmp_path, n)}/pick", follow_redirects=False)
        assert r.status_code == 303
    assert client.post("/plan/confirm", follow_redirects=False).status_code == 303


def reopen(client: TestClient) -> None:
    assert client.post("/plan/reopen", follow_redirects=False).status_code == 303


def item_html(body: str, ingredient_id: str) -> str:
    start = body.index(f'data-item="{ingredient_id}"')
    stops = (body.find('data-item="', start + 1), body.find("</section>", start))
    return body[start : min(i for i in stops if i >= 0)]


def text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


MEAL_1 = "Test meal number 1"  # dense + chicken
MEAL_3 = "Test meal number 3"  # dense + chicken + rice
MEAL_4 = "Test meal number 4"  # dense + egg
MEAL_PINCH = "Pinch Meal"  # dense + chicken + rice + egg + 1/8 tsp olive oil
MEAL_6 = "Egg Rice Bowl"  # dense + rice + egg (g) + 2 eggs


def test_grocery_page_lists_items(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1, MEAL_3, MEAL_4)
    page = client.get("/grocery")
    assert page.status_code == 200
    body = page.text
    headings = re.findall(r"<h2[^>]*>(.*?)</h2>", body, re.S)
    # chicken (meat), rice (pasta), egg (dairy), dense (canned): in Aisle enum order.
    assert [h.strip() for h in headings] == [
        Aisle.meat_seafood.label,
        Aisle.dairy_eggs.label,
        Aisle.pasta_rice_grains.label,
        Aisle.canned_jarred.label,
    ]
    flat = text(body)
    for name in ("Chicken breast", "White rice", "Egg"):
        assert name in flat
    assert "Used in:" in text(item_html(body, "chicken"))
    assert used_in(item_html(body, "chicken")) == [MEAL_1, MEAL_3]
    assert used_in(item_html(body, "egg")) == [MEAL_4]


def used_in(item: str) -> list[str]:
    """The meal names of a row's "Used in" list, one per list item."""
    found = re.search(r'<ul class="meals">(.*?)</ul>', item, re.S)
    assert found, "Used in is a list"
    return [m.strip() for m in re.findall(r"<li>(.*?)</li>", found[1], re.S)]


def test_grocery_row_amount_cell(make: Make, tmp_path: Path) -> None:
    """AC-29: the name and its meals on the left, the amount and the buy line in a cell."""
    client = make()
    pick_confirm(client, tmp_path, MEAL_1, MEAL_3, MEAL_6)
    body = client.get("/grocery").text
    row = item_html(body, "chicken")
    assert row.index('class="item-name"') < row.index('class="meals"') < row.index('class="amount"')
    cell = re.search(r'<div class="amount">(.*?)</div>', row, re.S)
    assert cell
    needs = re.findall(r'<li class="need">(.*?)</li>', cell[1], re.S)
    assert needs == [format_need(NeedLine(Dimension.mass, 200))]
    assert '<p class="buy">Suggested: buy 1 x 1 lb pack</p>' in cell[1]
    assert 'class="need"' not in row[: row.index('class="amount"')]
    assert "Used in" not in cell[1]
    # Two meals, two items; no comma-joined string.
    assert len(used_in(row)) == 2
    assert f"{MEAL_1}, {MEAL_3}" not in body
    css = CSS.read_text()
    assert re.search(r"\.amount\s*\{[^}]*text-align:\s*right", css)
    # A row with two need lines keeps each in its own list item inside the cell.
    egg = re.search(r'<div class="amount">(.*?)</div>', item_html(body, "egg"), re.S)
    assert egg
    assert len(re.findall(r'<li class="need">', egg[1])) == 2


def test_grocery_page_quantities(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1, MEAL_3, MEAL_6)
    body = client.get("/grocery").text
    merged = format_need(NeedLine(Dimension.mass, 200))
    assert text(item_html(body, "chicken")).count(merged) == 1
    lines = re.findall(r'<li class="need">(.*?)</li>', item_html(body, "egg"), re.S)
    assert [x.strip() for x in lines] == [
        format_need(NeedLine(Dimension.mass, 100)),
        format_need(NeedLine(Dimension.count, 2)),
    ]


def test_grocery_page_buy_suggestion(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    assert "Suggested: buy 1 x 1 lb pack" in text(client.get("/grocery").text)


def test_grocery_page_pinch_buys_the_smallest_pack(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_PINCH)
    oil = text(item_html(client.get("/grocery").text, "olive_oil"))
    assert "Suggested: buy 1 x 16.9 fl oz bottle" in oil


def test_grocery_page_open_week(make: Make, tmp_path: Path) -> None:
    client = make()
    page = client.get("/grocery")
    assert page.status_code == 200
    assert "Confirm your week&#39;s meals to get a grocery list" in page.text or (
        "Confirm your week's meals to get a grocery list" in page.text
    )
    assert 'href="/plan"' in page.text
    assert 'class="item"' not in page.text
    assert '<div class="card">' in page.text
    assert 'class="button primary" href="/plan"' in page.text


def test_grocery_page_unavailable(make: Make, tmp_path: Path) -> None:
    client = make()
    soy = option(5, name="Soy Meal", extra=(("soy_sauce", 1, "tbsp"),))
    conn = db(tmp_path)
    try:
        conn.execute("DELETE FROM slate_options")
        conn.execute("DELETE FROM slates")
        conn.commit()
        items = [option(i) for i in range(8)]
        items[5] = soy
        generate_slate(
            conn,
            FakeLLMClient([batch(*items), plain_batch(32, 8)]),
            CAT,
            1,
            week_start=week_start_for(THURSDAY.astimezone().date()),
            now=THURSDAY,
        )
        pick_ids = [option_id_conn(conn, "Soy Meal"), option_id_conn(conn, MEAL_1)]
    finally:
        conn.close()
    for i in pick_ids:
        assert client.post(f"/plan/options/{i}/pick", follow_redirects=False).status_code == 303
    assert client.post("/plan/confirm", follow_redirects=False).status_code == 303
    conn = db(tmp_path)
    try:
        no_soy = DEFAULT_PROFILE.model_copy(update={"exclusions": frozenset({ExclusionTerm.soy})})
        save_profile(conn, 1, no_soy, now=THURSDAY)
    finally:
        conn.close()
    body = client.get("/grocery").text
    flat = text(body)
    assert shown(messages.PLANNED_MEAL_NO_LONGER_FITS) in body
    assert "A planned meal no longer fits your profile." in flat
    assert 'href="/plan"' in body
    assert 'class="item"' not in body
    assert '<div class="card">' in body
    assert 'class="button primary" href="/plan"' in body
    for name in ("Chicken breast", "Soy sauce", "dense", "Test dense fuel"):
        assert name not in body


def option_id_conn(conn: Any, name: str) -> int:
    rows = conn.execute(
        "SELECT id, data FROM slate_options WHERE user_id = 1 AND replaced_at IS NULL"
    ).fetchall()
    return int(next(r["id"] for r in rows if f'"{name}"' in r["data"]))


def test_grocery_page_no_meals(make: Make) -> None:
    client = make()
    assert client.post("/plan/confirm", follow_redirects=False).status_code == 303
    body = client.get("/grocery").text
    assert "No meals planned this week." in body
    assert 'class="item"' not in body
    assert '<div class="card">' in body
    assert 'class="button primary" href="/plan"' in body


def test_grocery_page_no_profile(make: Make) -> None:
    client = make(profile=False)
    page = client.get("/grocery")
    assert page.status_code == 200
    assert 'href="/profile"' in page.text
    assert 'class="item"' not in page.text
    assert '<div class="card">' in page.text
    assert 'class="button primary" href="/profile"' in page.text


def test_print_css_present(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    body = client.get("/grocery").text
    assert '<link rel="stylesheet" href="/static/app.css">' in body
    # The one script is the page's own file (#249); nothing inline.
    assert re.findall(r"<script\b[^>]*>", body) == ['<script src="/static/grocery.js" defer>']
    assert not re.search(r'(src|href)="https?://', body)
    css = CSS.read_text()
    assert "@media print" in css
    print_block = css[css.index("@media print") :]
    assert "break-after: avoid" in print_block
    assert "display: none" in print_block
    assert "#000" in print_block
    assert "Print or Share" in body


def test_plan_links_grocery_when_confirmed(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    page = client.get("/plan").text
    assert 'href="/grocery"' in page
    assert "Grocery list" in page


def test_plan_no_grocery_link_while_open(make: Make, tmp_path: Path) -> None:
    # Narrowed by ADR 0032 Decision 6: the tab bar's own four links are the one exception.
    client = make()
    assert "/grocery" not in without_tabbar(client.get("/plan").text)
    pick_confirm(client, tmp_path, MEAL_1)
    reopen(client)
    page = without_tabbar(client.get("/plan").text)
    assert "/grocery" not in page
    assert "Grocery list" not in page


def test_no_nutrition_or_targets(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1, MEAL_3, MEAL_4)
    flat = text(client.get("/grocery").text).lower()
    # Two fixture ingredients carry kcal in their catalog names; real names do not.
    flat = re.sub(r"test (dense )?fuel \([^)]*\)", "", flat)
    for word in ("kcal", "calorie", "protein", "carbohydrate", "carbs", "fat", "target", "goal"):
        assert not re.search(rf"\b{word}", flat), word
    assert not DAY_NAMES.search(flat)


def test_requires_login(make: Make) -> None:
    client = make()
    r = client.get("/grocery", headers={"Tailscale-User-Login": "stranger@example.com"})
    assert r.status_code == 403


def test_week_heading(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    plan_week = re.search(r'<p class="sub">(.*?)</p>', client.get("/plan").text, re.S)
    grocery_week = re.search(r'<p class="sub">(.*?)</p>', client.get("/grocery").text, re.S)
    assert plan_week
    assert grocery_week
    assert plan_week.group(1) == grocery_week.group(1)
    assert "<h1>Grocery list</h1>" in client.get("/grocery").text


def test_offline(make: Make, tmp_path: Path) -> None:
    # The model client is empty and fails on any call; the whole flow works without it.
    client = make()
    assert client.get("/grocery").status_code == 200
    pick_confirm(client, tmp_path, MEAL_1)
    assert client.get("/grocery").status_code == 200
    assert (tmp_path / DB_FILENAME).exists()


# --- aisle cards and saved check-offs (#241, ADR 0032 Decision 7) ---------------------------


def check_rows(tmp_path: Path) -> int:
    conn = db(tmp_path)
    try:
        return int(conn.execute("SELECT COUNT(*) FROM grocery_checks").fetchone()[0])
    finally:
        conn.close()


def tick(client: TestClient, ingredient_id: str, value: str = "1", **kw: Any) -> Any:
    return client.post(
        f"/grocery/items/{ingredient_id}",
        data={"checked": value},
        follow_redirects=False,
        **kw,
    )


def item_tag(body: str, ingredient_id: str) -> str:
    return body.split(f'data-item="{ingredient_id}"')[1].split(">")[0]


def test_items_under_aisle_cards(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1, MEAL_3, MEAL_4)
    body = client.get("/grocery").text
    sections = re.findall(r'<section class="aisle card">(.*?)</section>', body, re.S)
    expected = [["chicken"], ["egg"], ["rice"], ["dense"]]
    assert len(sections) == len(expected)
    for section, ids in zip(sections, expected, strict=True):
        assert re.search(r"<h2[^>]*>", section)
        assert re.findall(r'<li class="item" id="item-([\w-]+)"', section) == ids


def test_row_has_check_form(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    body = client.get("/grocery").text
    item = item_html(body, "chicken")
    assert item.count("<form") == 1
    assert 'method="post" action="/grocery/items/chicken"' in item
    assert '<input type="hidden" name="checked" value="1">' in item
    button = re.search(r"<button[^>]*>.*?</button>", item, re.S)
    assert button
    assert 'class="check"' in button[0]
    assert 'role="checkbox"' in button[0]
    assert 'aria-checked="false"' in button[0]
    assert 'type="submit"' in button[0]
    assert "Check off Chicken breast" in text(button[0]).replace("  ", " ")
    assert '<span class="check-verb">Check off</span>' in button[0]
    assert "<svg" in button[0]  # the check icon is always in the markup
    assert "item-name" not in button[0]  # the button does not wrap the item text
    assert '<li class="item" id="item-chicken" data-item="chicken" data-checked="false">' in body


def test_check_saves_and_redirects(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1, MEAL_4)
    r = tick(client, "chicken")
    assert r.status_code == 303
    assert r.headers["location"] == "/grocery#item-chicken"
    body = client.get("/grocery").text
    item = item_html(body, "chicken")
    assert 'data-checked="true"' in item_tag(body, "chicken")
    assert 'aria-checked="true"' in item
    assert '<input type="hidden" name="checked" value="0">' in item
    assert "Uncheck Chicken breast" in text(item).replace("  ", " ")
    assert 'data-checked="false"' in item_tag(body, "egg")
    assert tick(client, "chicken", "0").status_code == 303
    assert 'aria-checked="false"' in item_html(client.get("/grocery").text, "chicken")


def test_check_is_target_state_not_toggle(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    tick(client, "chicken")
    tick(client, "chicken")
    assert 'aria-checked="true"' in item_html(client.get("/grocery").text, "chicken")
    assert check_rows(tmp_path) == 1


def test_new_week_starts_unchecked(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    tick(client, "chicken")
    next_week = week_start_for(THURSDAY.astimezone().date()) + timedelta(days=7)
    conn = db(tmp_path)
    try:
        generate_slate(
            conn,
            # An extra ingredient keeps every meal's ingredient set apart from last week's.
            FakeLLMClient(
                [
                    batch(
                        *(
                            option(i, name=f"Next lunch {i}", extra=(("olive_oil", 1, "tsp"),))
                            for i in range(7)
                        ),
                        option(0, name="Next lunch 7", extra=(("soy_sauce", 1, "tbsp"),)),
                    ),
                    batch(
                        *(
                            option(i, name=f"Next dinner {i}", extra=(("olive_oil", 1, "tsp"),))
                            for i in range(32, 40)
                        )
                    ),
                ]
            ),
            CAT,
            1,
            week_start=next_week,
            now=THURSDAY,
        )
        rows = conn.execute(
            "SELECT id, data FROM slate_options WHERE slate_id = "
            "(SELECT id FROM slates WHERE week_start = ?) AND replaced_at IS NULL",
            (next_week.isoformat(),),
        ).fetchall()
        new_id = next(r["id"] for r in rows if '"Next lunch 1"' in r["data"])
    finally:
        conn.close()
    client.app.state.clock = lambda: THURSDAY + timedelta(days=7)  # type: ignore[attr-defined]  # app.state is dynamic
    assert client.post(f"/plan/options/{new_id}/pick", follow_redirects=False).status_code == 303
    assert client.post("/plan/confirm", follow_redirects=False).status_code == 303
    body = client.get("/grocery").text
    assert 'data-checked="false"' in body
    assert 'data-checked="true"' not in body
    assert 'aria-checked="true"' not in body


def test_reconfirm_starts_unchecked(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    tick(client, "chicken")
    reopen(client)
    assert client.post("/plan/confirm", follow_redirects=False).status_code == 303
    body = client.get("/grocery").text
    assert 'data-checked="false"' in body
    assert 'data-checked="true"' not in body


def test_check_refused_while_open(make: Make, tmp_path: Path) -> None:
    client = make()
    assert tick(client, "chicken").status_code == 409
    pick_confirm(client, tmp_path, MEAL_1)
    reopen(client)
    assert tick(client, "chicken").status_code == 409
    assert check_rows(tmp_path) == 0


def test_check_refused_for_item_not_on_list(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    assert tick(client, "no_such_ingredient").status_code == 409
    assert tick(client, "egg").status_code == 409  # a catalog id, but not in this week's list
    assert check_rows(tmp_path) == 0


def test_check_refused_when_meal_no_longer_fits(make: Make, tmp_path: Path) -> None:
    client = make()
    soy = option(5, name="Soy Meal", extra=(("soy_sauce", 1, "tbsp"),))
    conn = db(tmp_path)
    try:
        conn.execute("DELETE FROM slate_options")
        conn.execute("DELETE FROM slates")
        conn.commit()
        items = [option(i) for i in range(8)]
        items[5] = soy
        generate_slate(
            conn,
            FakeLLMClient([batch(*items), plain_batch(32, 8)]),
            CAT,
            1,
            week_start=week_start_for(THURSDAY.astimezone().date()),
            now=THURSDAY,
        )
    finally:
        conn.close()
    pick_confirm(client, tmp_path, "Soy Meal", MEAL_1)
    assert tick(client, "chicken").status_code == 303
    conn = db(tmp_path)
    try:
        no_soy = DEFAULT_PROFILE.model_copy(update={"exclusions": frozenset({ExclusionTerm.soy})})
        save_profile(conn, 1, no_soy, now=THURSDAY)
    finally:
        conn.close()
    assert tick(client, "chicken", "0").status_code == 409
    assert tick(client, "soy_sauce").status_code == 409
    assert check_rows(tmp_path) == 1  # only the earlier tick


def test_check_refused_with_no_meals(make: Make, tmp_path: Path) -> None:
    client = make()
    assert client.post("/plan/confirm", follow_redirects=False).status_code == 303
    assert tick(client, "chicken").status_code == 409
    assert check_rows(tmp_path) == 0


def test_check_without_profile_behaves_like_other_routes(make: Make, tmp_path: Path) -> None:
    client = make(profile=False)
    assert tick(client, "chicken").status_code == 409  # like confirm: "Set up your profile first."
    assert check_rows(tmp_path) == 0


@pytest.mark.parametrize("value", [None, "2", "yes", ""])
def test_check_bad_value(make: Make, tmp_path: Path, value: str | None) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    data = {} if value is None else {"checked": value}
    r = client.post("/grocery/items/chicken", data=data, follow_redirects=False)
    assert r.status_code == 422
    assert check_rows(tmp_path) == 0


def test_check_cross_site_refused(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    r = tick(client, "chicken", headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code in (400, 403)
    assert check_rows(tmp_path) == 0


def test_get_grocery_writes_nothing(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    client.get("/grocery")
    assert check_rows(tmp_path) == 0
    tick(client, "chicken")
    assert check_rows(tmp_path) == 1
    client.get("/grocery")
    assert check_rows(tmp_path) == 1


def test_other_users_ticks_not_shown(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    conn = db(tmp_path)
    try:
        cid = conn.execute("SELECT id FROM selection_confirmations").fetchone()["id"]
        conn.execute("INSERT INTO users (id, created_at) VALUES (2, '2026-01-01T00:00:00Z')")
        conn.execute(
            "INSERT INTO grocery_checks VALUES (?, 2, 'chicken', '2026-01-01T00:00:00Z')", (cid,)
        )
        conn.commit()
    finally:
        conn.close()
    assert 'data-checked="true"' not in client.get("/grocery").text


def css_rules(selector_part: str, css: str | None = None) -> list[str]:
    css = re.sub(r"/\*.*?\*/", "", css if css is not None else CSS.read_text(), flags=re.S)
    return [b for s, b in re.findall(r"([^{}]+)\{([^{}]*)\}", css) if selector_part in s]


def test_check_state_css() -> None:
    bodies = " ".join(css_rules('.item[data-checked="true"]'))
    assert "line-through" in bodies
    assert "var(--muted)" in bodies


def test_check_box_size() -> None:
    bodies = " ".join(css_rules(".check"))
    assert re.search(r"(?<![\w-])width:\s*44px", bodies) or "min-width: 44px" in bodies
    assert re.search(r"(?<![\w-])height:\s*44px", bodies) or "min-height: 44px" in bodies


def test_print_hides_checks_and_strike() -> None:
    css = CSS.read_text()
    block = css[css.index("@media print") :]
    hidden = " ".join(css_rules(".item form", block))
    assert "display: none" in hidden
    checked = " ".join(css_rules('.item[data-checked="true"]', block))
    assert "text-decoration: none" in checked
    assert "color: #000" in checked


# --- background saving (#249, ADR 0032 Decision 7) -------------------------------------------

BACKGROUND = {"X-Background-Save": "1"}
GROCERY_JS_TAG = '<script src="/static/grocery.js" defer></script>'
RETRY_SENTENCE = "Not saved. Check your connection, then tap to try again."
CHANGED_SENTENCE = "Not saved. This week's list changed."


def test_background_post_returns_204(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    r = tick(client, "chicken", headers=BACKGROUND)
    assert r.status_code == 204
    assert r.content == b""
    assert "location" not in r.headers
    assert 'data-checked="true"' in item_tag(client.get("/grocery").text, "chicken")
    r = tick(client, "chicken", "0", headers=BACKGROUND)
    assert r.status_code == 204
    assert 'data-checked="false"' in item_tag(client.get("/grocery").text, "chicken")


def test_background_post_refusals_keep_codes(make: Make, tmp_path: Path) -> None:
    client = make()
    # An open week: nothing to tick.
    assert tick(client, "chicken", headers=BACKGROUND).status_code == 409
    pick_confirm(client, tmp_path, MEAL_1)
    assert tick(client, "no-such-item", headers=BACKGROUND).status_code == 409
    assert tick(client, "chicken", "2", headers=BACKGROUND).status_code == 422
    assert tick(client, "chicken", "", headers=BACKGROUND).status_code == 422
    assert check_rows(tmp_path) == 0


def test_background_post_cross_site_refused(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    r = tick(client, "chicken", headers={**BACKGROUND, "Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403
    assert check_rows(tmp_path) == 0


@pytest.mark.parametrize("value", ["0", "true", "", "1 x"])
def test_plain_post_still_redirects(make: Make, tmp_path: Path, value: str) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    r = tick(client, "chicken", headers={"X-Background-Save": value})
    assert r.status_code == 303
    assert r.headers["location"] == "/grocery#item-chicken"
    assert check_rows(tmp_path) == 1


def test_grocery_script_tag(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    body = client.get("/grocery").text
    assert re.findall(r"<script\b[^>]*>.*?</script>", body, re.S) == [GROCERY_JS_TAG]
    assert "app.js" not in body
    assert "grocery.js" not in client.get("/plan").text


def test_grocery_script_tag_no_profile(make: Make) -> None:
    body = make(profile=False).get("/grocery").text
    scripts = re.findall(r"<script\b[^>]*>.*?</script>", body, re.S)
    assert scripts == [GROCERY_JS_TAG]
    assert "app.js" not in body


def test_grocery_js_served(make: Make) -> None:
    client = make()
    r = client.get("/static/grocery.js")
    assert r.status_code == 200
    assert r.headers["content-type"].split(";")[0] in ("text/javascript", "application/javascript")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "content-security-policy" in r.headers


def template_html(body: str, template_id: str) -> str:
    found = re.findall(rf'<template id="{template_id}">(.*?)</template>', body, re.S)
    assert len(found) == 1, template_id
    return str(found[0])


def test_save_failed_templates(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_confirm(client, tmp_path, MEAL_1)
    body = client.get("/grocery").text
    assert str(messages.GROCERY_NOT_SAVED_OFFLINE) == RETRY_SENTENCE
    assert messages.GROCERY_NOT_SAVED_CHANGED.text == CHANGED_SENTENCE
    retry = template_html(body, "save-failed-retry")
    buttons = re.findall(r"<button\b[^>]*>", retry)
    assert len(buttons) == 1
    assert 'type="button"' in buttons[0]
    assert "retry" in buttons[0]
    assert text(retry).strip() == RETRY_SENTENCE
    reload_ = template_html(body, "save-failed-reload")
    assert "<button" not in reload_
    links = re.findall(r"<a\b([^>]*)>(.*?)</a>", reload_, re.S)
    assert len(links) == 1
    assert "reload" in links[0][0]
    assert text(links[0][1]).strip() == "Reload the page"
    assert CHANGED_SENTENCE in html_lib.unescape(text(reload_))
    for html in (retry, reload_):
        assert not re.search(r"\d", html_lib.unescape(html))
        assert "Chicken" not in html
    assert body.count('id="save-status"') == 1
    status = re.findall(r'<p\b[^>]*\bid="save-status"[^>]*>(.*?)</p>', body, re.S)
    assert status == [""]
    assert 'role="status"' in re.findall(r'<p\b[^>]*\bid="save-status"[^>]*>', body)[0]


def test_no_save_templates_without_a_list(make: Make) -> None:
    body = make().get("/grocery").text
    assert "save-failed" not in body
    assert "save-status" not in body
    # The page carries its script in every state; with no rows it has nothing to bind.
    assert re.findall(r"<script\b[^>]*>", body) == ['<script src="/static/grocery.js" defer>']


def test_save_failed_css() -> None:
    css = re.sub(r"/\*.*?\*/", "", CSS.read_text(), flags=re.S)
    for body in css_rules('.item[data-save="failed"]'):
        assert not re.search(r"(?<![\w-])(outline|border)", body), body
    box = " ".join(css_rules(".save-failed"))
    assert "position: absolute" in box
    assert "height: 44px" in box
    assert "background: var(--card)" in box
    assert "bottom: 0" in box
    assert "right: 0" in box
    z = re.search(r"z-index:\s*(\d+)", box)
    assert z
    assert int(z[1]) >= 2  # above .check (1), whose ::after-label overlay covers the row
    for selector in (".retry", ".reload"):
        assert re.search(r"min-height:\s*44px", " ".join(css_rules(selector))), selector
    print_block = css[css.index("@media print") :]
    assert "display: none" in " ".join(css_rules(".save-failed", print_block))
    assert "color: var(--danger)" in " ".join(css_rules(".save-failed"))
    for selector in (".save-failed", ".retry", ".reload", '.item[data-save="failed"]'):
        assert not re.search(r"animation|transition", " ".join(css_rules(selector))), selector
