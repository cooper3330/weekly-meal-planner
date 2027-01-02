"""Application wiring only. Routes live in ``mealplanner.web``."""

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from mealplanner.config import ConfigError, Settings
from mealplanner.db import apply_migrations, connect
from mealplanner.grocery.info import load_grocery_info
from mealplanner.llm.cli_bridge_client import CLIBridgeLLMClient
from mealplanner.llm.client import LLMClient
from mealplanner.nutrition.catalog import Catalog, load_catalog
from mealplanner.photos.source import CommonsPhotoSource, PhotoSource
from mealplanner.web.auth import cross_site_protection, make_identity_middleware
from mealplanner.web.grocery import router as grocery_router
from mealplanner.web.home import router as home_router
from mealplanner.web.learned import router as learned_router
from mealplanner.web.photos import router as photos_router
from mealplanner.web.plan import router as plan_router
from mealplanner.web.profile import router as profile_router
from mealplanner.web.recipes import router as recipes_router
from mealplanner.web.routes import router
from mealplanner.web.weeks import router as weeks_router

logger = logging.getLogger(__name__)

SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}

_STATIC_DIR = Path(__file__).parent / "web" / "static"
MIGRATIONS_DIR = Path(__file__).parent / "db" / "migrations"
DB_FILENAME = "mealplanner.sqlite3"
MISS_LOGGER = "mealplanner.catalog_misses"
MISS_LOG_NAME = "catalog-misses.log"
_MISS_HANDLER_MARK = "_mealplanner_miss_handler"
APP_LOGGER = "mealplanner"
APP_LOG_NAME = "app.log"
_APP_HANDLER_MARK = "_mealplanner_app_handler"


def _attach_miss_log(data_dir: Path) -> None:
    """Append catalog misses to ``<data_dir>/logs/catalog-misses.log`` (ADR 0018).

    A handler from an earlier ``create_app`` call is replaced, so tests and reloads do not
    stack handlers or keep files open.
    """
    log_dir = data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    miss_logger = logging.getLogger(MISS_LOGGER)
    for old in [h for h in miss_logger.handlers if getattr(h, _MISS_HANDLER_MARK, False)]:
        miss_logger.removeHandler(old)
        old.close()
    handler = logging.FileHandler(log_dir / MISS_LOG_NAME, mode="a", encoding="utf-8")
    handler.setLevel(logging.WARNING)
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    setattr(handler, _MISS_HANDLER_MARK, True)
    miss_logger.addHandler(handler)


def _attach_app_log(data_dir: Path) -> None:
    """Append warnings from every ``mealplanner`` logger to ``<data_dir>/logs/app.log``.

    Failures were visible only on the page; this keeps the diagnostic lines (never prompts or
    model text) for troubleshooting. Like the miss log, an earlier handler is replaced.
    """
    log_dir = data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    app_logger = logging.getLogger(APP_LOGGER)
    for old in [h for h in app_logger.handlers if getattr(h, _APP_HANDLER_MARK, False)]:
        app_logger.removeHandler(old)
        old.close()
    handler = logging.FileHandler(log_dir / APP_LOG_NAME, mode="a", encoding="utf-8")
    handler.setLevel(logging.WARNING)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    setattr(handler, _APP_HANDLER_MARK, True)
    app_logger.addHandler(handler)


def _write_owner_login(db_path: Path, login: str) -> None:
    """Idempotently store the owner's login on user 1 (ADR 0012)."""
    conn = connect(db_path)
    try:
        with conn:
            conn.execute("UPDATE users SET tailscale_login = ? WHERE id = 1", (login,))
    finally:
        conn.close()


def create_app(
    settings: Settings,
    llm_client: LLMClient | None = None,
    catalog: Catalog | None = None,
    clock: Callable[[], datetime] | None = None,
    photo_source: PhotoSource | None = None,
) -> FastAPI:
    db_path = settings.data_dir / DB_FILENAME

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # With only a dev login set, it becomes user 1's login so the allowlist can match it.
        owner = settings.owner_login or settings.dev_login
        if owner is None:
            raise ConfigError(
                "Set MEALPLANNER_OWNER_LOGIN to your Tailscale login "
                "(or MEALPLANNER_DEV_LOGIN for local development only)."
            )
        if settings.dev_login is not None:
            logger.warning(
                "MEALPLANNER_DEV_LOGIN is set: requests without a Tailscale-User-Login header "
                "are treated as that login. Do not set it while serving over Tailscale."
            )
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        apply_migrations(db_path, MIGRATIONS_DIR, settings.data_dir / "backups")
        _write_owner_login(db_path, owner)
        yield

    app = FastAPI(
        title="Weekly meal planner",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    # Loaded once at startup (a bad packaged catalog fails fast); tests inject a small one.
    packaged = load_catalog()
    app.state.catalog = catalog if catalog is not None else packaged
    _attach_miss_log(settings.data_dir)
    _attach_app_log(settings.data_dir)
    app.state.db_path = db_path
    # Both files are validated once here; a broken one stops startup with its message (ADR 0023).
    # The grocery file describes the packaged catalog, so it is checked against that one even
    # when a test injects a small catalog.
    app.state.grocery_info = load_grocery_info(packaged)
    # Injectable so tests are deterministic (ADR 0010); must return a timezone-aware time.
    app.state.clock = clock if clock is not None else (lambda: datetime.now(UTC))
    # Building the client never contacts the bridge; a missing or down bridge shows on generate().
    app.state.llm_client = llm_client if llm_client is not None else CLIBridgeLLMClient(settings)
    # The given source, else Wikimedia Commons when the switch is on, else no lookups (ADR 0033).
    # Building the Commons source makes no request.
    if photo_source is None and settings.photos:
        photo_source = CommonsPhotoSource()
    app.state.photo_source = photo_source

    # The last middleware added is the outermost: security headers, then the host check,
    # then the cross-site check, then identity.
    app.middleware("http")(make_identity_middleware(db_path, settings.dev_login))
    app.middleware("http")(cross_site_protection)
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["localhost", "127.0.0.1", *settings.allowed_hosts],
    )

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers[name] = value
        return response

    # Starlette's ServerErrorMiddleware sits outside every middleware above, so the 500 for an
    # unhandled exception never passes through security_headers. This handler builds that
    # response itself; Starlette still re-raises the exception afterwards so it is logged.
    @app.exception_handler(Exception)
    async def server_error(_request: Request, _exc: Exception) -> Response:
        return PlainTextResponse(
            "Internal Server Error", status_code=500, headers=dict(SECURITY_HEADERS)
        )

    app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")
    app.include_router(router)
    app.include_router(home_router)
    app.include_router(profile_router)
    app.include_router(plan_router)
    app.include_router(grocery_router)
    app.include_router(recipes_router)
    app.include_router(weeks_router)
    app.include_router(learned_router)
    app.include_router(photos_router)
    return app
