"""The Fresh Market option card on /plan (#234 AC-2, AC-3, AC-12; task #238)."""

import json
import re
from pathlib import Path
from typing import Any

from mealplanner.planning.view import load_slate_view
from mealplanner.planning.week import week_start_for
from mealplanner.profile.models import DEFAULT_PROFILE
from mealplanner.profile.store import save_profile
from mealplanner.web import format as fmt
from tests.web.plan_support import CAT, THURSDAY, Make, db
from tests.web.test_plan_confirm import confirm, hit_exclusion
from tests.web.test_plan_selection import cards, numbers, option_ids, pick
from tests.web.test_stylesheet import read_css, rules

NUTRIENTS = ("kcal", "protein", "carbs", "fat")


def card_of(page: str, option_id: int) -> str:
    return next(c for c in cards(page) if f'id="option-{option_id}"' in c)


def text_of(fragment: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fragment)).strip()


def slate_options(tmp_path: Path) -> list[Any]:
    conn = db(tmp_path)
    try:
        view = load_slate_view(conn, CAT, 1, week_start_for(THURSDAY.astimezone().date()))
    finally:
        conn.close()
    assert view is not None
    return [s for group in view.options.values() for s in group]


def test_card_shows_strip_equal_to_computed(make: Make, tmp_path: Path) -> None:
    page = make().get("/plan").text
    options = slate_options(tmp_path)
    assert len(options) == 16
    for opt in options:
        n = opt.nutrition
        card = card_of(page, opt.option_id)
        assert '<dl class="strip">' in card
        assert numbers(card) == (
            fmt.calories(n.kcal),
            fmt.grams(n.protein_g),
            fmt.grams(n.carbs_g),
            fmt.grams(n.fat_g),
        )
        for label in ("Calories", "Protein", "Carbs", "Fat"):
            assert re.search(rf"<dt>{label}</dt>", card), label


def test_zero_fat_shows_zero_not_blank(make: Make, tmp_path: Path) -> None:
    page = make().get("/plan").text
    opt = next(o for o in slate_options(tmp_path) if o.draft.name == "Test meal number 0")
    assert opt.nutrition.fat_g == 0
    assert numbers(card_of(page, opt.option_id))[3] == "0.0"
    assert numbers(card_of(page, opt.option_id))[3] != ""


def meta_cells(card: str) -> list[tuple[str, str]]:
    """The (hidden label, value) of each cell of the card's ``dl.meta``."""
    meta = re.search(r'<dl class="meta">(.*?)</dl>', card, re.S)
    assert meta, "no dl.meta"
    return re.findall(
        r'<div>\s*<dt class="visually-hidden">([^<]*)</dt>\s*<dd>([^<]*)</dd>\s*</div>', meta[1]
    )


def test_card_meta_cells(make: Make, tmp_path: Path) -> None:
    """AC-29: the cook time and each tag in their own cell, in the stored order."""
    page = make().get("/plan").text
    for opt in slate_options(tmp_path):
        card = card_of(page, opt.option_id)
        assert meta_cells(card) == [
            ("Cook time", f"{opt.draft.cook_minutes} min"),
            *(("Tag", tag) for tag in opt.draft.tags),
        ]
        assert not re.search(r'<p class="meta">', card)
        meta = re.search(r'<dl class="meta">(.*?)</dl>', card, re.S)
        assert meta
        assert not re.search(r"[,·|/]", re.sub(r"<[^>]+>", "", meta[1]))
    first = card_of(page, slate_options(tmp_path)[0].option_id)
    assert meta_cells(first) == [("Cook time", "30 min"), ("Tag", "quick")]
    assert not re.search(r'class="[^"]*\b(chip|badge|tag)\b', first)


def test_card_meta_keeps_the_stored_tag_order(make: Make, tmp_path: Path) -> None:
    client = make()
    opt = slate_options(tmp_path)[0]
    conn = db(tmp_path)
    try:
        row = conn.execute("SELECT data FROM slate_options WHERE id = ?", (opt.option_id,))
        data = json.loads(row.fetchone()["data"])
        data["tags"] = ["quick", "high-protein", "vegan"]
        conn.execute(
            "UPDATE slate_options SET data = ? WHERE id = ?", (json.dumps(data), opt.option_id)
        )
        conn.commit()
    finally:
        conn.close()
    card = card_of(client.get("/plan").text, opt.option_id)
    assert meta_cells(card) == [
        ("Cook time", "30 min"),
        ("Tag", "quick"),
        ("Tag", "high-protein"),
        ("Tag", "vegan"),
    ]


def test_card_without_tags_shows_only_minutes(make: Make, tmp_path: Path) -> None:
    client = make()
    opt = slate_options(tmp_path)[0]
    conn = db(tmp_path)
    try:
        row = conn.execute("SELECT data FROM slate_options WHERE id = ?", (opt.option_id,))
        data = json.loads(row.fetchone()["data"])
        data["tags"] = []
        conn.execute(
            "UPDATE slate_options SET data = ? WHERE id = ?", (json.dumps(data), opt.option_id)
        )
        conn.commit()
    finally:
        conn.close()
    card = card_of(client.get("/plan").text, opt.option_id)
    assert meta_cells(card) == [("Cook time", "30 min")]


def test_each_card_says_per_serving_above_its_macros(make: Make) -> None:
    """#315 (owner decision): the card itself says its numbers are per serving, once each."""
    page = make().get("/plan").text
    assert "Numbers are per serving" not in page
    cards = re.findall(r'<article class="option.*?</article>', page, re.S)
    assert cards
    for card in cards:
        assert card.count("Per serving") == 1
        assert card.index("Per serving") < card.index('class="strip')


def test_ingredients_line_has_an_arrow_that_turns_when_open(make: Make) -> None:
    page = make().get("/plan").text
    for summary in re.findall(r"<summary>(.*?)</summary>", page, re.S):
        assert 'data-icon="chevron"' in summary, summary
    css = read_css()
    assert re.search(r"details\[open\] > summary \.icon\s*\{[^}]*rotate", css)


def test_servings_said_once(make: Make) -> None:
    """Rule 2: the line above the cards holds the servings; no card says it again."""
    page = make().get("/plan").text
    line = "Recipes are written for 2 servings. Show recipe can take a moment."
    assert page.count(line) == 1
    assert page.index(line) < page.index("<article")
    assert page.count("Written for") == 0
    assert page.count("May take a moment") == 0
    assert page.count("can take a moment") == 1


def test_confirmed_line_has_no_show_recipe_sentence(make: Make, tmp_path: Path) -> None:
    client = make()
    pick(client, option_ids(tmp_path, "lunch")[0])
    assert confirm(client).status_code == 303
    page = client.get("/plan").text
    assert "Recipes are written for 2 servings." in page
    assert "Show recipe" not in page
    assert "take a moment" not in page


def test_servings_follow_the_profile(make: Make, tmp_path: Path) -> None:
    client = make()
    conn = db(tmp_path)
    try:
        save_profile(conn, 1, DEFAULT_PROFILE.model_copy(update={"servings": 4}), now=THURSDAY)
    finally:
        conn.close()
    assert "Recipes are written for 4 servings." in client.get("/plan").text


def test_per_serving_is_on_the_picked_card_when_confirmed(make: Make, tmp_path: Path) -> None:
    client = make()
    pick(client, option_ids(tmp_path, "lunch")[0])
    assert confirm(client).status_code == 303
    page = client.get("/plan").text
    assert "Numbers are per serving" not in page
    assert page.count("Per serving") == len(re.findall(r'<article class="option', page))


def test_ingredients_in_details(make: Make, tmp_path: Path) -> None:
    page = make().get("/plan").text
    for opt in slate_options(tmp_path):
        card = card_of(page, opt.option_id)
        m = re.search(
            r"<details>\s*<summary>Ingredients<svg.*?</svg></summary>(.*?)</details>", card, re.S
        )
        assert m, opt.option_id
        inner = m[1]
        for ing in opt.draft.ingredients:
            name = CAT.get(ing.ingredient_id).name
            assert name in inner
        assert "Written for" not in inner  # said once above the cards (rule 2)
        assert "<details open" not in card
        assert "<h4>" not in card


def test_pick_states_differ(make: Make, tmp_path: Path) -> None:
    client = make()
    lunch = option_ids(tmp_path, "lunch")
    pick(client, lunch[0])
    page = client.get("/plan").text
    unpicked = card_of(page, lunch[1])
    picked = card_of(page, lunch[0])

    btn = re.search(r'<button[^>]*class="[^"]*\bpick\b[^"]*"[^>]*>(.*?)</button>', unpicked, re.S)
    assert btn
    assert text_of(btn[1]).startswith("Pick")
    assert "<svg" in btn[1]
    assert 'data-icon="add"' in btn[1]
    assert 'aria-pressed="true"' not in unpicked
    assert f'action="/plan/options/{lunch[1]}/pick"' in unpicked
    assert 'class="button tonal pick"' in btn[0]  # tonal, like Picked: one filled button a page

    btn = re.search(r'<button[^>]*class="[^"]*\bunpick\b[^"]*"[^>]*>(.*?)</button>', picked, re.S)
    assert btn
    assert text_of(btn[1]).startswith("Picked")
    assert 'aria-pressed="true"' in btn[0]
    assert 'data-icon="tick"' in btn[1]
    assert f'action="/plan/options/{lunch[0]}/unpick"' in picked
    assert 'class="option picked"' in picked
    assert "picked-label" not in picked
    assert "&#10003;" not in picked
    assert 'class="option"' in unpicked


def test_button_names_include_dish(make: Make, tmp_path: Path) -> None:
    client = make()
    lunch = option_ids(tmp_path, "lunch")
    pick(client, lunch[0])
    page = client.get("/plan").text
    for oid, texts in ((lunch[1], ("Pick", "Show recipe", "Replace")), (lunch[0], ("Picked",))):
        card = card_of(page, oid)
        dish_match = re.search(r"<h3>(.*?)</h3>", card)
        assert dish_match is not None
        dish = dish_match[1]
        for verb in texts:
            m = re.search(
                rf"<button[^>]*>\s*(?:<svg.*?</svg>)?\s*{verb}"
                rf'<span class="visually-hidden"> {re.escape(dish)}</span>\s*</button>',
                card,
                re.S,
            )
            assert m, (oid, verb)


def test_full_meal_type_disables_pick(make: Make, tmp_path: Path) -> None:
    client = make()
    lunch = option_ids(tmp_path, "lunch")
    for i in lunch[:5]:
        pick(client, i)
    card = card_of(client.get("/plan").text, lunch[5])
    assert re.search(r'<button[^>]*class="[^"]*\bpick\b[^"]*"[^>]* disabled', card)
    assert "You have picked all you can. Remove one to change." in card


def test_unavailable_card_has_no_numbers(make: Make, tmp_path: Path) -> None:
    client = make()
    lunch = option_ids(tmp_path, "lunch")
    pick(client, lunch[0])
    hit_exclusion(tmp_path)
    page = client.get("/plan").text
    for oid, button in ((lunch[0], "unpick"), (lunch[1], "replace")):
        card = card_of(page, oid)
        assert "unavailable" in card
        assert "This option no longer fits your profile" in card
        assert "data-nutrient" not in card
        assert '<dl class="strip">' not in card
        assert "card-media" not in card
        assert re.search(rf'class="[^"]*\b{button}\b', card)  # the hook stays beside the variant
    conn = db(tmp_path)
    try:
        save_profile(conn, 1, DEFAULT_PROFILE, now=THURSDAY)
    finally:
        conn.close()


def test_tile_class_is_stable(make: Make) -> None:
    client = make()
    first = client.get("/plan").text
    second = client.get("/plan").text
    ids = [int(i) for i in re.findall(r'<article class="[^"]*" id="option-(\d+)"', first)]
    assert len(ids) == 16
    for oid in ids:
        expected = f'<div class="card-media tile-{oid % 6}">'
        assert expected in card_of(first, oid)
        assert expected in card_of(second, oid)


def test_plate_is_an_image_with_label(make: Make, tmp_path: Path) -> None:
    page = make().get("/plan").text
    opt = slate_options(tmp_path)[0]
    card = card_of(page, opt.option_id)
    assert 'role="img"' in card
    assert f'aria-label="No photo of {opt.draft.name}"' in card
    order = [
        card.index(s)
        for s in ("card-media", "<h3>", '<dl class="meta"', '<dl class="strip"', "<details>")
    ]
    assert order == sorted(order)


def test_confirmed_card_has_no_actions(make: Make, tmp_path: Path) -> None:
    client = make()
    lunch = option_ids(tmp_path, "lunch")
    pick(client, lunch[0])
    assert confirm(client).status_code == 303
    card = card_of(client.get("/plan").text, lunch[0])
    assert "<button" not in card
    assert "<dl" in card
    assert "<details>" in card
    assert "card-media" in card


def test_media_box_reserved() -> None:
    found = {s: d for sels, d in rules(read_css()) for s in sels if s == ".card-media"}
    decls = found[".card-media"]
    assert decls["aspect-ratio"] == "8 / 5"
    assert decls["width"] == "100%"


def test_picked_card_has_full_outline() -> None:
    picked = [d for sels, d in rules(read_css()) if ".option.picked" in sels]
    assert picked
    assert picked[-1]["outline"] == "2px solid var(--green)"  # the one ring is an outline (AC-37)
    unavailable = [d for sels, d in rules(read_css()) if ".option.unavailable" in sels]
    assert unavailable[-1]["outline-style"] == "dashed"
