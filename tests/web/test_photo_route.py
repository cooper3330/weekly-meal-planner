"""GET /photos/{option_id}: the app serves a stored photo to its owner only (#247, ADR 0033)."""

from pathlib import Path
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mealplanner.app import SECURITY_HEADERS
from mealplanner.llm.fake import FakeLLMClient
from mealplanner.photos.fake import FakePhotoSource, make_sample_image
from mealplanner.photos.image import prepare_photo
from mealplanner.photos.store import photo_path, save_photo
from tests.web.plan_support import THURSDAY, Make, db
from tests.web.test_plan_selection import option_ids


def store(tmp_path: Path, user_id: int, option_id: int) -> bytes:
    prepared = prepare_photo(make_sample_image(900, 500, (30, 90, 160)))
    assert prepared is not None
    conn = db(tmp_path)
    try:
        save_photo(conn, tmp_path, user_id, option_id, prepared, "https://x.test/p", now=THURSDAY)
    finally:
        conn.close()
    return prepared.jpeg


def test_serves_own_photo(make: Make, tmp_path: Path) -> None:
    client = make()
    oid = option_ids(tmp_path, "lunch")[0]
    jpeg = store(tmp_path, 1, oid)
    r = client.get(f"/photos/{oid}")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/jpeg"
    assert r.content == jpeg
    assert r.headers["cache-control"] == "private, max-age=604800"
    for name, value in SECURITY_HEADERS.items():
        assert r.headers[name] == value


def test_404_cases(make: Make, tmp_path: Path) -> None:
    client = make()
    mine = option_ids(tmp_path, "lunch")
    theirs = option_ids(tmp_path, "lunch", user=2)[0]
    store(tmp_path, 2, theirs)  # another user's photo
    store(tmp_path, 1, mine[1])
    photo_path(tmp_path, 1, mine[1]).unlink()  # a row whose file is gone
    for oid in (999999, theirs, mine[0], mine[1]):  # unknown, other user's, no row, no file
        r = client.get(f"/photos/{oid}")
        assert r.status_code == 404, oid
        for name, value in SECURITY_HEADERS.items():
            assert r.headers[name] == value


def test_other_users_file_and_bad_ids_are_never_read(
    make: Make, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = make()
    theirs = option_ids(tmp_path, "lunch", user=2)[0]
    store(tmp_path, 2, theirs)
    opened: list[str] = []
    real = Path.read_bytes

    def spy(self: Path) -> bytes:
        opened.append(str(self))
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", spy)
    assert client.get(f"/photos/{theirs}").status_code == 404
    assert client.get("/photos/abc").status_code in (404, 422)
    assert client.get("/photos/1.5").status_code in (404, 422)
    assert [p for p in opened if "photos" in p] == []


def test_requires_identity(make: Make, tmp_path: Path) -> None:
    client = make()
    oid = option_ids(tmp_path, "lunch")[0]
    store(tmp_path, 1, oid)
    bare = TestClient(cast(FastAPI, client.app), base_url="http://localhost")
    assert bare.get(f"/photos/{oid}").status_code == 403


def test_no_lookup_or_model_call(make: Make, tmp_path: Path) -> None:
    client = make()
    app = cast(FastAPI, client.app)
    source = FakePhotoSource([])  # any call raises
    app.state.photo_source = source
    fake = cast(FakeLLMClient, app.state.llm_client)
    oid = option_ids(tmp_path, "lunch")[0]
    store(tmp_path, 1, oid)
    assert client.get(f"/photos/{oid}").status_code == 200
    assert client.get("/photos/999999").status_code == 404
    assert source.asked == []
    assert fake.calls == []
