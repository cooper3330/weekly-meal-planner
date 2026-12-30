from pathlib import Path

from fastapi import APIRouter
from fastapi.templating import Jinja2Templates

from mealplanner.web.format import FILTERS

router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.filters.update(FILTERS)


@router.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}
