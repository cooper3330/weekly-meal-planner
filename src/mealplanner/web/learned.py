"""What the planner learned: the records derived from ratings and notes (ADR 0039).

``/profile/learned`` shows each record with its evidence, a "Not used" section and the exact
lines sent to the planner. Change pins a direction and Remove forgets the evidence so far; both
are form posts answered with a 303. There is no model call on this page.
"""

import sqlite3
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response

from mealplanner.learning.derive import learned_prompt_lines, load_learned
from mealplanner.learning.models import LearnedPreference
from mealplanner.learning.overrides import DIRECTIONS, KINDS, forget_learned, pin_learned
from mealplanner.web.auth import current_user_id
from mealplanner.web.deps import get_db, get_now
from mealplanner.web.routes import templates

router = APIRouter()

UserId = Annotated[int, Depends(current_user_id)]
Conn = Annotated[sqlite3.Connection, Depends(get_db)]
Now = Annotated[datetime, Depends(get_now)]

PAGE = "/profile/learned"


def _not_found() -> Response:
    return PlainTextResponse("Learned preference not found.", status_code=404)


def _find(conn: sqlite3.Connection, user_id: int, kind: str, key: str) -> LearnedPreference | None:
    """This user's record for ``(kind, key)``, or None (an unknown kind has none)."""
    if kind not in KINDS:
        return None
    return next((r for r in load_learned(conn, user_id) if (r.kind, r.key) == (kind, key)), None)


@router.get(PAGE, response_class=HTMLResponse)
async def view_learned(request: Request, user_id: UserId, conn: Conn) -> HTMLResponse:
    records = load_learned(conn, user_id)
    context = {
        "used": [r for r in records if r.status == "used"],
        "not_used": [r for r in records if r.status != "used"],
        "lines": learned_prompt_lines(records),
    }
    return templates.TemplateResponse(request, "learned.html", context)


@router.post(PAGE + "/{kind}/{subject_key}/pin", response_model=None)
async def pin_record(
    kind: str,
    subject_key: str,
    user_id: UserId,
    conn: Conn,
    now: Now,
    direction: Annotated[str, Form()] = "",
) -> Response:
    if _find(conn, user_id, kind, subject_key) is None:
        return _not_found()
    if direction not in DIRECTIONS:
        return PlainTextResponse("The direction must be likes or dislikes.", status_code=400)
    pin_learned(conn, user_id, kind, subject_key, direction, now=now)
    return RedirectResponse(PAGE, status_code=303)


@router.post(PAGE + "/{kind}/{subject_key}/delete", response_model=None)
async def remove_record(
    kind: str, subject_key: str, user_id: UserId, conn: Conn, now: Now
) -> Response:
    if _find(conn, user_id, kind, subject_key) is None:
        return _not_found()
    forget_learned(conn, user_id, kind, subject_key, now=now)
    return RedirectResponse(PAGE, status_code=303)
