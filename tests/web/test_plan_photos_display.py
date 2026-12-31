"""Photos on the option cards, the recipe preview and the home image (#247; #234 AC-9, AC-10,
AC-16, AC-17, AC-32)."""

import re
from pathlib import Path

from tests.web.plan_support import Make, db
from tests.web.test_home import main_of, media
from tests.web.test_photo_route import store
from tests.web.test_plan_cards import card_of
from tests.web.test_plan_selection import option_ids, pick
from tests.web.test_stylesheet import read_css, rules

IMG = re.compile(r"<img\b[^>]*>")


def attr(tag: str, name: str) -> str:
    found = re.search(rf'\b{name}="([^"]*)"', tag)
    assert found, (name, tag)
    return found[1]


def sizes(tmp_path: Path) -> dict[int, tuple[int, int]]:
    conn = db(tmp_path)
    try:
        rows = conn.execute("SELECT slate_option_id, width, height FROM option_photos").fetchall()
    finally:
        conn.close()
    return {r[0]: (r[1], r[2]) for r in rows}


def test_card_with_photo_has_img(make: Make, tmp_path: Path) -> None:
    client = make()
    ids = option_ids(tmp_path, "lunch") + option_ids(tmp_path, "dinner")
    for oid in ids:
        store(tmp_path, 1, oid)
    page = client.get("/plan").text
    seen = []
    for oid in ids:
        card = card_of(page, oid)
        found = IMG.findall(card)
        assert len(found) == 1, oid
        tag = found[0]
        assert attr(tag, "src") == f"/photos/{oid}"
        assert (int(attr(tag, "width")), int(attr(tag, "height"))) == sizes(tmp_path)[oid]
        assert attr(tag, "alt").startswith("Photo of ")
        assert attr(tag, "loading") == "lazy"
        assert attr(tag, "decoding") == "async"
        assert "<svg" not in card.split("<h3>")[0]  # no plate beside the photo
        seen.append(attr(tag, "src"))
    assert len(set(seen)) == len(ids)
    assert not re.findall(r'\b(?:src|href)="http', page)


def test_card_without_photo_has_tile(make: Make, tmp_path: Path) -> None:
    client = make()
    ids = option_ids(tmp_path, "lunch")
    store(tmp_path, 1, ids[0])
    page = client.get("/plan").text
    card = card_of(page, ids[1])
    assert "<img" not in card
    assert 'class="plate"' in card
    assert f'<div class="card-media tile-{ids[1] % 6}">' in card
    assert "<img" in card_of(page, ids[0])


def test_preview_shows_same_media(make: Make, tmp_path: Path) -> None:
    client = make()
    ids = option_ids(tmp_path, "lunch")
    store(tmp_path, 1, ids[0])
    with_photo = client.get(f"/plan/options/{ids[0]}/recipe").text
    tags = IMG.findall(main_of(with_photo))
    assert len(tags) == 1
    assert attr(tags[0], "src") == f"/photos/{ids[0]}"
    assert (int(attr(tags[0], "width")), int(attr(tags[0], "height"))) == sizes(tmp_path)[ids[0]]
    plain = client.get(f"/plan/options/{ids[1]}/recipe").text
    assert "<img" not in main_of(plain)
    assert 'aria-label="No photo of ' in plain
    assert media(plain) == [f"tile-{ids[1] % 6}"]


def test_media_css() -> None:
    img = {}
    for selectors, decls in rules(read_css()):
        if ".card-media img" in selectors:
            img.update(decls)
    assert img["object-fit"] == "cover"
    assert img["width"] == "100%"
    assert img["height"] == "100%"
    assert not [p for p in img if p.startswith("border")]


def test_home_shows_pick_photo(make: Make, tmp_path: Path) -> None:
    client = make()
    lunch = option_ids(tmp_path, "lunch")[2]
    dinner = option_ids(tmp_path, "dinner")[1]
    for oid in (dinner, lunch):
        assert pick(client, oid).status_code == 303
    body = client.get("/").text
    assert IMG.findall(main_of(body)) == []
    assert media(body) == [f"tile-{lunch % 6}"]
    store(tmp_path, 1, dinner)  # the dinner is photographed, but the lunch comes first
    assert IMG.findall(main_of(client.get("/").text)) == []
    store(tmp_path, 1, lunch)
    body = client.get("/").text
    tags = IMG.findall(main_of(body))
    assert len(tags) == 1
    assert attr(tags[0], "src") == f"/photos/{lunch}"
    assert media(body) == [f"tile-{lunch % 6}"]
    assert body.count('class="card-media') == 1
    assert body.index("<h1>") < body.index('class="card-media')
    assert '<svg class="plate"' not in main_of(body)
