"""The stub Claude CLI (#145): reads the prompt, answers like ``--output-format json``."""

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from agentbrowser import lifecycle, stub_cli
from mealplanner.config import Settings
from mealplanner.llm.cli_bridge_client import CLIBridgeLLMClient, render_prompt
from mealplanner.llm.client import Request, tool_name_for
from mealplanner.llm.errors import LLMUnavailableError
from mealplanner.nutrition.catalog import load_catalog
from mealplanner.planning.models import MealType
from mealplanner.planning.prompt import build_request
from mealplanner.planning.schema import option_batch_model
from mealplanner.profile.models import Profile

PROFILE = Profile(
    exclusions=frozenset(),
    servings=2,
    max_cook_minutes=40,
    skill="intermediate",
    repeat_after_weeks=2,
    preferences="",
)


def _prompt(meal_type: MealType, count: int) -> str:
    catalog = load_catalog()
    model = option_batch_model(catalog, count)
    request = Request(
        system="rules",
        messages=[
            {"role": "user", "content": build_request(meal_type, count, PROFILE, [], [], [])}
        ],
        tool_name=tool_name_for(model),
        tool_description="d",
        tool_schema=model.model_json_schema(),
        max_tokens=100,
    )
    return render_prompt(request)


def _run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], text: str
) -> tuple[int, str, str]:
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))
    code = stub_cli.main()
    out = capsys.readouterr()
    return code, out.out, out.err


def test_prints_a_cli_envelope_whose_result_is_the_canned_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = _run(monkeypatch, capsys, _prompt(MealType.lunch, 2))
    assert code == 0
    envelope = json.loads(out)
    assert envelope["is_error"] is False
    assert envelope["type"] == "result"
    result = json.loads(envelope["result"])
    assert [o["name"] for o in result["options"]] == [
        "Lemon chicken and rice",
        "Tomato pasta with spinach",
    ]


def test_dinners_are_not_lunches(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _, out, _ = _run(monkeypatch, capsys, _prompt(MealType.dinner, 2))
    names = [o["name"] for o in json.loads(json.loads(out)["result"])["options"]]
    assert names == ["Roasted salmon and broccoli", "Chicken and pepper stir-fry"]


@pytest.mark.parametrize("meal_type", list(MealType))
def test_the_envelope_is_accepted_by_the_cli_bridge_client(
    meal_type: MealType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The client's own parser reads the stub's output, and the model validates the answer."""
    catalog = load_catalog()
    model = option_batch_model(catalog, 2)

    def post(path: str, body: bytes, headers: dict[str, str]) -> tuple[int, bytes]:
        prompt = json.loads(body)["input"]
        code, out, _ = _run(monkeypatch, capsys, prompt)
        return 200, json.dumps({"exit_code": code, "stdout": out, "stderr": ""}).encode()

    settings = Settings(
        host="127.0.0.1",
        port=1,
        data_dir=Path("."),
        allowed_hosts=(),
        bridge_port=2,
        bridge_token="t" * 40,
    )
    client = CLIBridgeLLMClient(settings, post=post)
    answer = client.generate(
        system="rules",
        messages=[{"role": "user", "content": build_request(meal_type, 2, PROFILE, [], [], [])}],
        output=model,
        max_tokens=100,
    )
    assert len(answer.options) == 2  # type: ignore[attr-defined]  # the answer is a model built at run time


def test_unknown_schema_exits_non_zero_like_a_cli_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    prompt = "header\n\n" + json.dumps({"title": "NoSuchModel", "type": "object"}) + "\n\nrest"
    code, out, err = _run(monkeypatch, capsys, prompt)
    assert code != 0
    envelope = json.loads(out)
    assert envelope["is_error"] is True
    assert "NoSuchModel" in err


@pytest.mark.parametrize(
    "text",
    [
        "",
        "--help",
        "--output-format text --model x",
        "$(touch /tmp/pwned); `id` | cat && rm -rf / ;",
        '{"title": "../../../etc/passwd"}',
        '{"title": "OptionBatch/../../x"}',
        "{not json",
        "[1, 2, 3]",
        '{"title": 5}',
    ],
)
def test_hostile_or_malformed_input_is_only_data(
    text: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, _ = _run(monkeypatch, capsys, text)
    assert code != 0


def test_stdin_is_the_only_input_the_arguments_are_ignored(tmp_path: Path) -> None:
    """Run as a real process with the registry's flags: they are not parsed."""
    args = ["-p", "--restricted", "--model", "sonnet", "--output-format", "json", "--bogus"]
    done = subprocess.run(
        [sys.executable, "-I", "-c", _LAUNCH, *args],
        input=_prompt(MealType.lunch, 2),
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin"},
        check=False,
    )
    assert done.returncode == 0
    assert json.loads(done.stdout)["is_error"] is False


_LAUNCH = (
    f"import sys; sys.path.insert(0, {str(lifecycle.REPO_ROOT / 'src')!r}); "
    "from agentbrowser.stub_cli import main; sys.exit(main())"
)


def test_the_stub_does_not_import_a_network_library() -> None:
    source = Path(stub_cli.__file__).read_text(encoding="utf-8")
    for word in ("socket", "http", "urllib", "requests", "subprocess"):
        assert f"import {word}" not in source
        assert f"from {word}" not in source


def test_unavailable_error_is_what_the_app_sees_for_an_unknown_schema(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A CLI-style failure surfaces as the app's 'unavailable' error, never as a result."""
    catalog = load_catalog()
    model = option_batch_model(catalog, 2)

    def post(path: str, body: bytes, headers: dict[str, str]) -> tuple[int, bytes]:
        code, out, _ = _run(monkeypatch, capsys, "nothing the stub knows")
        return 200, json.dumps({"exit_code": code, "stdout": out, "stderr": ""}).encode()

    settings = Settings(
        host="127.0.0.1",
        port=1,
        data_dir=Path("."),
        allowed_hosts=(),
        bridge_port=2,
        bridge_token="t" * 40,
    )
    with pytest.raises(LLMUnavailableError):
        CLIBridgeLLMClient(settings, post=post).generate(
            system="s", messages=[{"role": "user", "content": "x"}], output=model, max_tokens=10
        )
