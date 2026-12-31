"""The slate page: generate the week's options and browse them (ADR 0019).

Everything shown comes from ``load_slate_view``, which rebuilds each option through the
domain checks, so nutrition is computed in code and nothing invalid is rendered.
"""

import json
import logging
import re
import sqlite3
from collections.abc import Mapping
from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response

from mealplanner.llm.client import LLMClient
from mealplanner.llm.errors import LLMConfigError, LLMOutputError, LLMUnavailableError
from mealplanner.nutrition.catalog import Catalog
from mealplanner.nutrition.compute import Nutrition
from mealplanner.photos.fetch import attach_photos
from mealplanner.photos.prune import prune_unpicked_photos
from mealplanner.photos.source import PhotoSource
from mealplanner.photos.store import photo_sizes
from mealplanner.planning.errors import (
    OptionNotFoundError,
    OptionPickedError,
    OptionUnavailableError,
    ProfileRequiredError,
    SelectionLimitError,
    SelectionLockedError,
    SelectionNotConfirmedError,
    SlateExistsError,
    SlateGenerationError,
    SlateNotFoundError,
    UnavailablePickError,
)
from mealplanner.planning.generate import MAX_COUNT, MIN_COUNT, generate_slate
from mealplanner.planning.models import MealOption, MealType, SelectionView, UnavailableOption
from mealplanner.planning.reroll import reroll_option
from mealplanner.planning.selection import (
    MAX_LIMIT,
    MIN_LIMIT,
    confirm_selection,
    load_selection_view,
    pick_option,
    reopen_selection,
    set_pick_limits,
    unpick_option,
)
from mealplanner.planning.week import week_start_for
from mealplanner.profile.store import get_current_profile
from mealplanner.web import messages
from mealplanner.web.auth import current_user_id
from mealplanner.web.deps import get_catalog, get_db, get_llm_client, get_now, get_photo_source
from mealplanner.web.messages import Problem
from mealplanner.web.routes import templates

router = APIRouter()
logger = logging.getLogger(__name__)

UserId = Annotated[int, Depends(current_user_id)]
Conn = Annotated[sqlite3.Connection, Depends(get_db)]
Now = Annotated[datetime, Depends(get_now)]
Llm = Annotated[LLMClient, Depends(get_llm_client)]
CatalogDep = Annotated[Catalog, Depends(get_catalog)]
Photos = Annotated[PhotoSource | None, Depends(get_photo_source)]

TILE_COUNT = 6  # the plate tile has six colour classes, tile-0 to tile-5
DEFAULT_COUNT = "8"
_WHOLE_NUMBER = re.compile(r"[0-9]{1,6}")


def _today(now: datetime) -> date:
    return now.astimezone().date()


def _parse_count(raw: object) -> int | None:
    # ASCII digits only, so "2.5", "1e1", "-1", blanks and non-ASCII digits are all refused.
    if not isinstance(raw, str) or not _WHOLE_NUMBER.fullmatch(raw):
        return None
    value = int(raw)
    return value if MIN_COUNT <= value <= MAX_COUNT else None


def _nutrition(n: Nutrition) -> dict[str, Any]:
    """The computed, unrounded values. The templates show them through ``calories`` and
    ``grams`` (web/format.py), so nothing here rounds."""
    return {"kcal": n.kcal, "protein": n.protein_g, "carbs": n.carbs_g, "fat": n.fat_g}


def media_of(card: Mapping[str, Any]) -> dict[str, Any]:
    """What ``_card_media.html`` draws for an option: its photo when it has one, else the tile."""
    photo = (
        {"width": card["photo_width"], "height": card["photo_height"]} if card["photo"] else None
    )
    return {"id": card["id"], "tile": card["tile"], "name": card["name"], "photo": photo}


def _view_photos(
    conn: sqlite3.Connection, user_id: int, view: SelectionView
) -> dict[int, tuple[int, int]]:
    """The stored photos (width, height) of the user's options in ``view``, in one query."""
    ids = [
        item.slot.option_id
        for group in view.items.values()
        for item in group
        if item.slot.option_id is not None
    ]
    return photo_sizes(conn, user_id, ids)


def _cards(
    view: SelectionView,
    catalog: Catalog,
    meal_type: MealType,
    photos: Mapping[int, tuple[int, int]],
) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    full = view.pick_counts[meal_type] >= view.limit(meal_type)
    for item in view.items[meal_type]:
        slot = item.slot
        if isinstance(slot, UnavailableOption):
            cards.append(
                {
                    "available": False,
                    "id": slot.option_id,
                    "reason": slot.reason,
                    "picked": item.picked,
                }
            )
            continue
        assert isinstance(slot, MealOption)
        assert slot.option_id is not None  # a stored option always has its id
        card: dict[str, Any] = {
            "available": True,
            "picked": item.picked,
            "full": full,
            "id": slot.option_id,
            "tile": slot.option_id % TILE_COUNT,
            "photo": slot.option_id in photos,
            "photo_width": photos[slot.option_id][0] if slot.option_id in photos else 0,
            "photo_height": photos[slot.option_id][1] if slot.option_id in photos else 0,
            "name": slot.draft.name,
            "description": slot.draft.description,
            "cook_minutes": slot.draft.cook_minutes,
            "tags": slot.draft.tags,
            "servings": slot.servings,
            "ingredients": [
                {
                    "quantity": i.quantity,
                    "unit": i.unit.value,
                    "name": catalog.get(i.ingredient_id).name,
                }
                for i in slot.draft.ingredients
            ],
            "nutrition": _nutrition(slot.nutrition),
        }
        card["media"] = media_of(card)
        cards.append(card)
    return cards


def _servings(conn: sqlite3.Connection, user_id: int) -> int:
    profile = get_current_profile(conn, user_id)
    assert profile is not None  # only called once a profile is known to exist
    return profile.profile.servings


def _refused_section(view: SelectionView, values: tuple[str, str]) -> MealType | None:
    """The section whose posted limit is below its picks, so its header shows the message."""
    for meal_type, raw in zip((MealType.lunch, MealType.dinner), values, strict=True):
        limit = _parse_limit(raw)
        if limit is not None and limit < view.pick_counts[meal_type]:
            return meal_type
    return None


def _render(
    request: Request,
    conn: sqlite3.Connection,
    catalog: Catalog,
    user_id: int,
    now: datetime,
    *,
    status_code: int = 200,
    error: Problem | None = None,
    reasons: list[str] | None = None,
    profile_link: bool = False,
    counts: tuple[str, str] = (DEFAULT_COUNT, DEFAULT_COUNT),
    limits: tuple[str, str] | None = None,
    limit_problem: tuple[MealType, Problem] | None = None,
    card_problem: tuple[int, Problem] | None = None,
) -> HTMLResponse:
    """``error`` shows at the top (or in the generate form); ``card_problem`` inside the card
    whose Replace failed; ``limit_problem`` in the header of the section whose limit failed."""
    week_start = week_start_for(_today(now))
    context: dict[str, Any] = {
        "week_start": week_start,
        "error": error,
        "reasons": reasons or [],
        "profile_link": profile_link,
        "lunch_count": counts[0],
        "dinner_count": counts[1],
        "min_count": MIN_COUNT,
        "max_count": MAX_COUNT,
        "has_profile": get_current_profile(conn, user_id) is not None,
        "sections": [],
        "min_limit": MIN_LIMIT,
        "max_limit": MAX_LIMIT,
        "no_fit_problem": messages.PLANNED_MEAL_NO_LONGER_FITS,
        "confirm_blocked": messages.CONFIRM_BLOCKED,
    }
    view = (
        load_selection_view(conn, catalog, user_id, week_start) if context["has_profile"] else None
    )
    context["confirmed"] = view is not None and view.confirmed
    context["has_unavailable_pick"] = False
    if view is not None:
        context["has_unavailable_pick"] = any(
            item.picked and isinstance(item.slot, UnavailableOption)
            for group in view.items.values()
            for item in group
        )
        context["confirmed_unavailable"] = bool(view.confirmed_unavailable)
        values = limits or (str(view.lunch_limit), str(view.dinner_limit))
        context["servings"] = _servings(conn, user_id)
        sections: list[dict[str, Any]] = []
        photos = _view_photos(conn, user_id, view)
        for index, (meal_type, heading, noun) in enumerate(
            (
                (MealType.lunch, "Lunches", "lunches"),
                (MealType.dinner, "Dinners", "dinners"),
            )
        ):
            other_type = MealType.dinner if meal_type is MealType.lunch else MealType.lunch
            section_cards = _cards(view, catalog, meal_type, photos)
            if view.confirmed:
                # A confirmed week lists only the chosen meals.
                section_cards = [c for c in section_cards if c["picked"]]
            for card in section_cards:
                card["problem"] = (
                    card_problem[1] if card_problem and card_problem[0] == card["id"] else None
                )
            sections.append(
                {
                    "heading": heading,
                    "noun": noun,
                    "cards": section_cards,
                    "picked": view.pick_counts[meal_type],
                    "limit": view.limit(meal_type),
                    # The section's own limit, and the other section's carried in a hidden field.
                    "limit_field": f"{meal_type.value}_limit",
                    "limit_value": values[index],
                    "other_field": f"{other_type.value}_limit",
                    "other_value": values[1 - index],
                    "limit_problem": (
                        limit_problem[1]
                        if limit_problem and limit_problem[0] == meal_type
                        else None
                    ),
                }
            )
        context["sections"] = sections
        # Show recipe is on an open week's available cards only.
        context["has_recipe_buttons"] = not view.confirmed and any(
            c["available"] for s in sections for c in s["cards"]
        )
        context["summary"] = {
            "count": view.summary.count,
            "total": _nutrition(view.summary.total),
            "average": _nutrition(view.summary.average),
        }
    context["has_slate"] = view is not None
    return templates.TemplateResponse(request, "plan.html", context, status_code=status_code)


@router.get("/plan", response_class=HTMLResponse)
async def view_plan(
    request: Request, user_id: UserId, conn: Conn, catalog: CatalogDep, now: Now
) -> HTMLResponse:
    return _render(request, conn, catalog, user_id, now)


@router.post("/plan/generate", response_model=None)
async def generate_plan(
    request: Request,
    user_id: UserId,
    conn: Conn,
    catalog: CatalogDep,
    llm: Llm,
    now: Now,
    photos: Photos,
) -> Response:
    posted = await request.form()
    raw_lunch = posted.get("lunch_count")
    raw_dinner = posted.get("dinner_count")
    lunch = _parse_count(raw_lunch)
    dinner = _parse_count(raw_dinner)
    if lunch is None or dinner is None:
        shown = (
            raw_lunch if isinstance(raw_lunch, str) else DEFAULT_COUNT,
            raw_dinner if isinstance(raw_dinner, str) else DEFAULT_COUNT,
        )
        return _render(
            request,
            conn,
            catalog,
            user_id,
            now,
            status_code=400,
            error=messages.bad_count(MIN_COUNT, MAX_COUNT),
            counts=(shown[0][:6], shown[1][:6]),
        )

    def fail(status: int, problem: Problem, **extra: Any) -> HTMLResponse:
        return _render(
            request,
            conn,
            catalog,
            user_id,
            now,
            status_code=status,
            error=problem,
            counts=(str(lunch), str(dinner)),
            **extra,
        )

    # Housekeeping before the new week's photos: unpicked photos of finished weeks go (ADR 0033).
    prune_unpicked_photos(conn, request.app.state.settings.data_dir, user_id, today=_today(now))
    try:
        view = generate_slate(
            conn,
            llm,
            catalog,
            user_id,
            week_start=week_start_for(_today(now)),
            now=now,
            lunch_count=lunch,
            dinner_count=dinner,
        )
    except SlateExistsError:
        pass
    except _HANDLED as e:
        status, problem, extra = _failure("slate generation", e, "find meals", "Find meals")
        return fail(status, problem, **extra)
    else:
        if photos is not None:
            named = [
                (slot.option_id, slot.draft.name)
                for meal_type in (MealType.lunch, MealType.dinner)
                for slot in view.options[meal_type]
                if isinstance(slot, MealOption) and slot.option_id is not None
            ]
            data_dir = request.app.state.settings.data_dir
            attach_photos(conn, photos, data_dir, user_id, named, now=now)
    return RedirectResponse("/plan", status_code=303)


_HANDLED = (
    ProfileRequiredError,
    SlateGenerationError,
    LLMOutputError,
    LLMConfigError,
    LLMUnavailableError,
)


def _failure(
    what: str, e: Exception, action: str = "find meals", again: str = "Find meals"
) -> tuple[int, Problem, dict[str, Any]]:
    """Status, problem and extra render arguments for an error shared by generate and reroll.

    ``action`` is what the user was doing ("find meals") and ``again`` the button to tap.
    The words come from ``messages.py``; no model text is ever shown, only logged.
    """
    if isinstance(e, ProfileRequiredError):
        return 409, messages.NO_PROFILE, {"profile_link": True}
    if isinstance(e, SlateGenerationError):
        # Reasons only: they come from the code checks, and no dish name is shown.
        reasons = list(dict.fromkeys(r.reason for r in e.rejections))
        logger.warning("%s failed: rejected options (%s)", what, "; ".join(reasons))
        return 502, messages.too_few_meals(again), {"reasons": reasons}
    if isinstance(e, LLMOutputError):
        # No message: it could carry model text.
        logger.warning("%s failed: LLMOutputError (invalid model output)", what)
        return 502, messages.model_unusable(action, again), {}
    if isinstance(e, LLMConfigError):
        logger.warning("%s failed: LLMConfigError: %s", what, e)
        return 503, messages.model_unreachable(action, again), {}
    logger.warning("%s failed: %s: %s", what, type(e).__name__, e)
    return 503, messages.model_unavailable(action, again), {}


@router.post("/plan/options/{option_id}/reroll", response_model=None)
async def reroll_plan_option(
    option_id: int,
    request: Request,
    user_id: UserId,
    conn: Conn,
    catalog: CatalogDep,
    llm: Llm,
    now: Now,
    photos: Photos,
) -> Response:
    try:
        reroll_option(conn, llm, catalog, user_id, option_id, now=now)
    except OptionNotFoundError:
        return PlainTextResponse("Option not found.", status_code=404)
    except OptionPickedError:
        return _render(
            request,
            conn,
            catalog,
            user_id,
            now,
            status_code=409,
            card_problem=(option_id, messages.PICKED_CANT_REPLACE),
        )
    except SelectionLockedError:
        return _render(
            request,
            conn,
            catalog,
            user_id,
            now,
            status_code=409,
            error=messages.WEEK_CONFIRMED,
        )
    except _HANDLED as e:
        status, problem, extra = _failure("option replacement", e, "replace this meal", "Replace")
        beside = (
            {"error": problem}
            if isinstance(e, ProfileRequiredError)
            else {"card_problem": (option_id, problem)}
        )
        return _render(request, conn, catalog, user_id, now, status_code=status, **beside, **extra)
    new_id = _replacement_id(conn, user_id, option_id)
    if photos is not None:
        name = _option_name(conn, user_id, new_id)
        if name is not None:
            data_dir = request.app.state.settings.data_dir
            attach_photos(conn, photos, data_dir, user_id, [(new_id, name)], now=now)
    return RedirectResponse(f"/plan#option-{new_id}", status_code=303)


def _replacement_id(conn: sqlite3.Connection, user_id: int, option_id: int) -> int:
    row = conn.execute(
        "SELECT replaced_by FROM slate_options WHERE id = ? AND user_id = ?",
        (option_id, user_id),
    ).fetchone()
    return int(row["replaced_by"])


def _option_name(conn: sqlite3.Connection, user_id: int, option_id: int) -> str | None:
    row = conn.execute(
        "SELECT data FROM slate_options WHERE id = ? AND user_id = ?", (option_id, user_id)
    ).fetchone()
    if row is None:
        return None
    try:
        name = json.loads(row["data"])["name"]
    except (ValueError, KeyError, TypeError):
        return None
    return name if isinstance(name, str) else None


NOT_FOUND = PlainTextResponse("Option not found.", status_code=404)


@router.post("/plan/options/{option_id}/pick", response_model=None)
async def pick_plan_option(
    option_id: int, request: Request, user_id: UserId, conn: Conn, catalog: CatalogDep, now: Now
) -> Response:
    try:
        pick_option(conn, catalog, user_id, option_id, now=now)
    except OptionNotFoundError:
        return NOT_FOUND
    except OptionUnavailableError:
        return _render(
            request,
            conn,
            catalog,
            user_id,
            now,
            status_code=409,
            card_problem=(option_id, messages.PICK_NO_LONGER_FITS),
        )
    except SelectionLimitError:
        return _render(
            request,
            conn,
            catalog,
            user_id,
            now,
            status_code=409,
            card_problem=(option_id, messages.LIST_FULL),
        )
    except SelectionLockedError:
        return _render(
            request, conn, catalog, user_id, now, status_code=409, error=messages.WEEK_CONFIRMED
        )
    except ProfileRequiredError as e:
        status, problem, extra = _failure("pick", e)
        return _render(
            request, conn, catalog, user_id, now, status_code=status, error=problem, **extra
        )
    return RedirectResponse(f"/plan#option-{option_id}", status_code=303)


@router.post("/plan/options/{option_id}/unpick", response_model=None)
async def unpick_plan_option(
    option_id: int, request: Request, user_id: UserId, conn: Conn, catalog: CatalogDep, now: Now
) -> Response:
    try:
        unpick_option(conn, user_id, option_id, now=now)
    except OptionNotFoundError:
        return NOT_FOUND
    except SelectionLockedError:
        return _render(
            request, conn, catalog, user_id, now, status_code=409, error=messages.WEEK_CONFIRMED
        )
    return RedirectResponse(f"/plan#option-{option_id}", status_code=303)


def _parse_limit(raw: object) -> int | None:
    if not isinstance(raw, str) or not _WHOLE_NUMBER.fullmatch(raw):
        return None
    value = int(raw)
    return value if MIN_LIMIT <= value <= MAX_LIMIT else None


@router.post("/plan/limits", response_model=None)
async def set_plan_limits(
    request: Request, user_id: UserId, conn: Conn, catalog: CatalogDep, now: Now
) -> Response:
    posted = await request.form()
    raw_lunch = posted.get("lunch_limit")
    raw_dinner = posted.get("dinner_limit")
    lunch = _parse_limit(raw_lunch)
    dinner = _parse_limit(raw_dinner)
    shown = (
        raw_lunch[:6] if isinstance(raw_lunch, str) else "",
        raw_dinner[:6] if isinstance(raw_dinner, str) else "",
    )
    if lunch is None or dinner is None:
        # Beside the header whose box holds the bad number (ADR 0035 Decision 11).
        section = MealType.lunch if lunch is None else MealType.dinner
        return _render(
            request,
            conn,
            catalog,
            user_id,
            now,
            status_code=400,
            limit_problem=(section, messages.bad_limit(MIN_LIMIT, MAX_LIMIT)),
            limits=shown,
        )
    week = week_start_for(_today(now))
    before = load_selection_view(conn, catalog, user_id, week)
    try:
        set_pick_limits(conn, user_id, week, lunch, dinner, now=now)
    except SlateNotFoundError:
        return PlainTextResponse("No options for this week.", status_code=404)
    except SelectionLockedError:
        return _render(
            request,
            conn,
            catalog,
            user_id,
            now,
            status_code=409,
            error=messages.WEEK_CONFIRMED,
            limits=shown,
        )
    except SelectionLimitError:
        # Beside the header whose limit was refused (ADR 0035 Decision 11).
        assert before is not None  # set_pick_limits found a slate, so the view exists
        refused = _refused_section(before, shown) or MealType.lunch
        problem = messages.limit_below_picks(
            "lunches" if refused is MealType.lunch else "dinners", before.pick_counts[refused]
        )
        return _render(
            request,
            conn,
            catalog,
            user_id,
            now,
            status_code=409,
            limit_problem=(refused, problem),
            limits=shown,
        )
    return RedirectResponse(_limits_landing(before, lunch, dinner), status_code=303)


def _limits_landing(before: SelectionView | None, lunch: int, dinner: int) -> str:
    """Back to the header of the one limit that changed. Both forms post both limits, so the
    route tells them apart by what changed; if both or neither did, it lands on the page."""
    if before is None:
        return "/plan"
    lunch_changed = lunch != before.lunch_limit
    dinner_changed = dinner != before.dinner_limit
    if lunch_changed and not dinner_changed:
        return "/plan#lunches"
    if dinner_changed and not lunch_changed:
        return "/plan#dinners"
    return "/plan"


@router.post("/plan/confirm", response_model=None)
async def confirm_plan(
    request: Request, user_id: UserId, conn: Conn, catalog: CatalogDep, now: Now
) -> Response:
    try:
        confirm_selection(conn, catalog, user_id, week_start_for(_today(now)), now=now)
    except SlateNotFoundError:
        return PlainTextResponse("No options for this week.", status_code=404)
    except SelectionLockedError:
        return _render(
            request, conn, catalog, user_id, now, status_code=409, error=messages.WEEK_CONFIRMED
        )
    except UnavailablePickError:
        return _render(
            request, conn, catalog, user_id, now, status_code=409, error=messages.CONFIRM_BLOCKED
        )
    except ProfileRequiredError as e:
        status, problem, extra = _failure("confirmation", e)
        return _render(
            request, conn, catalog, user_id, now, status_code=status, error=problem, **extra
        )
    return RedirectResponse("/plan", status_code=303)


@router.post("/plan/reopen", response_model=None)
async def reopen_plan(
    request: Request, user_id: UserId, conn: Conn, catalog: CatalogDep, now: Now
) -> Response:
    try:
        reopen_selection(conn, user_id, week_start_for(_today(now)), now=now)
    except SelectionNotConfirmedError:
        return _render(
            request, conn, catalog, user_id, now, status_code=409, error=messages.WEEK_NOT_CONFIRMED
        )
    return RedirectResponse("/plan", status_code=303)
