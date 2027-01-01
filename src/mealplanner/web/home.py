"""The home page, "This week": the week, the picks so far and one way into the plan.

It reads the same ``load_selection_view`` as ``/plan`` and computes nothing of its own
(#240). A GET never calls the model.
"""

import sqlite3
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from mealplanner.learning.feedback import weeks_to_rate
from mealplanner.nutrition.catalog import Catalog
from mealplanner.planning.models import MealType
from mealplanner.planning.selection import load_selection_view
from mealplanner.planning.week import week_start_for
from mealplanner.profile.store import get_current_profile
from mealplanner.web.auth import current_user_id
from mealplanner.web.deps import get_catalog, get_db, get_now
from mealplanner.web.plan import _cards, _nutrition, _today, _view_photos, media_of
from mealplanner.web.routes import templates

router = APIRouter()

UserId = Annotated[int, Depends(current_user_id)]
Conn = Annotated[sqlite3.Connection, Depends(get_db)]
Now = Annotated[datetime, Depends(get_now)]
CatalogDep = Annotated[Catalog, Depends(get_catalog)]

LABELS = {MealType.lunch: "Lunch", MealType.dinner: "Dinner"}


@router.get("/", response_class=HTMLResponse)
async def home(
    request: Request, user_id: UserId, conn: Conn, catalog: CatalogDep, now: Now
) -> HTMLResponse:
    week_start = week_start_for(_today(now))
    has_profile = get_current_profile(conn, user_id) is not None
    view = load_selection_view(conn, catalog, user_id, week_start) if has_profile else None
    context: dict[str, Any] = {
        "week_start": week_start,
        "has_profile": has_profile,
        "has_slate": view is not None,
        "weeks_to_rate": weeks_to_rate(conn, user_id, today=_today(now)),
        "confirmed": False,
        "picks": [],
        "count": 0,
        "average": None,
        "media": {"id": 0, "tile": 0, "name": "this week's meals", "photo": None},
    }
    if view is not None:
        photos = _view_photos(conn, user_id, view)
        picks: list[dict[str, Any]] = []
        for meal_type in (MealType.lunch, MealType.dinner):  # lunch first, then dinner
            picks.extend(
                {**card, "meal_type": LABELS[meal_type]}
                for card in _cards(view, catalog, meal_type, photos)
                if card["picked"]
            )
        context["confirmed"] = view.confirmed
        context["picks"] = picks
        context["count"] = view.summary.count  # as /plan: only the picks that still fit
        if view.summary.count:  # the average is of the picks that still fit
            context["average"] = _nutrition(view.summary.average)
        # The one image is the first pick that still fits; with none it is the plain tile.
        first = next((p for p in picks if p["available"]), None)
        if first is not None:
            context["media"] = media_of(first)
    return templates.TemplateResponse(request, "home.html", context)
