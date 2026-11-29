"""A stand-in for the Claude CLI in wired mode (ADR 0028, #145).

The bridge runs the registered ``claude`` program with the rendered prompt on standard input.
Here the program is this module: it reads standard input (the arguments are ignored), finds which
output schema the prompt asks for, and prints what ``claude -p --output-format json`` prints, with
the canned answer from ``src/mealplanner/demo/llm/<SchemaTitle>.json`` as the ``result``. An
unknown schema ends like a CLI error: an error envelope and a non-zero exit status.

Standard library only: it never opens a socket, starts a process or reads anything but its own
canned files. The prompt is data; nothing in it is run, formatted into a path unchecked, or
trusted.
"""

import json
import re
import sys
from pathlib import Path
from typing import Any

LLM_DIR = Path(__file__).resolve().parents[1] / "mealplanner" / "demo" / "llm"
_TITLE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
_ASKS = re.compile(r"Propose exactly [0-9]+ (lunch|dinner) options")
_MAX_INPUT = 1_000_000


class StubError(Exception):
    """The stub cannot answer this prompt."""


def _schema(prompt: str) -> dict[str, Any]:
    """The first line that is a JSON object with a title: the schema the header carries."""
    for line in prompt.splitlines():
        text = line.strip()
        if not text.startswith("{"):
            continue
        try:
            found = json.loads(text)
        except ValueError:
            continue
        if isinstance(found, dict) and isinstance(found.get("title"), str):
            return found
    raise StubError("the prompt names no output schema")


def _fit(canned: Any, prompt: str, schema: dict[str, Any]) -> Any:
    """Pick the options for the meal type asked for, as many as the schema requires."""
    if not isinstance(canned, dict) or not isinstance(canned.get("options"), list):
        return canned
    options: list[Any] = canned["options"]
    asked = _ASKS.search(prompt)
    if asked is not None:
        kind = asked.group(1)
        options = [o for o in options if isinstance(o, dict) and kind in o.get("tags", [])]
    spec = schema.get("properties", {}).get("options", {})
    count = spec.get("minItems") if isinstance(spec, dict) else None
    if isinstance(count, int) and not isinstance(count, bool):
        if len(options) < count:
            raise StubError("the canned answer has too few options for this request")
        options = options[:count]
    return {**canned, "options": options}


def answer(prompt: str) -> str:
    """The canned JSON text for the schema ``prompt`` asks for; raises ``StubError``."""
    schema = _schema(prompt)
    title = schema["title"]
    if not _TITLE.fullmatch(title):
        raise StubError("the schema title is not a model name")
    path = LLM_DIR / f"{title}.json"
    if not path.is_file():
        raise StubError(f"no canned answer for {title}")
    try:
        canned = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise StubError(f"the canned answer for {title} is unreadable") from exc
    return json.dumps(_fit(canned, prompt, schema))


def _envelope(result: str, *, is_error: bool) -> str:
    return json.dumps(
        {
            "type": "result",
            "subtype": "error_during_execution" if is_error else "success",
            "is_error": is_error,
            "result": result,
            "num_turns": 1,
            "session_id": "stub",
        }
    )


def main() -> int:
    prompt = sys.stdin.read(_MAX_INPUT)
    try:
        result = answer(prompt)
    except StubError as exc:
        print(f"stub claude: {exc}", file=sys.stderr)
        print(_envelope(f"stub claude: {exc}", is_error=True))
        return 1
    print(_envelope(result, is_error=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
