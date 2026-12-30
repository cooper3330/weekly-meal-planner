"""Attach a photo to each saved option, never failing the caller (ADR 0033, Decision 6)."""

import logging
import sqlite3
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from mealplanner.photos.image import prepare_photo
from mealplanner.photos.source import PhotoLookupError, PhotoSource
from mealplanner.photos.store import save_photo

logger = logging.getLogger("mealplanner")


@dataclass
class PhotoRun:
    fetched: int = 0
    empty: int = 0
    refused: int = 0
    failed: int = 0
    skipped: int = 0


def attach_photos(
    conn: sqlite3.Connection,
    source: PhotoSource,
    data_dir: Path,
    user_id: int,
    options: Sequence[tuple[int, str]],
    *,
    now: datetime,
    monotonic: Callable[[], float] = time.monotonic,
    budget_s: float = 60.0,
) -> PhotoRun:
    """Look up and store one photo per ``(option_id, dish name)``, one at a time, in order.

    A lookup that found nothing, or bytes Pillow refuses, leaves that option without a photo and
    the run goes on. The first ``PhotoLookupError`` or a save error ends the run; no new lookup
    starts once ``budget_s`` has passed. Nothing here raises for those. One warning per run
    carries the counts and the error type, never a dish name, URL or response body.
    """
    run = PhotoRun()
    started = monotonic()
    error_type: str | None = None
    for position, (option_id, name) in enumerate(options):
        if error_type is not None or monotonic() - started >= budget_s:
            run.skipped += 1
            continue
        try:
            found = source.find(name)
        except PhotoLookupError as err:
            run.failed += 1
            error_type = type(err).__name__
            continue
        if found is None:
            run.empty += 1
            continue
        prepared = prepare_photo(found.data)
        if prepared is None:
            run.refused += 1
            continue
        try:
            save_photo(conn, data_dir, user_id, option_id, prepared, found.url, now=now)
        except (OSError, sqlite3.Error) as err:
            error_type = type(err).__name__
            run.skipped += len(options) - position
            break
        run.fetched += 1
    if run.fetched < len(options):
        logger.warning(
            "photo lookups: fetched=%d empty=%d refused=%d failed=%d skipped=%d error=%s",
            run.fetched,
            run.empty,
            run.refused,
            run.failed,
            run.skipped,
            error_type or "none",
        )
    return run
