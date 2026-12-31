import io
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest
from PIL import Image

from mealplanner.app import MIGRATIONS_DIR
from mealplanner.db import apply_migrations, connect
from mealplanner.photos.fake import make_sample_image
from mealplanner.photos.image import PreparedPhoto, prepare_photo
from mealplanner.photos.store import get_photo, photo_ids, photo_sizes, save_photo

NOW = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    path = tmp_path / "app.sqlite3"
    apply_migrations(path, MIGRATIONS_DIR, tmp_path / "backups")
    c = connect(path)
    c.execute("INSERT INTO users (id, created_at) VALUES (2, '2026-01-01T00:00:00Z')")
    for uid in (1, 2):
        c.execute(
            "INSERT INTO slates (id, user_id, week_start, created_at, profile_version) "
            "VALUES (?, ?, '2026-11-02', 'x', 1)",
            (uid, uid),
        )
    for oid, uid in ((10, 1), (11, 1), (20, 2)):
        c.execute(
            "INSERT INTO slate_options "
            "(id, slate_id, user_id, meal_type, position, servings, data, created_at) "
            "VALUES (?, ?, ?, 'lunch', ?, 1, '{}', 'x')",
            (oid, uid, uid, oid),
        )
    c.commit()
    return c


def prepared(width: int = 1600, height: int = 900) -> PreparedPhoto:
    result = prepare_photo(make_sample_image(width, height, (200, 100, 50)))
    assert result is not None
    return result


def test_migration_0007_applies(conn: sqlite3.Connection) -> None:
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(option_photos)")}
    assert cols == {
        "slate_option_id",
        "user_id",
        "file_name",
        "width",
        "height",
        "source_url",
        "fetched_at",
    }
    insert = "INSERT INTO option_photos VALUES (10, 1, '10.jpg', ?, 5, 'u', 't')"
    for bad in (801, 0):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(insert, (bad,))
    conn.execute(insert, (800,))


def test_save_photo_writes_file_then_row(conn: sqlite3.Connection, tmp_path: Path) -> None:
    photo = prepared()
    save_photo(conn, tmp_path, 1, 10, photo, "https://upload.wikimedia.org/x.jpg", now=NOW)
    path = tmp_path / "photos" / "1" / "10.jpg"
    with Image.open(io.BytesIO(path.read_bytes())) as img:
        assert img.format == "JPEG"
        assert img.width <= 800
        assert (img.width, img.height) == (photo.width, photo.height)
    stored = get_photo(conn, 1, 10)
    assert stored is not None
    assert (stored.file_name, stored.width, stored.height) == ("10.jpg", photo.width, photo.height)
    assert stored.source_url == "https://upload.wikimedia.org/x.jpg"
    assert stored.fetched_at == "2026-11-01T12:00:00Z"
    assert [p.name for p in path.parent.iterdir()] == ["10.jpg"]


def test_failed_rename_leaves_no_row_and_no_temp_file(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(src: object, dst: object) -> None:
        raise OSError("no rename")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError, match="no rename"):
        save_photo(conn, tmp_path, 1, 10, prepared(), "u", now=NOW)
    assert get_photo(conn, 1, 10) is None
    assert list((tmp_path / "photos" / "1").iterdir()) == []


def test_get_photo_is_scoped_by_user(conn: sqlite3.Connection, tmp_path: Path) -> None:
    save_photo(conn, tmp_path, 1, 10, prepared(), "u", now=NOW)
    assert get_photo(conn, 2, 10) is None
    assert get_photo(conn, 1, 11) is None


def test_photo_ids_scoped_by_user(conn: sqlite3.Connection, tmp_path: Path) -> None:
    save_photo(conn, tmp_path, 1, 10, prepared(), "u", now=NOW)
    save_photo(conn, tmp_path, 2, 20, prepared(), "u", now=NOW)
    assert photo_ids(conn, 1, [10, 11, 20]) == {10}
    assert photo_ids(conn, 2, [10, 11, 20]) == {20}
    assert photo_ids(conn, 1, []) == set()


def test_photo_sizes_scoped_by_user(conn: sqlite3.Connection, tmp_path: Path) -> None:
    p = prepared()
    save_photo(conn, tmp_path, 1, 10, p, "u", now=NOW)
    save_photo(conn, tmp_path, 2, 20, p, "u", now=NOW)
    assert photo_sizes(conn, 1, [10, 11, 20]) == {10: (p.width, p.height)}
    assert photo_sizes(conn, 2, [10, 11, 20]) == {20: (p.width, p.height)}
    assert photo_sizes(conn, 1, []) == {}
