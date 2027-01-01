"""The week pages: rate the meals of a confirmed week (ADR 0038).

``/weeks`` lists the confirmed weeks and ``/weeks/{week_start}`` is one week's page, where each
planned meal has a Like and a Dislike button and, once rated, an optional note. A saved note is
summarized into key points that can be edited or removed. Everything is a form post answered
with a 303; the only model call is the one that summarizes a note.
"""

import re
import sqlite3
from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from pydantic import ValidationError

from mealplanner.learning.errors import InvalidRatingError, NoteTooLongError, TagNotFoundError
from mealplanner.learning.feedback import (
    NOTE_MAX,
    confirmed_weeks,
    load_week_feedback,
    resummarize,
    save_feedback,
)
from mealplanner.learning.schema import NoteTag
from mealplanner.learning.tags import delete_tag, edit_tag, find_tag
from mealplanner.llm.client import LLMClient
from mealplanner.nutrition.catalog import Catalog
from mealplanner.planning.errors import OptionNotFoundError
from mealplanner.planning.models import MealType
from mealplanner.web import messages
from mealplanner.web.auth import current_user_id
from mealplanner.web.deps import get_catalog, get_db, get_llm_client, get_now
from mealplanner.web.messages import Problem
from mealplanner.web.routes import templates

router = APIRouter()

UserId = Annotated[int, Depends(current_user_id)]
Conn = Annotated[sqlite3.Connection, Depends(get_db)]
CatalogDep = Annotated[Catalog, Depends(get_catalog)]
Now = Annotated[datetime, Depends(get_now)]
Llm = Annotated[LLMClient, Depends(get_llm_client)]

_ISO_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
TYPE_LABELS = {MealType.lunch: "Lunch", MealType.dinner: "Dinner"}


def parse_week(raw: str) -> date | None:
    """An ISO Monday written ``YYYY-MM-DD``, else None (no other ISO spelling is accepted)."""
    if not _ISO_DAY.fullmatch(raw):
        return None
    try:
        day = date.fromisoformat(raw)
    except ValueError:
        return None
    return day if day.weekday() == 0 else None


def _not_found() -> Response:
    return PlainTextResponse("Week not found.", status_code=404)


@router.get("/weeks", response_class=HTMLResponse)
async def list_weeks(request: Request, user_id: UserId, conn: Conn) -> HTMLResponse:
    weeks = confirmed_weeks(conn, user_id)
    return templates.TemplateResponse(request, "weeks.html", {"weeks": weeks})


def _render_week(
    request: Request,
    conn: sqlite3.Connection,
    catalog: Catalog,
    user_id: int,
    week_start: date,
    *,
    status_code: int = 200,
    problem: tuple[int, Problem, str | None] | None = None,
    edit: int | None = None,
    tag_problem: Problem | None = None,
    tag_values: dict[str, str] | None = None,
) -> Response:
    """The week's page; ``problem`` is (meal id, problem, submitted note) for one meal's form.

    ``edit`` is the key point shown as a form, and 404 unless it is this user's on this week.
    ``tag_problem`` and ``tag_values`` are a refused edit and what was submitted.
    """
    feedback = load_week_feedback(conn, catalog, user_id, week_start)
    if feedback is None:
        return _not_found()
    if edit is not None and not any(
        t.id == edit for m in feedback.items if m.feedback for t in m.feedback.tags
    ):
        return PlainTextResponse("Key point not found.", status_code=404)
    context: dict[str, Any] = {
        "edit_tag_id": edit,
        "tag_problem": tag_problem,
        "tag_values": tag_values,
        "not_summarized_problem": messages.NOT_SUMMARIZED,
        "week_start": week_start,
        "meals": feedback.items,
        "type_labels": TYPE_LABELS,
        "note_max": NOTE_MAX,
        "no_fit_problem": messages.RATED_MEAL_NO_LONGER_FITS,
        "problem_meal": problem[0] if problem else None,
        "meal_problem": problem[1] if problem else None,
        "submitted_note": problem[2] if problem else None,
    }
    return templates.TemplateResponse(request, "week.html", context, status_code=status_code)


@router.get("/weeks/{week_start}", response_class=HTMLResponse, response_model=None)
async def view_week(
    week_start: str,
    request: Request,
    user_id: UserId,
    conn: Conn,
    catalog: CatalogDep,
    edit: str | None = None,
) -> Response:
    week = parse_week(week_start)
    if week is None:
        return _not_found()
    if edit is None:
        return _render_week(request, conn, catalog, user_id, week)
    if not edit.isascii() or not edit.isdigit():
        return PlainTextResponse("Key point not found.", status_code=404)
    return _render_week(request, conn, catalog, user_id, week, edit=int(edit))


@router.post("/weeks/{week_start}/meals/{option_id}/feedback", response_model=None)
async def save_meal_feedback(
    week_start: str,
    option_id: int,
    request: Request,
    user_id: UserId,
    conn: Conn,
    catalog: CatalogDep,
    now: Now,
    llm: Llm,
    rating: Annotated[str, Form()] = "",
    note: Annotated[str | None, Form()] = None,
) -> Response:
    week = parse_week(week_start)
    if week is None:
        return _not_found()
    try:
        save_feedback(conn, llm, user_id, week, option_id, rating, note, now=now)
    except OptionNotFoundError:
        return PlainTextResponse("Meal not found.", status_code=404)
    except InvalidRatingError:
        return _render_week(
            request,
            conn,
            catalog,
            user_id,
            week,
            status_code=400,
            problem=(option_id, messages.BAD_RATING, note),
        )
    except NoteTooLongError:
        return _render_week(
            request,
            conn,
            catalog,
            user_id,
            week,
            status_code=400,
            problem=(option_id, messages.note_too_long(NOTE_MAX), note),
        )
    return RedirectResponse(f"/weeks/{week.isoformat()}#meal-{option_id}", status_code=303)


@router.post("/weeks/{week_start}/meals/{option_id}/summarize", response_model=None)
async def summarize_again(
    week_start: str,
    option_id: int,
    user_id: UserId,
    conn: Conn,
    now: Now,
    llm: Llm,
) -> Response:
    week = parse_week(week_start)
    if week is None:
        return _not_found()
    try:
        resummarize(conn, llm, user_id, week, option_id, now=now)
    except OptionNotFoundError:
        return PlainTextResponse("Meal not found.", status_code=404)
    return RedirectResponse(f"/weeks/{week.isoformat()}#meal-{option_id}", status_code=303)


def _tag_not_found() -> Response:
    return PlainTextResponse("Key point not found.", status_code=404)


@router.post("/feedback/tags/{tag_id}", response_model=None)
async def save_key_point(
    tag_id: int,
    request: Request,
    user_id: UserId,
    conn: Conn,
    catalog: CatalogDep,
    now: Now,
    direction: Annotated[str, Form()] = "",
    kind: Annotated[str, Form()] = "",
    subject: Annotated[str, Form()] = "",
) -> Response:
    where = find_tag(conn, user_id, tag_id)
    if where is None:
        return _tag_not_found()
    values = {"direction": direction, "kind": kind, "subject": subject}
    try:
        tag = NoteTag.model_validate(values)
    except ValidationError:
        return _render_week(
            request,
            conn,
            catalog,
            user_id,
            where.week_start,
            status_code=400,
            edit=tag_id,
            tag_problem=messages.BAD_KEY_POINT,
            tag_values=values,
        )
    try:
        edit_tag(conn, user_id, tag_id, tag, now=now)
    except TagNotFoundError:
        return _tag_not_found()
    return RedirectResponse(
        f"/weeks/{where.week_start.isoformat()}#meal-{where.option_id}", status_code=303
    )


@router.post("/feedback/tags/{tag_id}/delete", response_model=None)
async def remove_key_point(tag_id: int, user_id: UserId, conn: Conn) -> Response:
    where = find_tag(conn, user_id, tag_id)
    if where is None:
        return _tag_not_found()
    try:
        delete_tag(conn, user_id, tag_id)
    except TagNotFoundError:
        return _tag_not_found()
    return RedirectResponse(
        f"/weeks/{where.week_start.isoformat()}#meal-{where.option_id}", status_code=303
    )
