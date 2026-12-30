"""Pruning the photos of options that were not picked once their week is over (ADR 0033, #246)."""

import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from mealplanner.app import MIGRATIONS_DIR
from mealplanner.db import apply_migrations, connect
from mealplanner.photos.fake import make_sample_image
from mealplanner.photos.image import prepare_photo
from mealplanner.photos.prune import prune_unpicked_photos
from mealplanner.photos.store import photo_path, save_photo

NOW = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
TODAY = date(2026, 11, 16)  # a Monday


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    path = tmp_path / "app.sqlite3"
    apply_migrations(path, MIGRATIONS_DIR, tmp_path / "backups")
    c = connect(path)
    c.execute("INSERT INTO users (id, created_at) VALUES (2, '2026-01-01T00:00:00Z')")
    c.commit()
    return c


def add_option(conn: sqlite3.Connection, oid: int, week_start: str, user_id: int = 1) -> None:
    slate = conn.execute(
        "SELECT id FROM slates WHERE user_id = ? AND week_start = ?", (user_id, week_start)
    ).fetchone()
    if slate is None:
        slate_id = conn.execute(
            "INSERT INTO slates (user_id, week_start, created_at, profile_version) "
            "VALUES (?, ?, 'x', 1)",
            (user_id, week_start),
        ).lastrowid
    else:
        slate_id = slate["id"]
    conn.execute(
        "INSERT INTO slate_options "
        "(id, slate_id, user_id, meal_type, position, servings, data, created_at) "
        "VALUES (?, ?, ?, 'lunch', ?, 1, '{}', 'x')",
        (oid, slate_id, user_id, oid),
    )
    conn.commit()


def add_photo(conn: sqlite3.Connection, data_dir: Path, oid: int, user_id: int = 1) -> None:
    photo = prepare_photo(make_sample_image(900, 500, (10, 20, 30)))
    assert photo is not None
    save_photo(conn, data_dir, user_id, oid, photo, "https://x.test/p", now=NOW)


def pick(conn: sqlite3.Connection, oid: int, week_start: str, user_id: int = 1) -> None:
    slate_id = conn.execute(
        "SELECT id FROM slates WHERE user_id = ? AND week_start = ?", (user_id, week_start)
    ).fetchone()["id"]
    sel = conn.execute("SELECT id FROM selections WHERE slate_id = ?", (slate_id,)).fetchone()
    if sel is None:
        sel_id = conn.execute(
            "INSERT INTO selections (user_id, slate_id, lunch_limit, dinner_limit, updated_at) "
            "VALUES (?, ?, 5, 5, 'x')",
            (user_id, slate_id),
        ).lastrowid
    else:
        sel_id = sel["id"]
    conn.execute(
        "INSERT INTO selection_picks (selection_id, user_id, slate_option_id, picked_at) "
        "VALUES (?, ?, ?, 'x')",
        (sel_id, user_id, oid),
    )
    conn.commit()


def photo_ids_left(conn: sqlite3.Connection) -> set[int]:
    return {r[0] for r in conn.execute("SELECT slate_option_id FROM option_photos")}


def test_unpicked_photo_of_a_finished_week_is_deleted(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    add_option(conn, 10, "2026-11-02")
    add_photo(conn, tmp_path, 10)
    assert prune_unpicked_photos(conn, tmp_path, 1, today=TODAY) == 1
    assert photo_ids_left(conn) == set()
    assert not photo_path(tmp_path, 1, 10).exists()
    # Only the photo goes: the option stays as history.
    assert conn.execute("SELECT COUNT(*) FROM slate_options WHERE id = 10").fetchone()[0] == 1


def test_picked_photo_of_a_finished_week_is_kept(conn: sqlite3.Connection, tmp_path: Path) -> None:
    add_option(conn, 10, "2026-11-02")
    add_option(conn, 11, "2026-11-02")
    add_photo(conn, tmp_path, 10)
    add_photo(conn, tmp_path, 11)
    pick(conn, 10, "2026-11-02")
    assert prune_unpicked_photos(conn, tmp_path, 1, today=TODAY) == 1
    assert photo_ids_left(conn) == {10}
    assert photo_path(tmp_path, 1, 10).is_file()
    assert not photo_path(tmp_path, 1, 11).exists()


def test_a_replaced_option_counts_as_unpicked(conn: sqlite3.Connection, tmp_path: Path) -> None:
    add_option(conn, 10, "2026-11-02")
    add_option(conn, 11, "2026-11-02")
    conn.execute("UPDATE slate_options SET replaced_at = 'x', replaced_by = 11 WHERE id = 10")
    conn.commit()
    add_photo(conn, tmp_path, 10)
    add_photo(conn, tmp_path, 11)
    pick(conn, 11, "2026-11-02")
    prune_unpicked_photos(conn, tmp_path, 1, today=TODAY)
    assert photo_ids_left(conn) == {11}


@pytest.mark.parametrize(
    ("week_start", "today", "deleted"),
    [
        ("2026-11-09", date(2026, 11, 16), True),  # ended Sunday 15 Nov: over on Monday 16 Nov
        ("2026-11-09", date(2026, 11, 15), False),  # Sunday 15 Nov is its last day
        ("2026-11-16", date(2026, 11, 16), False),  # this week
        ("2026-11-23", date(2026, 11, 16), False),  # the upcoming week
    ],
)
def test_only_a_finished_week_is_pruned(
    conn: sqlite3.Connection, tmp_path: Path, week_start: str, today: date, deleted: bool
) -> None:
    add_option(conn, 10, week_start)
    add_photo(conn, tmp_path, 10)
    prune_unpicked_photos(conn, tmp_path, 1, today=today)
    assert (photo_ids_left(conn) == set()) is deleted
    assert photo_path(tmp_path, 1, 10).exists() is not deleted


def test_another_users_photos_are_not_touched(conn: sqlite3.Connection, tmp_path: Path) -> None:
    add_option(conn, 10, "2026-11-02")
    add_option(conn, 20, "2026-11-02", user_id=2)
    add_photo(conn, tmp_path, 10)
    add_photo(conn, tmp_path, 20, user_id=2)
    prune_unpicked_photos(conn, tmp_path, 1, today=TODAY)
    assert photo_ids_left(conn) == {20}
    assert photo_path(tmp_path, 2, 20).is_file()


def test_a_missing_file_still_loses_its_row(conn: sqlite3.Connection, tmp_path: Path) -> None:
    add_option(conn, 10, "2026-11-02")
    add_photo(conn, tmp_path, 10)
    photo_path(tmp_path, 1, 10).unlink()
    assert prune_unpicked_photos(conn, tmp_path, 1, today=TODAY) == 1
    assert photo_ids_left(conn) == set()


def test_a_file_that_cannot_be_deleted_keeps_its_row_and_the_rest_go(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for oid in (10, 11):
        add_option(conn, oid, "2026-11-02")
        add_photo(conn, tmp_path, oid)
    stuck = photo_path(tmp_path, 1, 10)
    real_unlink = Path.unlink

    def unlink(self: Path, missing_ok: bool = False) -> None:
        if self == stuck:
            raise PermissionError("locked")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    assert prune_unpicked_photos(conn, tmp_path, 1, today=TODAY) == 1
    assert photo_ids_left(conn) == {10}  # retried the next time
    assert stuck.is_file()


def test_nothing_to_prune_is_zero(conn: sqlite3.Connection, tmp_path: Path) -> None:
    assert prune_unpicked_photos(conn, tmp_path, 1, today=TODAY) == 0
