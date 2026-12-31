"""Fixtures shared by the slate page tests: a client over a week seeded for users 1 and 2."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from mealplanner.app import create_app
from mealplanner.config import load_settings
from mealplanner.llm.fake import FakeLLMClient
from mealplanner.planning.generate import generate_slate
from mealplanner.planning.week import week_start_for
from mealplanner.profile.models import DEFAULT_PROFILE
from mealplanner.profile.store import save_profile
from tests.web.plan_support import CAT, OWNER, THURSDAY, Make, MakeWithFake, db, good_slate


def _seed_week(tmp_path: Path) -> None:
    conn = db(tmp_path)
    try:
        save_profile(conn, 1, DEFAULT_PROFILE, now=THURSDAY)
        conn.execute("INSERT INTO users (id, created_at) VALUES (2, '2026-01-01T00:00:00Z')")
        conn.commit()
        week = week_start_for(THURSDAY.astimezone().date())
        for uid in (1, 2):
            if uid == 2:
                save_profile(conn, 2, DEFAULT_PROFILE, now=THURSDAY)
            seed = FakeLLMClient(good_slate())
            generate_slate(conn, seed, CAT, uid, week_start=week, now=THURSDAY)
    finally:
        conn.close()


def _client(tmp_path: Path, fake: FakeLLMClient) -> TestClient:
    settings = load_settings(
        {
            "MEALPLANNER_PHOTOS": "off",
            "MEALPLANNER_DATA_DIR": str(tmp_path),
            "MEALPLANNER_OWNER_LOGIN": "owner@example.com",
        }
    )
    app = create_app(settings, llm_client=fake, catalog=CAT, clock=lambda: THURSDAY)
    client = TestClient(app, base_url="http://localhost", headers=OWNER)
    client.__enter__()
    return client


@pytest.fixture
def make(tmp_path: Path) -> Iterator[Make]:
    """A client whose model fails on any call: selection never reaches the model."""
    clients: list[TestClient] = []

    def factory() -> TestClient:
        client = _client(tmp_path, FakeLLMClient([]))
        clients.append(client)
        _seed_week(tmp_path)
        return client

    yield factory
    for c in clients:
        c.__exit__(None, None, None)


@pytest.fixture
def make_with_fake(tmp_path: Path) -> Iterator[MakeWithFake]:
    """A client plus the fake model behind it, scripted with ``extra`` responses."""
    clients: list[TestClient] = []

    def factory(extra: list[Any] | None = None) -> tuple[TestClient, FakeLLMClient]:
        fake = FakeLLMClient(extra or [])
        client = _client(tmp_path, fake)
        clients.append(client)
        _seed_week(tmp_path)
        return client, fake

    yield factory
    for c in clients:
        c.__exit__(None, None, None)
