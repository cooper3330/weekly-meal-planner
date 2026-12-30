import re
from pathlib import Path

import pytest

from mealplanner.llm.errors import LLMUnavailableError
from mealplanner.nutrition.exclusions import ExclusionTerm
from mealplanner.profile.models import DEFAULT_PROFILE
from mealplanner.profile.store import save_profile
from mealplanner.web import messages
from tests.web.plan_support import (
    THURSDAY,
    MakeWithFake,
    batch,
    db,
    option,
    plain_batch,
    shown,
)

Make = MakeWithFake


@pytest.fixture
def make(make_with_fake: MakeWithFake) -> MakeWithFake:
    """This module's name for the shared fixture in ``conftest.py``."""
    return make_with_fake


def option_ids(tmp_path: Path, user: int = 1) -> list[int]:
    conn = db(tmp_path)
    try:
        rows = conn.execute(
            "SELECT id FROM slate_options WHERE user_id = ? AND replaced_at IS NULL "
            "ORDER BY meal_type DESC, position",
            (user,),
        ).fetchall()
    finally:
        conn.close()
    return [r["id"] for r in rows]


def test_replace_button_present(make: Make, tmp_path: Path) -> None:
    client, _ = make()
    page = client.get("/plan").text
    ids = option_ids(tmp_path)
    assert len(ids) == 16
    for i in ids:
        assert f'id="option-{i}"' in page
        assert re.search(rf'<form method="post" action="/plan/options/{i}/reroll">', page)


def test_replace_button_on_unavailable_slot(make: Make, tmp_path: Path) -> None:
    client, _ = make()
    conn = db(tmp_path)
    try:
        profile = DEFAULT_PROFILE.model_copy(update={"max_cook_minutes": 5})
        save_profile(conn, 1, profile, now=THURSDAY)
    finally:
        conn.close()
    page = client.get("/plan").text
    assert "no longer fits your profile" in page
    for i in option_ids(tmp_path):
        assert f"/plan/options/{i}/reroll" in page


def test_reroll_redirects_and_shows_new(make: Make, tmp_path: Path) -> None:
    client, fake = make([plain_batch(9, 1)])
    target = option_ids(tmp_path)[0]
    r = client.post(f"/plan/options/{target}/reroll", follow_redirects=False)
    assert r.status_code == 303
    new = option_ids(tmp_path)[0]
    assert new != target
    assert r.headers["location"] == f"/plan#option-{new}"
    page = client.get("/plan").text
    assert "Test meal number 9" in page
    assert "Test meal number 0<" not in page
    assert len(fake.calls) == 1


@pytest.mark.parametrize("term", [ExclusionTerm.soy, ExclusionTerm.wheat])
def test_reroll_error_keeps_slate(make: Make, tmp_path: Path, term: ExclusionTerm) -> None:
    bad = batch(option(9, extra=(("soy_sauce", 1, "tbsp"),)))
    client, _ = make([bad, bad, bad])
    conn = db(tmp_path)
    try:
        profile = DEFAULT_PROFILE.model_copy(update={"exclusions": frozenset({term})})
        save_profile(conn, 1, profile, now=THURSDAY)
    finally:
        conn.close()
    before = option_ids(tmp_path)
    r = client.post(f"/plan/options/{before[0]}/reroll")
    assert r.status_code == 502
    assert shown(messages.too_few_meals("Replace")) in r.text
    assert "Test meal number 0" in r.text
    assert option_ids(tmp_path) == before


def test_reroll_unavailable_llm_503(make: Make, tmp_path: Path) -> None:
    client, _ = make([LLMUnavailableError("down")])
    before = option_ids(tmp_path)
    r = client.post(f"/plan/options/{before[0]}/reroll")
    assert r.status_code == 503
    assert shown(messages.model_unavailable("replace this meal", "Replace")) in r.text
    assert option_ids(tmp_path) == before


def test_reroll_other_users_option_404(make: Make, tmp_path: Path) -> None:
    client, fake = make([plain_batch(9, 1)])
    foreign = option_ids(tmp_path, 2)[0]
    assert client.post(f"/plan/options/{foreign}/reroll").status_code == 404
    assert client.post("/plan/options/9999/reroll").status_code == 404
    assert fake.calls == []


def test_reroll_cross_site_refused(make: Make, tmp_path: Path) -> None:
    client, fake = make([plain_batch(9, 1)])
    target = option_ids(tmp_path)[0]
    r = client.post(f"/plan/options/{target}/reroll", headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403
    assert fake.calls == []
    assert option_ids(tmp_path)[0] == target
