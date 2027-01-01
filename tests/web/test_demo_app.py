import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient

import mealplanner.app as app_module
import mealplanner.demo.__main__ as entry
import mealplanner.demo.build as build_module
from mealplanner.app import DB_FILENAME
from mealplanner.demo import DEMO_OWNER, FIXED_NOW, DemoError
from mealplanner.demo.build import build_demo_app, seed_scenario
from mealplanner.demo.client import DemoLLMClient
from mealplanner.demo.photos import DemoPhotoSource
from mealplanner.llm.fake import FakeLLMClient
from mealplanner.photos.image import prepare_photo

HEADERS = {"Tailscale-User-Login": DEMO_OWNER}


def make(data_dir: Path, scenario: str = "profile") -> TestClient:
    return TestClient(build_demo_app(data_dir, scenario), base_url="http://localhost")


@pytest.mark.parametrize("path", ["/", "/healthz", "/profile"])
def test_pages_render_with_demo_header(tmp_path: Path, path: str) -> None:
    with make(tmp_path) as client:
        assert client.get(path, headers=HEADERS).status_code == 200


@pytest.mark.parametrize("path", ["/", "/healthz", "/profile"])
def test_pages_forbidden_without_header(tmp_path: Path, path: str) -> None:
    with make(tmp_path) as client:
        assert client.get(path).status_code == 403
        other = {"Tailscale-User-Login": "someone@example.test"}
        assert client.get(path, headers=other).status_code == 403


def test_profile_scenario_shows_fixture_profile(tmp_path: Path) -> None:
    with make(tmp_path, "profile") as client:
        text = client.get("/profile", headers=HEADERS).text
    assert "You have not set up your profile yet" not in text
    assert "Peanuts" in text
    assert "Likes" in text
    assert "Dislikes" in text


def test_empty_scenario_shows_no_profile(tmp_path: Path) -> None:
    with make(tmp_path, "empty") as client:
        text = client.get("/profile", headers=HEADERS).text
    assert "You have not set up your profile yet" in text


def test_unknown_scenario_fails_clearly(tmp_path: Path) -> None:
    with pytest.raises(DemoError, match="nope.*empty.*profile"):
        build_demo_app(tmp_path, "nope")


def test_unknown_scenario_exits_from_main(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        entry.main(["--port", "8123", "--data-dir", str(tmp_path), "--scenario", "nope"])
    assert exc.value.code != 0
    assert "nope" in capsys.readouterr().err


def test_clock_is_fixed_and_aware(tmp_path: Path) -> None:
    app = build_demo_app(tmp_path, "empty")
    now = app.state.clock()
    assert now == datetime(2026, 1, 5, 12, 0, tzinfo=UTC)
    assert now.tzinfo is not None
    assert now == FIXED_NOW
    assert now.weekday() == 0


def test_app_uses_demo_client_and_owner(tmp_path: Path) -> None:
    app = build_demo_app(tmp_path, "empty")
    assert isinstance(app.state.llm_client, DemoLLMClient)
    assert app.state.settings.owner_login == "demo-owner@example.test"
    assert app.state.settings.dev_login is None
    assert app.state.settings.host == "127.0.0.1"


@pytest.mark.parametrize("env", [False, True])
def test_bridge_client_never_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: bool
) -> None:
    def boom(*_a: object, **_k: object) -> None:
        raise AssertionError("CLIBridgeLLMClient constructed in demo mode")

    monkeypatch.setattr(app_module, "CLIBridgeLLMClient", boom)
    if env:
        monkeypatch.setenv("MEALPLANNER_BRIDGE_TOKEN", "secret-token")
        monkeypatch.setenv("MEALPLANNER_BRIDGE_PORT", "9999")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "key")
    with make(tmp_path) as client:
        assert client.get("/", headers=HEADERS).status_code == 200


def test_data_dir_created_if_missing(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b"
    build_demo_app(target, "empty")
    assert target.is_dir()


def test_seeding_twice_does_not_duplicate(tmp_path: Path) -> None:
    build_demo_app(tmp_path, "profile")
    build_demo_app(tmp_path, "profile")
    seed_scenario(tmp_path / DB_FILENAME, "profile")
    conn = sqlite3.connect(tmp_path / DB_FILENAME)
    try:
        assert conn.execute("SELECT COUNT(*) FROM profile_versions").fetchone()[0] == 1
    finally:
        conn.close()


@pytest.mark.parametrize("port", ["0", "70000", "-1"])
def test_bad_port_refused(tmp_path: Path, port: str) -> None:
    with pytest.raises(SystemExit) as exc:
        entry.main(["--port", port, "--data-dir", str(tmp_path), "--scenario", "empty"])
    assert exc.value.code != 0


def test_non_loopback_host_refused(tmp_path: Path) -> None:
    argv = ["--host", "0.0.0.0", "--port", "8123", "--data-dir", str(tmp_path)]
    with pytest.raises(SystemExit) as exc:
        entry.main([*argv, "--scenario", "empty"])
    assert exc.value.code != 0


def test_main_serves_on_loopback_and_starts_lifeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: dict[str, object] = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: calls.update(kw))
    monkeypatch.setattr(entry, "start_lifeline", lambda: calls.update(lifeline=True))
    argv = ["--port", "8123", "--data-dir", str(tmp_path), "--scenario", "empty"]
    entry.main([*argv, "--lifeline-stdin"])
    assert calls == {"host": "127.0.0.1", "port": 8123, "lifeline": True}


def test_confirmed_week_scenario_shows_the_grocery_list(tmp_path: Path) -> None:
    with make(tmp_path, "confirmed_week") as client:
        page = client.get("/grocery", headers=HEADERS)
        plan = client.get("/plan", headers=HEADERS)
    assert page.status_code == 200
    assert "Grocery list" in page.text
    assert "Used in:" in page.text
    assert "Grocery list" in plan.text  # the link, on the confirmed plan


def test_confirmed_week_seeding_twice_does_not_duplicate(tmp_path: Path) -> None:
    build_demo_app(tmp_path, "confirmed_week")
    seed_scenario(tmp_path / DB_FILENAME, "confirmed_week")
    conn = sqlite3.connect(tmp_path / DB_FILENAME)
    try:
        assert conn.execute("SELECT COUNT(*) FROM slates").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM selection_confirmations").fetchone()[0] == 1
    finally:
        conn.close()


def test_open_week_scenario_has_picks_not_confirmed(tmp_path: Path) -> None:
    with make(tmp_path, "open_week") as client:
        plan = client.get("/plan", headers=HEADERS)
    assert plan.status_code == 200
    assert "This week&#39;s plan is confirmed" not in plan.text
    assert "This week's plan is confirmed" not in plan.text
    assert 'action="/plan/confirm"' in plan.text
    assert 'data-summary="count">2<' in plan.text
    hidden = '<span class="visually-hidden">'
    assert f"Pick{hidden} Tomato pasta with spinach" in plan.text
    assert f"Picked{hidden} Lemon chicken and rice" in plan.text
    assert f"Picked{hidden} Roasted salmon and broccoli" in plan.text
    assert f"Picked{hidden} Chicken and pepper stir-fry" not in plan.text


def test_open_week_seeding_twice_does_not_duplicate(tmp_path: Path) -> None:
    build_demo_app(tmp_path, "open_week")
    seed_scenario(tmp_path / DB_FILENAME, "open_week")
    conn = sqlite3.connect(tmp_path / DB_FILENAME)
    try:
        assert conn.execute("SELECT COUNT(*) FROM slates").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM selection_confirmations").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM slate_options").fetchone()[0] == 4
    finally:
        conn.close()


PLANNED_DISHES = [
    "Lemon chicken and rice",
    "Tomato pasta with spinach",
    "Roasted salmon and broccoli",
]


def test_week_with_recipes_scenario(tmp_path: Path) -> None:
    app = build_demo_app(tmp_path, "week_with_recipes")
    fake = FakeLLMClient([])  # any model call would fail, and would be recorded
    app.state.llm_client = fake
    with TestClient(app, base_url="http://localhost") as client:
        page = client.get("/recipes", headers=HEADERS)
        assert page.status_code == 200
        assert page.text.count('<article class="recipe">') == 3
        assert "Get recipes" not in page.text  # nothing is missing
        assert "Pat the chicken dry" in page.text
        assert "Boil the pasta" in page.text
        assert "Heat the oven" in page.text
        assert '<a class="button primary" href="/plan">Back to this week' in page.text
        for dish in PLANNED_DISHES:
            assert dish in page.text
    assert fake.calls == []


def test_week_with_recipes_seeding_twice_does_not_duplicate(tmp_path: Path) -> None:
    build_demo_app(tmp_path, "week_with_recipes")
    seed_scenario(tmp_path / DB_FILENAME, "week_with_recipes")
    conn = sqlite3.connect(tmp_path / DB_FILENAME)
    try:
        assert conn.execute("SELECT COUNT(*) FROM recipes").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM slates").fetchone()[0] == 1
    finally:
        conn.close()


def test_recipe_for_an_unknown_dish_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scenario = json.loads((build_module.SCENARIOS_DIR / "week_with_recipes.json").read_text())
    scenario["recipes"]["Dish that is not planned"] = scenario["recipes"].pop(
        "Lemon chicken and rice"
    )
    folder = tmp_path / "scenarios"
    folder.mkdir()
    (folder / "bad_recipes.json").write_text(json.dumps(scenario))
    monkeypatch.setattr(build_module, "SCENARIOS_DIR", folder)
    with pytest.raises(DemoError, match="Dish that is not planned"):
        build_demo_app(tmp_path / "data", "bad_recipes")


def test_recipe_that_fails_its_checks_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = json.loads((build_module.SCENARIOS_DIR / "week_with_recipes.json").read_text())
    scenario["recipes"]["Lemon chicken and rice"]["steps"][0]["text"] = "Use 200 g of rice."
    folder = tmp_path / "scenarios"
    folder.mkdir()
    (folder / "bad_recipes.json").write_text(json.dumps(scenario))
    monkeypatch.setattr(build_module, "SCENARIOS_DIR", folder)
    with pytest.raises(DemoError, match="Lemon chicken and rice"):
        build_demo_app(tmp_path / "data", "bad_recipes")


def photo_rows(data_dir: Path) -> list[int]:
    conn = sqlite3.connect(data_dir / DB_FILENAME)
    try:
        return [r[0] for r in conn.execute("SELECT slate_option_id FROM option_photos")]
    finally:
        conn.close()


def test_demo_uses_demo_photo_source(tmp_path: Path) -> None:
    app = build_demo_app(tmp_path, "profile")
    assert isinstance(app.state.photo_source, DemoPhotoSource)


def test_demo_photo_source_is_deterministic_and_offline() -> None:
    source = DemoPhotoSource()
    a, b, c = source.find("Soup"), source.find("Soup"), source.find("Stew")
    assert a is not None
    assert b is not None
    assert c is not None
    assert a.data == b.data
    assert a.data != c.data
    assert a.url == "demo:Soup"
    assert prepare_photo(a.data) is not None


def test_photos_week_scenario_has_photos(tmp_path: Path) -> None:
    build_demo_app(tmp_path, "photos_week")
    conn = sqlite3.connect(tmp_path / DB_FILENAME)
    try:
        active = [
            r[0] for r in conn.execute("SELECT id FROM slate_options WHERE replaced_at IS NULL")
        ]
    finally:
        conn.close()
    assert len(active) == 4
    assert sorted(photo_rows(tmp_path)) == sorted(active)
    for option_id in active:
        assert (tmp_path / "photos" / "1" / f"{option_id}.jpg").is_file()


def test_existing_scenarios_seed_no_photos(tmp_path: Path) -> None:
    for name in ("open_week", "confirmed_week", "week_with_recipes"):
        build_demo_app(tmp_path / name, name)
        assert photo_rows(tmp_path / name) == []
        assert not (tmp_path / name / "photos").exists()


def test_photos_week_seeding_twice_does_not_duplicate(tmp_path: Path) -> None:
    build_demo_app(tmp_path, "photos_week")
    seed_scenario(tmp_path / DB_FILENAME, "photos_week")
    assert len(photo_rows(tmp_path)) == 4


def test_confirm_false_is_honoured_and_default_is_true(tmp_path: Path) -> None:
    build_demo_app(tmp_path / "a", "confirmed_week")
    conn = sqlite3.connect(tmp_path / "a" / DB_FILENAME)
    try:
        assert conn.execute("SELECT COUNT(*) FROM selection_confirmations").fetchone()[0] == 1
    finally:
        conn.close()
    build_demo_app(tmp_path / "b", "open_week")
    conn = sqlite3.connect(tmp_path / "b" / DB_FILENAME)
    try:
        assert conn.execute("SELECT COUNT(*) FROM selection_confirmations").fetchone()[0] == 0
    finally:
        conn.close()


def test_past_week_scenario_seeds_a_confirmed_past_week_with_no_feedback(tmp_path: Path) -> None:
    with make(tmp_path, "past_week") as client:
        weeks = client.get("/weeks", headers=HEADERS).text
        past = client.get("/weeks/2025-12-29", headers=HEADERS)
        current = client.get("/weeks/2026-01-05", headers=HEADERS)
        home = client.get("/", headers=HEADERS).text
    assert "Week of Mon 29 Dec" in weeks
    assert "Week of Mon 5 Jan" in weeks
    assert weeks.index("2026-01-05") < weeks.index("2025-12-29")  # newest first
    assert past.status_code == 200
    assert "Teriyaki chicken bowl" in past.text
    assert "Lentil soup" in past.text
    assert current.status_code == 200
    assert "Lemon chicken and rice" in current.text
    assert 'aria-pressed="true"' not in past.text  # no feedback is seeded
    assert "2 weeks to rate" in home
    conn = sqlite3.connect(tmp_path / DB_FILENAME)
    try:
        assert conn.execute("SELECT COUNT(*) FROM meal_feedback").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM slates").fetchone()[0] == 2
    finally:
        conn.close()


def test_past_week_seeding_twice_does_not_duplicate(tmp_path: Path) -> None:
    build_demo_app(tmp_path, "past_week")
    seed_scenario(tmp_path / DB_FILENAME, "past_week")
    conn = sqlite3.connect(tmp_path / DB_FILENAME)
    try:
        assert conn.execute("SELECT COUNT(*) FROM slates").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM selection_confirmations").fetchone()[0] == 2
    finally:
        conn.close()


def test_a_past_week_must_be_an_earlier_monday(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = build_module.load_scenario

    def later(name: str) -> dict[str, Any]:
        data = real(name)
        data["past_weeks"][0]["week_start"] = "2026-01-12"
        return data

    monkeypatch.setattr(build_module, "load_scenario", later)
    with pytest.raises(DemoError, match="earlier Monday"):
        build_demo_app(tmp_path, "past_week")
