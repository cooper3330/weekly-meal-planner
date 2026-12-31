"""The grocery list page: derived from the confirmed plan on every request (ADR 0024).

No model call. Reading the page writes nothing; the one write is a check-off, saved per
confirmation (ADR 0032 Decision 7). Shows quantities and meal names only, never nutrition.
"""

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response

from mealplanner.grocery.checks import checked_ids, set_checked
from mealplanner.grocery.display import buy_parts, need_parts
from mealplanner.grocery.info import GroceryInfo
from mealplanner.grocery.service import (
    MealNoLongerFits,
    NoMealsPlanned,
    Ready,
    WeekOpen,
    load_grocery_page,
)
from mealplanner.nutrition.catalog import Catalog
from mealplanner.planning.errors import ProfileRequiredError
from mealplanner.planning.week import week_start_for
from mealplanner.web import messages
from mealplanner.web.auth import current_user_id
from mealplanner.web.deps import get_catalog, get_db, get_grocery_info, get_now
from mealplanner.web.plan import _today
from mealplanner.web.routes import templates

router = APIRouter()

UserId = Annotated[int, Depends(current_user_id)]
Conn = Annotated[sqlite3.Connection, Depends(get_db)]
CatalogDep = Annotated[Catalog, Depends(get_catalog)]
InfoDep = Annotated[GroceryInfo, Depends(get_grocery_info)]
Now = Annotated[datetime, Depends(get_now)]


@dataclass(frozen=True)
class ItemView:
    ingredient_id: str
    name: str
    needs: list[tuple[float, str | None]]  # quantity and unit, shown through the amount filter
    buy: tuple[int, str] | None
    meals: list[str]
    checked: bool


@router.get("/grocery", response_class=HTMLResponse)
async def view_grocery(
    request: Request,
    user_id: UserId,
    conn: Conn,
    catalog: CatalogDep,
    grocery_info: InfoDep,
    now: Now,
) -> HTMLResponse:
    week_start = week_start_for(_today(now))
    context: dict[str, object] = {
        "week_start": week_start,
        "no_fit_problem": messages.PLANNED_MEAL_NO_LONGER_FITS,
        "not_saved_offline": messages.GROCERY_NOT_SAVED_OFFLINE,
        "not_saved_changed": messages.GROCERY_NOT_SAVED_CHANGED,
        "state": "ready",
        "sections": [],
    }
    try:
        page = load_grocery_page(conn, catalog, grocery_info, user_id, week_start)
    except ProfileRequiredError:
        context["state"] = "no_profile"
        return templates.TemplateResponse(request, "grocery.html", context)
    if isinstance(page, WeekOpen):
        context["state"] = "open"
    elif isinstance(page, MealNoLongerFits):
        context["state"] = "unavailable"
    elif isinstance(page, NoMealsPlanned):
        context["state"] = "no_meals"
    elif isinstance(page, Ready):
        checked = checked_ids(conn, user_id, page.confirmation_id)
        context["sections"] = [
            {
                "label": section.aisle.label,
                "items": [
                    ItemView(
                        ingredient_id=item.ingredient_id,
                        name=item.name,
                        needs=[need_parts(n) for n in item.needs],
                        buy=buy_parts(item),
                        meals=list(item.meals),
                        checked=item.ingredient_id in checked,
                    )
                    for item in section.items
                ],
            }
            for section in page.list.sections
        ]
    return templates.TemplateResponse(request, "grocery.html", context)


@router.post("/grocery/items/{ingredient_id}", response_model=None)
async def check_grocery_item(
    ingredient_id: str,
    request: Request,
    user_id: UserId,
    conn: Conn,
    catalog: CatalogDep,
    grocery_info: InfoDep,
    now: Now,
) -> Response:
    """Save one item's target state (``checked`` is 1 or 0, not a toggle), back to its row.

    A plain form post answers ``303`` to the row; a background post (``X-Background-Save: 1``,
    from grocery.js) answers ``204``. Same checks, same write, same refusals.

    The confirmation comes from the derived page, never from the form, and nothing is written
    unless the week is confirmed and the item is on the current list.
    """
    raw = (await request.form()).get("checked")
    if raw not in ("1", "0"):
        return PlainTextResponse("checked must be 1 or 0.", status_code=422)
    try:
        page = load_grocery_page(conn, catalog, grocery_info, user_id, week_start_for(_today(now)))
    except ProfileRequiredError:
        return PlainTextResponse("Set up your profile first.", status_code=409)
    if not isinstance(page, Ready):
        return PlainTextResponse("There is no grocery list to tick off.", status_code=409)
    listed = {i.ingredient_id for section in page.list.sections for i in section.items}
    if ingredient_id not in listed:
        return PlainTextResponse("That item is not on this week's list.", status_code=409)
    set_checked(conn, user_id, page.confirmation_id, ingredient_id, raw == "1", now=now)
    if request.headers.get("x-background-save") == "1":
        return Response(status_code=204)  # grocery.js saved it in the background: no redirect
    return RedirectResponse(f"/grocery#item-{ingredient_id}", status_code=303)
