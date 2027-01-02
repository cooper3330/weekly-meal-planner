"""Build the demo app: migrations, scenario seed data, demo client, fixed clock."""

import json
import sqlite3
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from pydantic import ValidationError

from mealplanner.app import DB_FILENAME, MIGRATIONS_DIR, create_app
from mealplanner.config import Settings
from mealplanner.db import apply_migrations, connect
from mealplanner.demo import DEMO_OWNER, FIXED_NOW, DemoError
from mealplanner.demo.client import DemoLLMClient
from mealplanner.demo.photos import DemoPhotoSource
from mealplanner.learning.feedback import save_feedback
from mealplanner.llm.errors import LLMUnavailableError
from mealplanner.nutrition.catalog import Catalog, load_catalog
from mealplanner.photos.fetch import attach_photos
from mealplanner.planning.generate import generate_slate
from mealplanner.planning.models import MealOption, MealType, Rejection
from mealplanner.planning.selection import confirm_selection, get_confirmed_plan, pick_option
from mealplanner.planning.store import get_slate
from mealplanner.planning.week import week_start_for
from mealplanner.profile.models import Profile
from mealplanner.profile.store import save_profile
from mealplanner.recipes.checks import check_recipe
from mealplanner.recipes.schema import RecipeDraft, recipe_draft_model
from mealplanner.recipes.store import save_recipe

SCENARIOS_DIR = Path(__file__).parent / "scenarios"
DEMO_USER_ID = 1  # the single user (ADR 0002); the app stores the owner login on this row
LOOPBACK = "127.0.0.1"


def scenario_names() -> list[str]:
    return sorted(p.stem for p in SCENARIOS_DIR.glob("*.json"))


def load_scenario(name: str) -> dict[str, Any]:
    path = SCENARIOS_DIR / f"{name}.json"
    if not name.isidentifier() or not path.is_file():
        raise DemoError(f"Unknown scenario {name!r}; available: {', '.join(scenario_names())}")
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


class _WeekClient:
    """Answers the slate's batch calls from the scenario: lunches first, then dinners."""

    def __init__(self, week: dict[str, Any]) -> None:
        self._batches = [week["lunches"], week["dinners"]]

    def generate(
        self, *, system: str, messages: list[Any], output: type[Any], max_tokens: int
    ) -> Any:
        return output.model_validate({"options": self._batches.pop(0)})


def _seed_week(
    conn: sqlite3.Connection,
    catalog: Catalog,
    week: dict[str, Any],
    data_dir: Path,
    *,
    week_start: date | None = None,
    now: datetime = FIXED_NOW,
) -> None:
    """Generate, pick and (unless ``confirm`` is false) confirm a week.

    By default the week of ``FIXED_NOW``; a past week passes its own Monday and an earlier
    ``now``, so its rows read as made back then.
    """
    if week_start is None:
        week_start = week_start_for(FIXED_NOW.date())
    if get_slate(conn, DEMO_USER_ID, week_start) is not None:
        return  # already seeded
    view = generate_slate(
        conn,
        _WeekClient(week),
        catalog,
        DEMO_USER_ID,
        week_start=week_start,
        now=now,
        lunch_count=len(week["lunches"]),
        dinner_count=len(week["dinners"]),
    )
    ids = {
        slot.draft.name: slot.option_id
        for meal_type in MealType
        for slot in view.options[meal_type]
        if isinstance(slot, MealOption) and slot.option_id is not None
    }
    for name in week["picks"]:
        if name not in ids:
            raise DemoError(f"Scenario picks {name!r}, which is not one of its options")
        pick_option(conn, catalog, DEMO_USER_ID, ids[name], now=now)
    if week.get("confirm", True):  # "confirm": false leaves the week open, with its picks
        confirm_selection(conn, catalog, DEMO_USER_ID, week_start, now=now)
    if week.get("photos", False):  # "photos": true gives every option a demo photo
        named = [(option_id, name) for name, option_id in ids.items()]
        attach_photos(conn, DemoPhotoSource(), data_dir, DEMO_USER_ID, named, now=now)


def _seed_recipes(
    conn: sqlite3.Connection, catalog: Catalog, profile: Profile, recipes: dict[str, Any]
) -> None:
    """Store the steps of each named dish of the confirmed week, as the recipe service does.

    ``recipes`` maps a dish name to its ``RecipeDraft``. Each draft is validated against that
    meal's own draft model (its ingredient ids, every one used, no amounts) and passes
    ``check_recipe`` before ``save_recipe`` stores it, so a seeded recipe is one the app would
    have accepted. ``save_recipe`` replaces the one row, so seeding twice adds nothing.
    """
    week_start = week_start_for(FIXED_NOW.date())
    plan = get_confirmed_plan(conn, catalog, DEMO_USER_ID, week_start)
    if plan is None:
        raise DemoError("Scenario has recipes, but its week is not confirmed")
    meals = {meal.draft.name: meal for meal in plan.meals}
    for dish, raw in recipes.items():
        meal = meals.get(dish)
        if meal is None or meal.option_id is None:
            raise DemoError(f"Scenario has a recipe for {dish!r}, which is not a planned meal")
        try:
            draft = recipe_draft_model(meal, catalog=catalog).model_validate(raw)
        except ValidationError as error:
            raise DemoError(
                f"Recipe for {dish!r} is not valid: {error.errors()[0]['msg']}"
            ) from error
        checked = check_recipe(draft, meal=meal, catalog=catalog, exclusions=profile.exclusions)
        if isinstance(checked, Rejection):
            raise DemoError(f"Recipe for {dish!r} fails the checks: {checked.reason}")
        stored = RecipeDraft.model_validate(draft.model_dump())
        save_recipe(conn, DEMO_USER_ID, meal.option_id, stored, now=FIXED_NOW)


class _NoteClient:
    """Answers a note summary with the scenario's tags, or is unreachable when it has none."""

    def __init__(self, tags: list[dict[str, Any]] | None) -> None:
        self._tags = tags

    def generate(
        self, *, system: str, messages: list[Any], output: type[Any], max_tokens: int
    ) -> Any:
        if self._tags is None:
            raise LLMUnavailableError("Demo: this note is seeded as not summarized")
        return output.model_validate({"tags": self._tags})


def _seed_feedback(
    conn: sqlite3.Connection, catalog: Catalog, feedback: list[dict[str, Any]]
) -> None:
    """Rate meals of confirmed weeks through ``save_feedback``, as the week page does.

    Each entry names a week, a planned meal, a rating and a note. Its ``tags`` are the canned
    summary; ``null`` makes the model unreachable, so the note is stored as not summarized.
    """
    for entry in feedback:
        monday = date.fromisoformat(entry["week_start"])
        plan = get_confirmed_plan(conn, catalog, DEMO_USER_ID, monday)
        meals = {m.draft.name: m for m in plan.meals} if plan else {}
        meal = meals.get(entry["meal"])
        if meal is None or meal.option_id is None:
            raise DemoError(f"Scenario rates {entry['meal']!r}, which is not a planned meal")
        save_feedback(
            conn,
            _NoteClient(entry["tags"]),
            DEMO_USER_ID,
            monday,
            meal.option_id,
            entry["rating"],
            entry.get("note"),
            now=FIXED_NOW,
        )


def seed_scenario(db_path: Path, name: str) -> None:
    """Seed ``name`` through the feature packages' own functions. Safe to run twice."""
    scenario = load_scenario(name)
    profile = scenario.get("profile")
    if profile is None:
        return
    conn = connect(db_path)
    try:
        parsed = Profile.model_validate(profile)
        save_profile(conn, DEMO_USER_ID, parsed, now=FIXED_NOW)
        week = scenario.get("week")
        catalog = load_catalog()
        # Past weeks go first, each as of its own Monday: the current week's "don't repeat" rule
        # reads them, so a scenario's past meals must differ from the current week's.
        for past in scenario.get("past_weeks", []):
            monday = date.fromisoformat(past["week_start"])
            if monday.weekday() != 0 or monday >= week_start_for(FIXED_NOW.date()):
                raise DemoError(f"A past week must start on an earlier Monday, not {monday}")
            made = datetime.combine(monday, time(12, 0), tzinfo=UTC)
            _seed_week(conn, catalog, past, db_path.parent, week_start=monday, now=made)
        if week is not None:
            _seed_week(conn, catalog, week, db_path.parent)
        recipes = scenario.get("recipes")
        if recipes:
            _seed_recipes(conn, catalog, parsed, recipes)
        feedback = scenario.get("feedback")
        if feedback:
            _seed_feedback(conn, catalog, feedback)
    finally:
        conn.close()


def seed_data_dir(data_dir: Path, scenario: str) -> None:
    """Migrate the database in ``data_dir`` and seed ``scenario``; demo and wired mode share it."""
    load_scenario(scenario)  # fail on an unknown name before touching the disk
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / DB_FILENAME
    apply_migrations(db_path, MIGRATIONS_DIR, data_dir / "backups")
    seed_scenario(db_path, scenario)


def build_demo_app(
    data_dir: Path, scenario: str, *, host: str = LOOPBACK, port: int = 8000
) -> FastAPI:
    seed_data_dir(data_dir, scenario)
    # Built directly, never from the environment: no bridge or key setting is read in demo mode.
    settings = Settings(
        host=host, port=port, data_dir=data_dir, allowed_hosts=(), owner_login=DEMO_OWNER
    )
    return create_app(
        settings,
        llm_client=DemoLLMClient(),
        clock=lambda: FIXED_NOW,
        photo_source=DemoPhotoSource(),
    )
