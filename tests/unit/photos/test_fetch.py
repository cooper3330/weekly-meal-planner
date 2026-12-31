import logging
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mealplanner.app import MIGRATIONS_DIR
from mealplanner.db import apply_migrations, connect
from mealplanner.photos.fake import FakePhotoSource, make_sample_image
from mealplanner.photos.fetch import PhotoRun, attach_photos
from mealplanner.photos.source import FoundPhoto, PhotoLookupError
from mealplanner.photos.store import get_photo, photo_ids

NOW = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
IDS = [101, 102, 103, 104, 105]
OPTIONS = [(i, f"Dish {i}") for i in IDS]
SECRET_URL = "https://upload.wikimedia.org/secret/query?token=abc123"


def image(name: str = "x") -> FoundPhoto:
    return FoundPhoto(data=make_sample_image(1000, 600, (10, 120, 200)), url=SECRET_URL)


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    path = tmp_path / "app.sqlite3"
    apply_migrations(path, MIGRATIONS_DIR, tmp_path / "backups")
    c = connect(path)
    c.execute(
        "INSERT INTO slates (id, user_id, week_start, created_at, profile_version) "
        "VALUES (1, 1, '2026-11-02', 'x', 1)"
    )
    for pos, oid in enumerate(IDS, start=1):
        c.execute(
            "INSERT INTO slate_options "
            "(id, slate_id, user_id, meal_type, position, servings, data, created_at) "
            "VALUES (?, 1, 1, 'lunch', ?, 1, '{}', 'x')",
            (oid, pos),
        )
    c.commit()
    return c


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def run(
    conn: sqlite3.Connection,
    tmp_path: Path,
    source: FakePhotoSource,
    options: list[tuple[int, str]] = OPTIONS,
    monotonic: Callable[[], float] = time.monotonic,
    budget_s: float = 60.0,
) -> PhotoRun:
    return attach_photos(
        conn, source, tmp_path, 1, options, now=NOW, monotonic=monotonic, budget_s=budget_s
    )


def test_all_found(conn: sqlite3.Connection, tmp_path: Path) -> None:
    source = FakePhotoSource([image() for _ in IDS])
    result = run(conn, tmp_path, source)
    assert result == PhotoRun(fetched=5)
    assert source.asked == [name for _, name in OPTIONS]
    assert photo_ids(conn, 1, IDS) == set(IDS)
    for i in IDS:
        assert (tmp_path / "photos" / "1" / f"{i}.jpg").is_file()
    stored = get_photo(conn, 1, 101)
    assert stored is not None
    assert stored.source_url == SECRET_URL


def test_empty_and_refused_continue(conn: sqlite3.Connection, tmp_path: Path) -> None:
    junk = FoundPhoto(data=b"not an image", url="https://upload.wikimedia.org/j")
    source = FakePhotoSource([None, junk, image()])
    result = run(conn, tmp_path, source, OPTIONS[:3])
    assert (result.fetched, result.empty, result.refused) == (1, 1, 1)
    assert result.failed == result.skipped == 0
    assert photo_ids(conn, 1, IDS) == {103}


def test_first_failure_stops_run(conn: sqlite3.Connection, tmp_path: Path) -> None:
    source = FakePhotoSource([image(), PhotoLookupError("boom")])
    result = run(conn, tmp_path, source)
    assert source.asked == ["Dish 101", "Dish 102"]
    assert (result.fetched, result.failed, result.skipped) == (1, 1, 3)
    assert photo_ids(conn, 1, IDS) == {101}


def test_budget_stops_new_lookups(conn: sqlite3.Connection, tmp_path: Path) -> None:
    clock = Clock()

    class Slow(FakePhotoSource):
        def find(self, dish_name: str) -> FoundPhoto | None:
            found = super().find(dish_name)
            if dish_name == "Dish 102":
                clock.now = 60.0
            return found

    source = Slow([image(), image()])
    result = run(conn, tmp_path, source, monotonic=clock, budget_s=60.0)
    assert source.asked == ["Dish 101", "Dish 102"]
    assert (result.fetched, result.skipped) == (2, 3)


def test_save_error_is_logged_not_raised(
    conn: sqlite3.Connection, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "photos").write_text("a file where the directory should be")
    source = FakePhotoSource([image(), image()])
    with caplog.at_level(logging.WARNING, logger="mealplanner"):
        result = run(conn, tmp_path, source)
    assert source.asked == ["Dish 101"]  # the run stopped at the first save error
    assert result.fetched == 0
    assert result.skipped == 5
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1
    assert photo_ids(conn, 1, IDS) == set()


def test_log_has_no_body_or_query(
    conn: sqlite3.Connection, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    source = FakePhotoSource([image(), PhotoLookupError(f"bad {SECRET_URL} Dish 102")])
    with caplog.at_level(logging.WARNING, logger="mealplanner"):
        run(conn, tmp_path, source)
    records = [r for r in caplog.records if r.name == "mealplanner"]
    assert len(records) == 1
    line = records[0].getMessage()
    assert "fetched=1" in line
    assert "failed=1" in line
    assert "skipped=3" in line
    assert "PhotoLookupError" in line
    for secret in ("Dish", "token", "abc123", "http", "bad"):
        assert secret not in line
