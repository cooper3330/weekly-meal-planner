"""``GET /photos/{option_id}``: the stored photo of one of the user's options (ADR 0033).

The browser loads photos only from the app's own address. The route checks ownership through
the user's own ``option_photos`` row, reads a file at the path built from the user and option
ids, and makes no lookup and no model call.
"""

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse, Response

from mealplanner.photos.store import get_photo, photo_path
from mealplanner.web.auth import current_user_id
from mealplanner.web.deps import get_db

router = APIRouter()

UserId = Annotated[int, Depends(current_user_id)]
Conn = Annotated[sqlite3.Connection, Depends(get_db)]

NOT_FOUND = PlainTextResponse("Photo not found.", status_code=404)
CACHE = "private, max-age=604800"


@router.get("/photos/{option_id}", response_model=None)
async def photo(option_id: int, request: Request, user_id: UserId, conn: Conn) -> Response:
    if get_photo(conn, user_id, option_id) is None:
        return NOT_FOUND
    path = photo_path(request.app.state.settings.data_dir, user_id, option_id)
    try:
        data = path.read_bytes()
    except OSError:  # the row's file is missing
        return NOT_FOUND
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": CACHE})
