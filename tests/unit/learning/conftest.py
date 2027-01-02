"""A database with a confirmed week of three picked meals, shared by the learning tests."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from mealplanner.db.connection import connect
from mealplanner.planning.selection import confirm_selection, pick_option
from mealplanner.profile.models import DEFAULT_PROFILE
from mealplanner.profile.store import save_profile
from tests.unit.planning.slate_support import CAT, NOW, WEEK, migrated
from tests.unit.planning.test_selection_picks import ids, make_slate


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    c = connect(migrated(tmp_path))
    save_profile(c, 1, DEFAULT_PROFILE, now=NOW)
    make_slate(c)
    for i in (*ids(c, "lunch")[:2], ids(c, "dinner")[0]):
        pick_option(c, CAT, 1, i, now=NOW)
    confirm_selection(c, CAT, 1, WEEK, now=NOW)
    yield c
    c.close()
