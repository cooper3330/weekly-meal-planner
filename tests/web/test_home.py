"""The home page, "This week" (#240 Part A, #234 AC-6, AC-13, AC-29, AC-32, AC-36, AC-40)."""

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mealplanner.app import create_app
from mealplanner.config import load_settings
from mealplanner.llm.fake import FakeLLMClient
from mealplanner.planning.selection import pick_option
from mealplanner.profile.models import DEFAULT_PROFILE
from mealplanner.profile.store import save_profile
from mealplanner.web import format as fmt
from tests.web.plan_support import CAT, OWNER, THURSDAY, Make, db
from tests.web.test_plan_confirm import confirm, hit_exclusion, reopen
from tests.web.test_plan_selection import option_ids, pick

NO_PROFILE = "Set up your profile first, so the options fit your needs."
NO_SLATE = "No options for this week yet."
CHOOSE = "Choose this week's meals"


def bare_client(tmp_path: Path, *, profile: bool, other: bool = False) -> Iterator[TestClient]:
    settings = load_settings(
        {
            "MEALPLANNER_PHOTOS": "off",
            "MEALPLANNER_DATA_DIR": str(tmp_path),
            "MEALPLANNER_OWNER_LOGIN": "owner@example.com",
        }
    )
    app = create_app(settings, llm_client=FakeLLMClient([]), catalog=CAT, clock=lambda: THURSDAY)
    with TestClient(app, base_url="http://localhost", headers=OWNER) as client:
        if profile:
            conn = db(tmp_path)
            try:
                save_profile(conn, 1, DEFAULT_PROFILE, now=THURSDAY)
            finally:
                conn.close()
        yield client


@pytest.fixture
def no_profile(tmp_path: Path) -> Iterator[TestClient]:
    yield from bare_client(tmp_path, profile=False)


@pytest.fixture
def no_slate(tmp_path: Path) -> Iterator[TestClient]:
    yield from bare_client(tmp_path, profile=True)


def main_of(body: str) -> str:
    found = re.search(r"<main.*?</main>", body, re.S)
    assert found
    return found[0]


def text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).replace("&#39;", "'").strip()


def rows(body: str) -> list[tuple[str, str]]:
    """(href, inner html) of every ``<a class="row">`` in main."""
    return [
        (m[1], m[2])
        for m in re.finditer(
            r'<a class="row"[^>]*href="([^"]*)"[^>]*>(.*?)</a>', main_of(body), re.S
        )
    ]


def primaries(body: str) -> list[tuple[str, str]]:
    return [
        (m[1], text(m[2]))
        for m in re.finditer(r'<a class="button primary" href="([^"]*)"[^>]*>(.*?)</a>', body, re.S)
    ]


def average(body: str) -> dict[str, str]:
    strip = re.search(r'<dl class="strip totals" data-summary="average">(.*?)</dl>', body, re.S)
    assert strip, "no average strip"
    return dict(re.findall(r'data-nutrient="(\w+)">\s*([^<\s]+)\s*<', strip[1]))


def week_label(body: str) -> str:
    found = re.search(r'<p class="sub">(.*?)</p>', body, re.S)
    assert found
    return found[1].strip()


def pick_two(client: TestClient, tmp_path: Path) -> list[int]:
    chosen = [option_ids(tmp_path, "dinner")[1], option_ids(tmp_path, "lunch")[2]]
    for i in chosen:
        assert pick(client, i).status_code == 303
    return chosen


def media(body: str) -> list[str]:
    return re.findall(r'<div class="card-media (tile-\d)">', main_of(body))


# --- empty states (AC-6) ------------------------------------------------------------------


def test_home_no_profile_empty_state(no_profile: TestClient) -> None:
    body = no_profile.get("/").text
    assert NO_PROFILE in text(body)
    assert primaries(main_of(body)) == [("/plan", CHOOSE)]
    assert "meals picked" not in body
    assert "Average per meal" not in body
    assert media(body) == ["tile-0"]


def test_home_no_slate_empty_state(no_slate: TestClient) -> None:
    body = no_slate.get("/").text
    assert NO_SLATE in text(body)
    assert NO_PROFILE not in text(body)
    assert primaries(main_of(body)) == [("/plan", CHOOSE)]
    assert "meals picked" not in body
    assert "Average per meal" not in body
    assert media(body) == ["tile-0"]


def test_home_old_text_and_links_are_gone(make: Make) -> None:
    body = make().get("/").text
    for old in (
        "Your plan for the week will appear here.",
        "This week's options",
        "Your profile",
        "Weekly meal planner",
    ):
        assert old not in text(main_of(body)), old


def test_home_title_block_and_no_greeting(make: Make) -> None:
    body = main_of(make().get("/").text)
    assert re.match(r"<main>\s*<h1>This week</h1>", body)
    assert week_label(body) == "Week of Mon 2 Nov"
    lowered = text(body).lower()
    assert "welcome" not in lowered
    assert "hello" not in lowered


# --- picks (AC-6, AC-13) ------------------------------------------------------------------


def test_home_with_picks(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_two(client, tmp_path)
    home = client.get("/").text
    plan = client.get("/plan").text
    assert week_label(home) == week_label(plan)
    assert "2 meals picked" in text(home)
    assert "Average per meal" in text(home)
    assert average(home) == average(plan)
    assert set(average(home)) == {"kcal", "protein", "carbs", "fat"}
    assert primaries(main_of(home)) == [("/plan", CHOOSE)]


def pickbar_count(plan_html: str) -> str:
    found = re.search(r'data-pickbar="count">(\d+)<', plan_html)
    assert found
    return found[1]


def test_home_count_equals_plan_count(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_two(client, tmp_path)
    home = text(client.get("/").text)
    assert f"{pickbar_count(client.get('/plan').text)} meals picked" in home
    hit_exclusion(tmp_path)
    home = text(client.get("/").text)
    assert f"{pickbar_count(client.get('/plan').text)} meals picked" in home


def test_home_one_pick_reads_in_the_singular(make: Make, tmp_path: Path) -> None:
    client = make()
    assert pick(client, option_ids(tmp_path, "lunch")[0]).status_code == 303
    assert "1 meal picked" in text(client.get("/").text)


def test_home_zero_picks(make: Make) -> None:
    body = make().get("/").text
    assert "0 meals picked" in text(body)
    assert "Average per meal" not in body
    assert 'data-summary="average"' not in body
    assert rows(body) == []
    assert primaries(main_of(body)) == [("/plan", CHOOSE)]


def test_home_rows_link_to_preview_when_open(make: Make, tmp_path: Path) -> None:
    client = make()
    chosen = pick_two(client, tmp_path)
    body = client.get("/").text
    found = rows(body)
    # Lunch first, then dinner, whatever the order of picking.
    assert [h for h, _ in found] == [
        f"/plan/options/{chosen[1]}/recipe",
        f"/plan/options/{chosen[0]}/recipe",
    ]
    unpicked = option_ids(tmp_path, "lunch")[0]
    assert f"/plan/options/{unpicked}/recipe" not in body


def test_home_rows_link_to_recipe_when_confirmed(make: Make, tmp_path: Path) -> None:
    client = make()
    chosen = pick_two(client, tmp_path)
    assert confirm(client).status_code == 303
    found = rows(client.get("/").text)
    assert [h for h, _ in found] == [f"/recipes/{chosen[1]}", f"/recipes/{chosen[0]}"]
    assert reopen(client).status_code == 303
    again = rows(client.get("/").text)
    assert [h for h, _ in again][0] == f"/plan/options/{chosen[1]}/recipe"


def test_home_row_columns(make: Make, tmp_path: Path) -> None:
    client = make()
    chosen = pick_two(client, tmp_path)
    body = client.get("/").text
    plan = client.get("/plan").text
    for (_, inner), oid, kind in zip(
        rows(body), (chosen[1], chosen[0]), ("Lunch", "Dinner"), strict=True
    ):
        cells = re.findall(r"<span class=\"([\w-]+)\">(.*?)</span>", inner, re.S)
        assert [c for c, _ in cells] == ["row-name", "row-type", "row-calories"]
        name, meal_type, calories = (text(v) for _, v in cells)
        assert meal_type == kind
        card = re.search(
            rf'<article class="option[^"]*" id="option-{oid}">(.*?)</article>', plan, re.S
        )
        assert card
        card_name = re.search(r"<h3>(.*?)</h3>", card[1])
        assert card_name
        assert name == card_name[1]
        shown = re.search(r'data-nutrient="kcal">\s*([^<\s]+)', card[1])
        assert shown
        assert calories == f"{shown[1]} Calories"
        assert ", " not in text(inner)
        assert not re.search(r"[·•|/]", text(inner))


def test_home_row_is_one_link_not_three(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_two(client, tmp_path)
    body = main_of(client.get("/").text)
    assert body.count('class="row"') == 2
    # Two pick rows, the primary, and the "Your weeks" link (#297), which is not a pick row.
    assert len(re.findall(r"<a\b", body)) == 4


def test_home_unavailable_pick_row(make: Make, tmp_path: Path) -> None:
    client = make()
    chosen = pick_two(client, tmp_path)
    hit_exclusion(tmp_path)
    body = client.get("/").text
    found = rows(body)
    assert len(found) == 2
    assert [h for h, _ in found] == [f"/plan#option-{chosen[1]}", f"/plan#option-{chosen[0]}"]
    for _, inner in found:
        assert "No longer fits your profile" in text(inner)
        assert not re.search(r"\d+ Calories", text(inner))
    names = [text(i) for _, i in found]
    assert len(set(names)) == 2  # two unavailable rows still have two distinct names
    assert "0 meals picked" in text(body)  # the count is /plan's: only picks that still fit
    assert pickbar_count(client.get("/plan").text) == "0"
    assert "Average per meal" not in body  # nothing that fits is left to average


def test_home_first_pick_unavailable_still_one_plain_image(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_two(client, tmp_path)
    hit_exclusion(tmp_path)
    assert media(client.get("/").text) == ["tile-0"]


# --- the one image (AC-32) ----------------------------------------------------------------


def test_home_one_image(make: Make, tmp_path: Path) -> None:
    client = make()
    body = client.get("/").text
    assert media(body) == ["tile-0"]
    assert body.index("<h1>") < body.index('class="card-media')
    chosen = pick_two(client, tmp_path)
    body = client.get("/").text
    first = chosen[1]  # the lunch comes first
    assert media(body) == [f"tile-{first % 6}"]
    assert len(re.findall(r"<img\b", main_of(body))) == 0
    plates = re.findall(r'<svg class="plate"', main_of(body))
    assert len(plates) == 1
    for _, inner in rows(body):
        assert "<svg" not in inner
        assert "<img" not in inner
    assert 'aria-label="No photo of ' in body


# --- one primary (AC-36) ------------------------------------------------------------------


def test_home_one_primary(make: Make, tmp_path: Path, no_profile: TestClient) -> None:
    client = make()
    states = [client.get("/").text]
    pick_two(client, tmp_path)
    states.append(client.get("/").text)
    assert confirm(client).status_code == 303
    states.append(client.get("/").text)
    states.append(no_profile.get("/").text)
    for body in states:
        assert body.count("primary") == 1
        assert primaries(main_of(body)) == [("/plan", CHOOSE)]


# --- the average goes through the formatter (AC-40) ---------------------------------------


def test_home_average_is_formatted(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_two(client, tmp_path)
    shown = average(client.get("/").text)
    assert re.fullmatch(r"\d+", shown["kcal"])
    assert re.fullmatch(r"\d+\.\d", shown["protein"])
    assert fmt.calories(float(shown["kcal"])) == shown["kcal"]


# --- no model call, identity, isolation ---------------------------------------------------


def test_home_makes_no_model_call(make: Make, tmp_path: Path) -> None:
    client = make()
    pick_two(client, tmp_path)
    client.get("/")
    assert client.app.state.llm_client.calls == []  # type: ignore[attr-defined]  # app.state is dynamic


def test_home_requires_identity(make: Make) -> None:
    client = make()
    assert client.get("/", headers={"Tailscale-User-Login": ""}).status_code == 403
    bare = TestClient(client.app, base_url="http://localhost")
    assert bare.get("/").status_code == 403


def test_home_second_user_isolated(make: Make, tmp_path: Path) -> None:
    client = make()
    other = option_ids(tmp_path, "lunch", user=2)[0]
    conn = db(tmp_path)
    try:
        pick_option(conn, CAT, 2, other, now=THURSDAY)
    finally:
        conn.close()
    body = client.get("/").text
    assert "0 meals picked" in text(body)
    assert rows(body) == []
