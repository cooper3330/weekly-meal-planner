import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mealplanner.db.connection import connect
from mealplanner.db.migrate import apply_migrations
from mealplanner.grocery.checks import checked_ids, set_checked

MIGRATIONS = Path(__file__).resolve().parents[3] / "src" / "mealplanner" / "db" / "migrations"
NOW = datetime(2026, 11, 1, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    path = tmp_path / "app.sqlite3"
    apply_migrations(path, MIGRATIONS, tmp_path / "backups")
    c = connect(path)
    # The store never reads the confirmation, so these tests use bare ids and a second user
    # without building a whole confirmed week.
    c.execute("PRAGMA foreign_keys = OFF")
    c.execute("INSERT INTO users (id, created_at) VALUES (2, '2026-01-01T00:00:00Z')")
    c.commit()
    yield c
    c.close()


def rows(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM grocery_checks").fetchone()[0])


def test_check_and_uncheck(conn: sqlite3.Connection) -> None:
    set_checked(conn, 1, 1, "egg", True, now=NOW)
    assert checked_ids(conn, 1, 1) == frozenset({"egg"})
    set_checked(conn, 1, 1, "egg", False, now=NOW)
    assert checked_ids(conn, 1, 1) == frozenset()


def test_set_checked_is_idempotent(conn: sqlite3.Connection) -> None:
    set_checked(conn, 1, 1, "egg", True, now=NOW)
    set_checked(conn, 1, 1, "egg", True, now=NOW)
    assert rows(conn) == 1
    set_checked(conn, 1, 1, "rice", False, now=NOW)
    assert checked_ids(conn, 1, 1) == frozenset({"egg"})


def test_checks_are_per_user(conn: sqlite3.Connection) -> None:
    set_checked(conn, 1, 1, "egg", True, now=NOW)
    assert checked_ids(conn, 2, 1) == frozenset()
    set_checked(conn, 2, 1, "egg", False, now=NOW)
    assert checked_ids(conn, 1, 1) == frozenset({"egg"})


def test_new_confirmation_starts_empty(conn: sqlite3.Connection) -> None:
    set_checked(conn, 1, 1, "egg", True, now=NOW)
    assert checked_ids(conn, 1, 2) == frozenset()


def test_naive_time_is_refused(conn: sqlite3.Connection) -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        set_checked(conn, 1, 1, "egg", True, now=datetime(2026, 11, 1))


def test_migration_0008_applies(tmp_path: Path) -> None:
    path = tmp_path / "app.sqlite3"
    apply_migrations(path, MIGRATIONS, tmp_path / "backups")
    c = connect(path)
    try:
        cols = {r["name"] for r in c.execute("PRAGMA table_info(grocery_checks)")}
        assert cols == {"confirmation_id", "user_id", "ingredient_id", "checked_at"}
        c.execute("PRAGMA foreign_keys = OFF")
        insert = "INSERT INTO grocery_checks VALUES (1, 1, 'egg', '2026-11-01T12:00:00Z')"
        c.execute(insert)
        with pytest.raises(sqlite3.IntegrityError):
            c.execute(insert)
    finally:
        c.close()
