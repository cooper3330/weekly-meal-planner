"""Photos at generation and reroll (ADR 0033): lookups never fail the route."""

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mealplanner.app import create_app
from mealplanner.config import Settings
from mealplanner.demo.build import build_demo_app
from mealplanner.llm.fake import FakeLLMClient
from mealplanner.photos.fake import FakePhotoSource, make_sample_image
from mealplanner.photos.image import prepare_photo
from mealplanner.photos.source import CommonsPhotoSource, FoundPhoto, PhotoLookupError
from mealplanner.photos.store import save_photo
from mealplanner.profile.models import DEFAULT_PROFILE
from mealplanner.profile.store import save_profile
from tests.web.plan_support import (
    CAT,
    OWNER,
    THURSDAY,
    batch,
    db,
    good_slate,
    plain_batch,
)

FORM = {"lunch_count": "8", "dinner_count": "8"}
Make = Callable[..., tuple[TestClient, FakeLLMClient]]


def found() -> FoundPhoto:
    return FoundPhoto(data=make_sample_image(900, 500, (30, 90, 160)), url="https://x.test/p")


@pytest.fixture
def make(tmp_path: Path) -> Iterator[Make]:
    clients: list[TestClient] = []

    def factory(
        photo_source: FakePhotoSource | None,
        responses: list[Any] | None = None,
        *,
        photos_setting: bool = False,
        seed_profile: bool = True,
    ) -> tuple[TestClient, FakeLLMClient]:
        fake = FakeLLMClient(responses if responses is not None else good_slate())
        settings = Settings(
            host="127.0.0.1",
            port=8000,
            data_dir=tmp_path,
            allowed_hosts=(),
            owner_login="owner@example.com",
            photos=photos_setting,
        )
        app = create_app(
            settings,
            llm_client=fake,
            catalog=CAT,
            clock=lambda: THURSDAY,
            photo_source=photo_source,
        )
        client = TestClient(app, base_url="http://localhost", headers=OWNER)
        client.__enter__()
        clients.append(client)
        if seed_profile:
            conn = db(tmp_path)
            try:
                save_profile(conn, 1, DEFAULT_PROFILE, now=THURSDAY)
            finally:
                conn.close()
        return client, fake

    yield factory
    for c in clients:
        c.__exit__(None, None, None)


def active_options(tmp_path: Path) -> list[tuple[int, str]]:
    conn = db(tmp_path)
    try:
        rows = conn.execute(
            "SELECT id, data FROM slate_options WHERE replaced_at IS NULL "
            "ORDER BY meal_type DESC, position"
        ).fetchall()
    finally:
        conn.close()
    import json

    return [(r["id"], json.loads(r["data"])["name"]) for r in rows]


def photo_rows(tmp_path: Path) -> set[int]:
    conn = db(tmp_path)
    try:
        return {r[0] for r in conn.execute("SELECT slate_option_id FROM option_photos")}
    finally:
        conn.close()


def test_generate_attaches_photos(make: Make, tmp_path: Path) -> None:
    source = FakePhotoSource([found() for _ in range(16)])
    client, _ = make(source)
    r = client.post("/plan/generate", data=FORM, follow_redirects=False)
    assert r.status_code == 303
    options = active_options(tmp_path)
    assert len(options) == 16
    assert photo_rows(tmp_path) == {i for i, _ in options}
    # Lunches first, then dinners, in position order.
    assert source.asked == [n for _, n in options]
    for i, _ in options:
        assert (tmp_path / "photos" / "1" / f"{i}.jpg").is_file()


def timed_out() -> PhotoLookupError:
    try:
        raise TimeoutError("slow")
    except TimeoutError as err:
        wrapped = PhotoLookupError("request failed: TimeoutError")
        wrapped.__cause__ = err
        return wrapped


@pytest.mark.parametrize(
    "script",
    [[PhotoLookupError("down")], [None] * 16, [timed_out()]],
    ids=["error-first", "all-empty", "timeout"],
)
def test_generate_succeeds_when_source_fails(make: Make, tmp_path: Path, script: list[Any]) -> None:
    client, _ = make(FakePhotoSource(script))
    r = client.post("/plan/generate", data=FORM, follow_redirects=False)
    assert r.status_code == 303
    assert len(active_options(tmp_path)) == 16
    assert photo_rows(tmp_path) == set()


def test_generate_failure_makes_no_lookups(make: Make) -> None:
    source = FakePhotoSource([])
    client, _ = make(source, [batch()] * 3)
    r = client.post("/plan/generate", data=FORM)
    assert r.status_code == 502
    assert source.asked == []


def test_existing_slate_makes_no_lookups(make: Make) -> None:
    source = FakePhotoSource([found() for _ in range(16)])
    client, _ = make(source)
    client.post("/plan/generate", data=FORM)
    assert len(source.asked) == 16
    r = client.post("/plan/generate", data=FORM, follow_redirects=False)
    assert r.status_code == 303
    assert len(source.asked) == 16


def test_reroll_attaches_photo_to_replacement(make: Make, tmp_path: Path) -> None:
    source = FakePhotoSource([found() for _ in range(16)] + [found()])
    client, _ = make(source, good_slate() + [plain_batch(9, 1)])
    client.post("/plan/generate", data=FORM)
    old_id = active_options(tmp_path)[0][0]
    assert len(source.asked) == 16
    r = client.post(f"/plan/options/{old_id}/reroll", follow_redirects=False)
    assert r.status_code == 303
    assert source.asked[16:] == ["Test meal number 9"]
    new_id = int(r.headers["location"].rsplit("-", 1)[1])
    assert new_id != old_id
    rows = photo_rows(tmp_path)
    assert new_id in rows
    assert old_id in rows  # this week: a replaced option keeps its photo until the week is over
    assert (tmp_path / "photos" / "1" / f"{old_id}.jpg").is_file()
    assert (tmp_path / "photos" / "1" / f"{new_id}.jpg").is_file()


def test_reroll_photo_failure_still_replaces(make: Make, tmp_path: Path) -> None:
    source = FakePhotoSource([PhotoLookupError("down")])
    client, _ = make(source, [plain_batch(9, 1)])
    # Seed the slate without photos, then reroll with a failing source.
    from mealplanner.planning.generate import generate_slate
    from mealplanner.planning.week import week_start_for

    conn = db(tmp_path)
    try:
        generate_slate(
            conn,
            FakeLLMClient(good_slate()),
            CAT,
            1,
            week_start=week_start_for(THURSDAY.astimezone().date()),
            now=THURSDAY,
        )
    finally:
        conn.close()
    old_id, _ = active_options(tmp_path)[0]
    r = client.post(f"/plan/options/{old_id}/reroll", follow_redirects=False)
    assert r.status_code == 303
    assert source.asked == ["Test meal number 9"]
    new_id = int(r.headers["location"].rsplit("-", 1)[1])
    assert new_id in {i for i, _ in active_options(tmp_path)}
    assert photo_rows(tmp_path) == set()


def test_no_source_no_lookups(make: Make, tmp_path: Path) -> None:
    client, _ = make(None, photos_setting=False)
    assert cast(FastAPI, client.app).state.photo_source is None
    r = client.post("/plan/generate", data=FORM, follow_redirects=False)
    assert r.status_code == 303
    assert photo_rows(tmp_path) == set()


def old_dish(oid: int) -> dict[str, Any]:
    return {
        "name": f"Old dish {oid}",
        "description": "An earlier week's option.",
        "cook_minutes": 20,
        "tags": [],
        "ingredients": [{"ingredient_id": "chicken_breast_raw", "quantity": 100, "unit": "g"}],
    }


def seed_old_week(tmp_path: Path, week_start: str, option_ids: tuple[int, ...]) -> None:
    """A slate of an earlier week with one stored photo per option (ids are free in a new db)."""
    prepared = prepare_photo(make_sample_image(900, 500, (1, 2, 3)))
    assert prepared is not None
    conn = db(tmp_path)
    try:
        slate_id = conn.execute(
            "INSERT INTO slates (user_id, week_start, created_at, profile_version) "
            "VALUES (1, ?, 'x', 1)",
            (week_start,),
        ).lastrowid
        for position, oid in enumerate(option_ids, start=1):
            conn.execute(
                "INSERT INTO slate_options "
                "(id, slate_id, user_id, meal_type, position, servings, data, created_at) "
                "VALUES (?, ?, 1, 'lunch', ?, 1, ?, 'x')",
                (oid, slate_id, position, json.dumps(old_dish(oid))),
            )
            save_photo(conn, tmp_path, 1, oid, prepared, "https://x.test/p", now=THURSDAY)
        conn.commit()
    finally:
        conn.close()


def test_generate_prunes_unpicked_photos_of_finished_weeks(make: Make, tmp_path: Path) -> None:
    client, _ = make(FakePhotoSource([found() for _ in range(16)]))
    seed_old_week(tmp_path, "2026-10-19", (901, 902))  # ended Sunday 25 Oct: over
    seed_old_week(tmp_path, "2026-10-26", (903,))  # ends Sunday 1 Nov: not over
    conn = db(tmp_path)
    try:
        sel = conn.execute(
            "INSERT INTO selections (user_id, slate_id, lunch_limit, dinner_limit, updated_at) "
            "SELECT 1, slate_id, 5, 5, 'x' FROM slate_options WHERE id = 901"
        ).lastrowid
        conn.execute(
            "INSERT INTO selection_picks (selection_id, user_id, slate_option_id, picked_at) "
            "VALUES (?, 1, 901, 'x')",
            (sel,),
        )
        conn.commit()
    finally:
        conn.close()
    r = client.post("/plan/generate", data=FORM, follow_redirects=False)
    assert r.status_code == 303
    rows = photo_rows(tmp_path)
    assert {901, 903} <= rows  # picked in a finished week, and an unfinished week
    assert 902 not in rows  # not picked, finished week
    assert (tmp_path / "photos" / "1" / "901.jpg").is_file()
    assert not (tmp_path / "photos" / "1" / "902.jpg").exists()
    assert len(rows) == 2 + 16  # the new week's photos are untouched


def test_generate_prunes_even_when_photos_are_off(make: Make, tmp_path: Path) -> None:
    client, _ = make(None, photos_setting=False)
    seed_old_week(tmp_path, "2026-10-19", (902,))
    client.post("/plan/generate", data=FORM, follow_redirects=False)
    assert 902 not in photo_rows(tmp_path)


def test_create_app_photo_source(tmp_path: Path) -> None:
    def settings(photos: bool) -> Settings:
        return Settings(
            host="127.0.0.1",
            port=8000,
            data_dir=tmp_path,
            allowed_hosts=(),
            owner_login="o@example.com",
            photos=photos,
        )

    given = FakePhotoSource([])
    assert create_app(settings(True), catalog=CAT, photo_source=given).state.photo_source is given
    assert create_app(settings(False), catalog=CAT, photo_source=given).state.photo_source is given
    assert isinstance(
        create_app(settings(True), catalog=CAT).state.photo_source, CommonsPhotoSource
    )
    assert create_app(settings(False), catalog=CAT).state.photo_source is None


def test_test_apps_never_build_commons_source(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make: Make,
    make_with_fake: Callable[..., Any],
) -> None:
    def boom(self: object, *args: object, **kwargs: object) -> None:
        raise AssertionError("CommonsPhotoSource must not be built in tests")

    monkeypatch.setattr(CommonsPhotoSource, "__init__", boom)
    make(None)  # this module's factory
    make_with_fake()  # the shared factory in conftest.py, built from load_settings
    build_demo_app(tmp_path / "demo", "profile")
