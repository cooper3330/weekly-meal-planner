import json
import logging
from pathlib import Path
from typing import Annotated, Any

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict

from mealplanner.app import create_app
from mealplanner.config import load_settings
from mealplanner.llm import LLMClient, LLMConfigError, LLMOutputError, LLMUnavailableError
from mealplanner.llm.cli_bridge_client import CLIBridgeLLMClient
from mealplanner.llm.fake import FakeLLMClient
from mealplanner.web.deps import get_llm_client

TOKEN = "TOKEN-SENTINEL-abc123"
SYSTEM = "SYSTEM-SENTINEL-plan meals"
USER = "USER-SENTINEL-i like soup"
STDOUT_SENTINEL = "STDOUT-SENTINEL-secret-output"
SENTINELS = (TOKEN, SYSTEM, USER, STDOUT_SENTINEL)
GOOD: dict[str, Any] = {"name": "Soup", "servings": 2}
FIXTURES = json.loads(
    (Path(__file__).parents[2] / "fixtures" / "llm" / "invalid_payloads.json").read_text()
)


class Meal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    servings: int


class LooseMeal(BaseModel):
    name: str


Reply = tuple[int, bytes]


def envelope(result: str, *, is_error: bool = False) -> str:
    return json.dumps({"type": "result", "is_error": is_error, "result": result})


def ok(result: str, *, exit_code: int = 0, is_error: bool = False) -> Reply:
    return ok_stdout(envelope(result, is_error=is_error), exit_code)


def ok_stdout(stdout: str, exit_code: int = 0) -> Reply:
    body = {"exit_code": exit_code, "stdout": stdout, "duration_ms": 5}
    return 200, json.dumps(body).encode()


def err(status: int, kind: str = "kind") -> Reply:
    return status, json.dumps({"error": kind}).encode()


class FakePost:
    def __init__(self, *items: Reply | BaseException) -> None:
        self.items = list(items)
        self.calls: list[tuple[str, dict[str, Any], dict[str, str]]] = []

    def __call__(self, path: str, body: bytes, headers: dict[str, str]) -> Reply:
        self.calls.append((path, json.loads(body), dict(headers)))
        item = self.items.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def make(
    *items: Reply | BaseException, token: str | None = TOKEN, port: str | None = "9999"
) -> tuple[CLIBridgeLLMClient, FakePost]:
    env: dict[str, str] = {}
    if token is not None:
        env["MEALPLANNER_BRIDGE_TOKEN"] = token
    if port is not None:
        env["MEALPLANNER_BRIDGE_PORT"] = port
    post = FakePost(*items)
    return CLIBridgeLLMClient(load_settings(env), post=post), post


def gen(client: CLIBridgeLLMClient) -> Meal:
    return client.generate(
        system=SYSTEM,
        messages=[{"role": "user", "content": USER}],
        output=Meal,
        max_tokens=100,
    )


def test_valid_first_reply() -> None:
    client, post = make(ok(json.dumps(GOOD)))
    assert gen(client) == Meal(**GOOD)
    assert len(post.calls) == 1
    path, body, headers = post.calls[0]
    assert path == "/v1/run"
    assert body["command"] == "claude"
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    assert headers["Content-Type"] == "application/json"
    assert headers["Host"] == "127.0.0.1:9999"
    rendered = body["input"]
    assert SYSTEM in rendered
    assert "submit_Meal" in rendered
    assert json.dumps(Meal.model_json_schema(), sort_keys=True) in rendered
    assert USER in rendered


def test_fenced_json_accepted() -> None:
    client, post = make(ok("```json\n" + json.dumps(GOOD) + "\n```\n"))
    assert gen(client) == Meal(**GOOD)
    assert len(post.calls) == 1


def test_prose_before_json_is_retried() -> None:
    client, post = make(ok("Here you go: " + json.dumps(GOOD)), ok(json.dumps(GOOD)))
    assert gen(client) == Meal(**GOOD)
    assert len(post.calls) == 2


def test_invalid_twice_then_valid() -> None:
    first = "FIRST-REPLY-not json at all"
    second = json.dumps({"name": "Soup", "servings": "many"})
    client, post = make(ok(first), ok(second), ok(json.dumps(GOOD)))
    assert gen(client) == Meal(**GOOD)
    assert len(post.calls) == 3
    third = post.calls[2][1]["input"]
    assert "Invalid output:\nservings: " in third
    assert first in third


def test_three_invalid_raises_output_error() -> None:
    client, post = make(ok("nope"), ok("nope"), ok("[1, 2]"))
    with pytest.raises(LLMOutputError):
        gen(client)
    assert len(post.calls) == 3


def test_extra_field_rejected() -> None:
    bad = json.dumps(dict(GOOD, calories=100))
    client, post = make(ok(bad), ok(bad), ok(bad))
    with pytest.raises(LLMOutputError):
        gen(client)
    assert len(post.calls) == 3


def test_tool_use_and_error_rendered_in_conversation() -> None:
    client, post = make(ok(json.dumps({"name": "Soup"})), ok(json.dumps(GOOD)))
    gen(client)
    second = post.calls[1][1]["input"]
    assert '"name": "Soup"' in second
    assert "Invalid output" in second


SIGN_IN = "Not logged in · Please run /login"

LEAK = f"{STDOUT_SENTINEL} {TOKEN} {SYSTEM} {USER}"


def leaky_err(status: int, kind: str = "busy") -> Reply:
    return status, json.dumps({"error": kind, "detail": LEAK, "stdout": LEAK}).encode()


# Every payload carries the sentinels in the exception text, error body, result and stdout.
CASES: list[tuple[str, Any, type[Exception]]] = [
    ("refused", ConnectionRefusedError(LEAK), LLMUnavailableError),
    ("timeout", TimeoutError(LEAK), LLMUnavailableError),
    ("reset", ConnectionResetError(LEAK), LLMUnavailableError),
    *[(f"status{s}", leaky_err(s), LLMConfigError) for s in (401, 403, 404)],
    *[
        (f"status{s}", leaky_err(s), LLMUnavailableError)
        for s in (413, 415, 422, 429, 500, 502, 504, 418)
    ],
    ("503-notfound", leaky_err(503, "program_not_found"), LLMConfigError),
    ("503-other", leaky_err(503, "other"), LLMUnavailableError),
    ("non-json-error-body", (502, LEAK.encode()), LLMUnavailableError),
    ("exit1", ok(LEAK, exit_code=1), LLMUnavailableError),
    ("exit1-signin", ok(f"{SIGN_IN} {LEAK}", exit_code=1), LLMConfigError),
    ("is_error", ok(LEAK, is_error=True), LLMUnavailableError),
    ("is_error-signin", ok(f"{SIGN_IN} {LEAK}", is_error=True), LLMConfigError),
    ("garbage", ok_stdout(LEAK), LLMUnavailableError),
    ("no-result", ok_stdout(json.dumps({"x": LEAK})), LLMUnavailableError),
    ("non-json-body", (200, LEAK.encode()), LLMUnavailableError),
]


@pytest.mark.parametrize(("label", "item", "exc_type"), CASES, ids=[c[0] for c in CASES])
def test_error_mapping(label: str, item: Any, exc_type: type[Exception]) -> None:
    client, post = make(item)
    with pytest.raises(exc_type):
        gen(client)
    assert len(post.calls) == 1


def test_unavailable_message_is_fixed() -> None:
    client, _ = make(err(502, "output_too_large"))
    with pytest.raises(LLMUnavailableError) as info:
        gen(client)
    assert str(info.value) == "The CLI bridge is unavailable (output_too_large). Try again."


@pytest.mark.parametrize("kind", ["evil " + STDOUT_SENTINEL, "well_shaped_unknown"])
def test_hostile_error_code_not_echoed(kind: str) -> None:
    client, _ = make(err(502, kind))
    with pytest.raises(LLMUnavailableError) as info:
        gen(client)
    assert str(info.value) == "The CLI bridge is unavailable (http_502). Try again."


@pytest.mark.parametrize(("token", "port"), [(None, "9999"), (TOKEN, None), (None, None)])
def test_not_configured_is_config_error(token: str | None, port: str | None) -> None:
    client, post = make(ok(json.dumps(GOOD)), token=token, port=port)
    with pytest.raises(LLMConfigError) as info:
        gen(client)
    assert "make run" in str(info.value)
    assert post.calls == []


@pytest.mark.parametrize(("label", "item", "exc_type"), CASES, ids=[c[0] for c in CASES])
def test_errors_leak_nothing(
    label: str, item: Any, exc_type: type[Exception], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    client, _ = make(item)
    with pytest.raises(exc_type) as info:
        gen(client)
    _assert_clean(info.value, client, caplog)


def test_output_error_leaks_nothing(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    bad = f"{STDOUT_SENTINEL} not json"
    client, _ = make(ok(bad), ok(bad), ok(bad))
    with pytest.raises(LLMOutputError) as info:
        gen(client)
    _assert_clean(info.value, client, caplog)


def _assert_clean(exc: BaseException, client: object, caplog: pytest.LogCaptureFixture) -> None:
    texts = [str(exc), repr(exc), repr(client), caplog.text]
    for linked in (exc.__cause__, exc.__context__):
        if linked is not None:
            texts += [str(linked), repr(linked)]
    for text in texts:
        for sentinel in SENTINELS:
            assert sentinel not in text


def _app_env(tmp_path: Path) -> dict[str, str]:
    return {"MEALPLANNER_DATA_DIR": str(tmp_path), "MEALPLANNER_OWNER_LOGIN": "owner@example.com"}


def test_default_client_is_bridge_client(tmp_path: Path) -> None:
    app = create_app(load_settings(_app_env(tmp_path)))
    assert isinstance(app.state.llm_client, CLIBridgeLLMClient)
    with_key = dict(_app_env(tmp_path), ANTHROPIC_API_KEY="k")
    assert isinstance(create_app(load_settings(with_key)).state.llm_client, CLIBridgeLLMClient)


def test_building_client_never_contacts_bridge() -> None:
    post = FakePost()
    CLIBridgeLLMClient(load_settings({}), post=post)
    assert post.calls == []


def test_bridge_down_app_starts(tmp_path: Path) -> None:
    env = dict(_app_env(tmp_path), MEALPLANNER_BRIDGE_PORT="9999", MEALPLANNER_BRIDGE_TOKEN=TOKEN)
    settings = load_settings(env)
    app = create_app(settings)
    client = CLIBridgeLLMClient(settings, post=FakePost(ConnectionRefusedError("down")))
    app.state.llm_client = client
    headers = {"Tailscale-User-Login": "owner@example.com"}
    with TestClient(app, base_url="http://localhost", headers=headers) as c:
        assert c.get("/").status_code == 200
        with pytest.raises(LLMUnavailableError) as info:
            gen(client)
    assert str(info.value) == "The CLI bridge is unavailable (connection_failed). Try again."


# Moved from the deleted tests/unit/llm/test_anthropic_client.py (#122): they cover code that stays.
def test_model_without_forbid_rejected() -> None:
    client, post = make(ok(json.dumps({"name": "x"})))
    with pytest.raises(TypeError):
        client.generate(system=SYSTEM, messages=[], output=LooseMeal, max_tokens=10)
    assert post.calls == []


@pytest.mark.parametrize("name", ["wrong_type", "missing_field", "not_an_object"])
def test_wrong_types_and_missing_fields_invalid(name: str) -> None:
    bad = ok(json.dumps(FIXTURES[name]))
    client, post = make(bad, bad, bad)
    with pytest.raises(LLMOutputError):
        gen(client)
    assert len(post.calls) == 3


def test_app_uses_injected_client(tmp_path: Path) -> None:
    fake = FakeLLMClient([GOOD])
    app: FastAPI = create_app(load_settings(_app_env(tmp_path)), llm_client=fake)

    @app.get("/_probe")
    def probe(client: Annotated[LLMClient, Depends(get_llm_client)]) -> dict[str, bool]:
        return {"same": client is fake}

    headers = {"Tailscale-User-Login": "owner@example.com"}
    with TestClient(app, base_url="http://localhost", headers=headers) as c:
        assert c.get("/_probe").json() == {"same": True}


@pytest.mark.parametrize(
    ("item", "fragments"),
    [
        (ok(f"{SIGN_IN} {LEAK}", exit_code=1), ["exit_code=1", "is_error=False", "not_signed_in"]),
        (ok(LEAK, is_error=True), ["exit_code=0", "is_error=True", "cli_error"]),
        (leaky_err(503, "program_not_found"), ["status=503", "program_not_found"]),
        (leaky_err(502, "busy"), ["status=502", "busy"]),
    ],
)
def test_failure_diagnostics_logged_without_content(
    item: Any, fragments: list[str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="mealplanner.llm")
    client, _ = make(item)
    with pytest.raises((LLMConfigError, LLMUnavailableError)):
        gen(client)
    for fragment in fragments:
        assert fragment in caplog.text
    for sentinel in SENTINELS:
        assert sentinel not in caplog.text


def test_transport_failure_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="mealplanner.llm")
    client, _ = make(ConnectionRefusedError(LEAK))
    with pytest.raises(LLMUnavailableError):
        gen(client)
    assert "connection_failed" in caplog.text
    assert STDOUT_SENTINEL not in caplog.text
