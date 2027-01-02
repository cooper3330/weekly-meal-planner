import re
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from markupsafe import escape

from mealplanner.app import DB_FILENAME, create_app
from mealplanner.config import load_settings
from mealplanner.nutrition.exclusions import ExclusionTerm
from mealplanner.profile.models import DEFAULT_PROFILE, Profile
from mealplanner.profile.store import get_current_profile, get_profile_version
from mealplanner.web import messages
from tests.web.plan_support import shown

OWNER = {"Tailscale-User-Login": "owner@example.com", "Sec-Fetch-Site": "same-origin"}
NOW = datetime(2026, 11, 1, 12, 0, 0, tzinfo=UTC)
PREFS = "Line one <script>alert(1)</script>\nLine two & more"


def make_client(data_dir: Path) -> TestClient:
    settings = load_settings(
        {
            "MEALPLANNER_PHOTOS": "off",
            "MEALPLANNER_DATA_DIR": str(data_dir),
            "MEALPLANNER_OWNER_LOGIN": "owner@example.com",
        }
    )
    return TestClient(
        create_app(settings, clock=lambda: NOW), base_url="http://localhost", headers=OWNER
    )


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with make_client(tmp_path) as c:
        yield c


@pytest.fixture
def db(tmp_path: Path, client: TestClient) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(tmp_path / DB_FILENAME)
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


def form(**over: object) -> dict[str, object]:
    data: dict[str, object] = {
        "servings": "4",
        "max_cook_minutes": "50",
        "skill": "beginner",
        "repeat_after_weeks": "3",
        "preferences": PREFS,
        "exclusions": ["milk", "pork"],
    }
    data.update(over)
    return data


def version_count(db: sqlite3.Connection) -> int:
    return int(db.execute("SELECT COUNT(*) FROM profile_versions").fetchone()[0])


def test_profile_page_without_profile(client: TestClient) -> None:
    r = client.get("/profile")
    assert r.status_code == 200
    assert "You have not set up your profile yet" in r.text
    assert 'href="/profile/edit"' in r.text


def test_edit_form_prefilled_with_defaults(client: TestClient) -> None:
    r = client.get("/profile/edit")
    assert r.status_code == 200
    assert 'name="servings"' in r.text
    assert f'value="{DEFAULT_PROFILE.servings}"' in r.text
    boxes = re.findall(r'<input[^>]*name="exclusions"[^>]*>', r.text)
    assert len(boxes) == len(ExclusionTerm)
    for term in ExclusionTerm:
        assert any(f'value="{term.value}"' in b for b in boxes)
        assert term.label in r.text
    assert not any("checked" in b for b in boxes)


def test_edit_form_hint(client: TestClient) -> None:
    text = client.get("/profile/edit").text
    assert "not enforced" in text
    assert "vegetarian: tick meat, fish, crustacean shellfish and mollusc shellfish" in text


def test_create_profile_shown_back_unchanged(client: TestClient, db: sqlite3.Connection) -> None:
    r = client.post("/profile", data=form(), follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/profile"
    page = client.get("/profile").text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "<script" not in page
    assert "Line one &lt;script&gt;alert(1)&lt;/script&gt;\nLine two &amp; more" in page
    assert "Allergies" in page
    assert "Other things I never eat" in page
    assert "Milk" in page
    assert "Pork" in page
    assert "Version 1" in page
    assert "Saved Sun 1 Nov" in page  # the one date format; the stamp is "2026-11-01T12:00:00Z"
    assert 'href="/profile/edit"' in page
    current = get_current_profile(db, 1)
    assert current is not None
    assert current.profile == Profile(
        exclusions=frozenset({ExclusionTerm.milk, ExclusionTerm.pork}),
        servings=4,
        max_cook_minutes=50,
        skill="beginner",
        repeat_after_weeks=3,
        preferences=PREFS,
    )


def test_invalid_post_rejected_nothing_stored(client: TestClient, db: sqlite3.Connection) -> None:
    cases = [
        ({"servings": "0"}, shown(messages.PROFILE_FIELDS["servings"])),
        ({"max_cook_minutes": "-5"}, shown(messages.PROFILE_FIELDS["max_cook_minutes"])),
        ({"servings": "abc"}, shown(messages.PROFILE_FIELDS["servings"])),
        ({"repeat_after_weeks": "x"}, shown(messages.PROFILE_FIELDS["repeat_after_weeks"])),
    ]
    for over, message in cases:
        r = client.post("/profile", data=form(**over))
        assert r.status_code == 400
        assert message in r.text
        assert version_count(db) == 0
    r = client.post("/profile", data=form(servings="0"))
    assert 'value="50"' in r.text  # other submitted values kept
    assert "&lt;script&gt;" in r.text  # text kept, escaped
    ticked = re.findall(r'<input[^>]*name="exclusions"[^>]*checked[^>]*>', r.text)
    assert sorted(re.findall(r'value="(\w+)"', " ".join(ticked))) == ["milk", "pork"]
    assert "servings" in r.text.lower()
    assert "error" in r.text.lower()


def test_invalid_edit_keeps_previous_profile(client: TestClient, db: sqlite3.Connection) -> None:
    client.post("/profile", data=form())
    before = get_current_profile(db, 1)
    r = client.post("/profile", data=form(servings="0"))
    assert r.status_code == 400
    assert get_current_profile(db, 1) == before
    assert version_count(db) == 1


def test_edit_updates_current(client: TestClient, db: sqlite3.Connection) -> None:
    client.post("/profile", data=form())
    client.post("/profile", data=form(servings="6"))
    page = client.get("/profile").text
    assert "Version 2" in page
    assert re.search(r"Servings.*?6", page, re.S)
    old = get_profile_version(db, 1, 1)
    assert old is not None
    assert old.profile.servings == 4


def test_edit_form_prefilled_with_current(client: TestClient) -> None:
    client.post("/profile", data=form())
    text = client.get("/profile/edit").text
    assert 'value="4"' in text
    assert 'value="50"' in text
    assert 'value="3"' in text
    assert "&lt;script&gt;" in text
    ticked = re.findall(r'<input[^>]*name="exclusions"[^>]*checked[^>]*>', text)
    assert len(ticked) == 2
    assert re.search(r'<option[^>]*value="beginner"[^>]*selected', text) or re.search(
        r'<input[^>]*value="beginner"[^>]*checked', text
    )


def test_form_has_no_target_fields(client: TestClient) -> None:
    text = client.get("/profile/edit").text
    names = re.findall(r'<(?:input|select|textarea)[^>]*name="([^"]*)"', text)
    assert names
    for name in names:
        for word in ("calorie", "kcal", "protein", "carb", "fat", "macro", "target"):
            assert word not in name.lower()


def test_restart_keeps_profile(tmp_path: Path) -> None:
    with make_client(tmp_path) as first:
        first.post("/profile", data=form())
        before = first.get("/profile").text
    with make_client(tmp_path) as second:
        assert second.get("/profile").text == before


def test_offline_flow(client: TestClient) -> None:
    # The autouse guard blocks the network and removes ANTHROPIC_API_KEY for every test.
    assert client.get("/profile").status_code == 200
    assert client.get("/profile/edit").status_code == 200
    assert client.post("/profile", data=form()).status_code == 200  # follows the redirect
    assert client.post("/profile", data=form(servings="2")).status_code == 200


def test_cross_site_post_refused(client: TestClient, db: sqlite3.Connection) -> None:
    r = client.post("/profile", data=form(), headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403
    assert version_count(db) == 0


def test_no_identity_403(tmp_path: Path) -> None:
    settings = load_settings(
        {
            "MEALPLANNER_PHOTOS": "off",
            "MEALPLANNER_DATA_DIR": str(tmp_path),
            "MEALPLANNER_OWNER_LOGIN": "owner@example.com",
        }
    )
    with TestClient(create_app(settings), base_url="http://localhost") as c:
        assert c.get("/profile").status_code == 403
        assert c.get("/profile/edit").status_code == 403
        assert (
            c.post("/profile", data=form(), headers={"Sec-Fetch-Site": "same-origin"}).status_code
            == 403
        )


@pytest.mark.parametrize("path", ["/profile", "/profile/edit"])
def test_pages_mobile_baseline(client: TestClient, path: str) -> None:
    text = client.get(path).text
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in text
    assert not re.search(r"https?://", text)
    assert "<script" not in text


def test_edit_inputs_are_mobile_friendly(client: TestClient) -> None:
    text = client.get("/profile/edit").text
    for name in ("servings", "max_cook_minutes", "repeat_after_weeks"):
        tag = re.search(rf'<input[^>]*name="{name}"[^>]*>', text)
        assert tag is not None
        for attr in ('type="number"', "min=", "max=", 'step="1"', 'inputmode="numeric"'):
            assert attr in tag.group(0)
        assert re.search(rf'<label[^>]*for="{name}"', text)


def test_home_links_to_profile(client: TestClient) -> None:
    assert 'href="/profile"' in client.get("/").text


# --- restyled forms and errors (#243, #234 AC-1) -------------------------------------------


def test_profile_edit_error_state(client: TestClient, db: sqlite3.Connection) -> None:
    r = client.post("/profile", data=form(servings="0"))
    assert r.status_code == 400
    text = r.text
    summary = re.search(r'<div class="card error-summary" role="alert">(.*?)</div>', text, re.S)
    assert summary, "the error summary is a .card with role=alert"
    assert shown(messages.PROFILE_FORM_SUMMARY) in summary[1]
    # The summary repeats the field's problem as a link to the field.
    link = re.search(r'<a href="#servings">([^<]*)</a>', summary[1])
    assert link
    assert link[1] == str(escape(messages.PROFILE_FIELDS["servings"].text))
    # The field error sits right under its field, inside the same .field block.
    field = re.search(r'<div class="field">\s*<label for="servings">.*?</div>', text, re.S)
    assert field
    assert '<p class="problem" id="servings-error">' in field[0]
    assert shown(messages.PROFILE_FIELDS["servings"]) in field[0]
    assert field[0].index("<input") < field[0].index('class="problem"')
    assert 'aria-describedby="servings-error"' in field[0]
    assert 'aria-invalid="true"' in field[0]
    # The other typed values and ticked boxes are kept.
    assert 'value="50"' in text
    assert "&lt;script&gt;" in text
    ticked = re.findall(r'<input[^>]*name="exclusions"[^>]*checked[^>]*>', text)
    assert sorted(re.findall(r'value="(\w+)"', " ".join(ticked))) == ["milk", "pork"]
    assert version_count(db) == 0


def test_edit_form_shows_its_own_messages_not_the_browsers(client: TestClient) -> None:
    """Without novalidate a phone browser blocks 0 servings with its own tooltip and the
    page's error summary and field message are never seen (#243 flow profile-errors)."""
    text = client.get("/profile/edit").text
    assert re.search(r'<form method="post" action="/profile" novalidate>', text)


def test_valid_edit_form_has_no_error_markup(client: TestClient) -> None:
    text = client.get("/profile/edit").text
    assert "error-summary" not in text
    assert "aria-invalid" not in text


def test_edit_fieldsets_are_cards_and_boxes_are_rows(client: TestClient) -> None:
    text = client.get("/profile/edit").text
    assert re.findall(r"<fieldset[^>]*>", text) == ['<fieldset class="card">'] * 2
    rows = re.findall(r'<div class="row choice">\s*<input type="checkbox"[^>]*>', text)
    assert len(rows) == len(ExclusionTerm)
    for term in ExclusionTerm:
        assert f'id="excl-{term.value}" name="exclusions" value="{term.value}"' in text


def test_all_exclusions_ticked_keep_every_box_checked(client: TestClient) -> None:
    every = [t.value for t in ExclusionTerm]
    client.post("/profile", data=form(exclusions=every))
    boxes = re.findall(r'<input[^>]*name="exclusions"[^>]*>', client.get("/profile/edit").text)
    assert len(boxes) == len(every)
    assert all("checked" in b for b in boxes)


def links_of(html: str) -> dict[str, str]:
    """Visible link text -> class attribute, outside the tab bar."""
    body = re.sub(r'<nav class="tabbar".*?</nav>', "", html, flags=re.S)
    found: dict[str, str] = {}
    for tag, inner in re.findall(r"<a ([^>]*)>(.*?)</a>", body, re.S):
        cls = re.search(r'class="([^"]*)"', tag)
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", inner)).strip()
        found[text] = cls[1] if cls else ""
    return found


def test_profile_links_are_buttons_or_rows(client: TestClient) -> None:
    assert links_of(client.get("/profile").text) == {
        "Create your profile": "button primary",
        "History": "button tonal",
        "What the planner learned": "button text",
    }
    client.post("/profile", data=form())
    client.post("/profile", data=form(servings="5"))
    pages = {
        "/profile": ["Edit", "History", "What the planner learned"],
        "/profile/edit": ["Cancel"],
        "/profile/history": ["Version 2", "Version 1", "Back to your profile"],
        "/profile/history/1": ["Back to history", "Your profile"],
    }
    for path, names in pages.items():
        found = links_of(client.get(path).text)
        assert list(found) == names, path
        for name, cls in found.items():
            assert {"button", "row"} & set(cls.split()), (path, name, cls)


def test_the_learned_row_shows_how_many_things_were_learned(client: TestClient) -> None:
    body = client.get("/profile").text
    assert re.search(r"What the planner learned</a>\s*<span>0 things</span>", body)
