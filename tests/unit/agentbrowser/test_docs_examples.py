"""docs/agent-browser.md and the templates agree with the code (#106): no browser needed."""

import json
import re
from pathlib import Path

import pytest

from agentbrowser import flow

ROOT = Path(__file__).resolve().parents[3]
DOC = ROOT / "docs" / "agent-browser.md"
MAKEFILE = ROOT / "Makefile"
BUG = ROOT / ".github" / "ISSUE_TEMPLATE" / "bug.yml"
PR_TEMPLATE = ROOT / ".github" / "pull_request_template.md"
WORKFLOW = ROOT / "docs" / "workflow.md"


def _make_targets() -> set[str]:
    return set(re.findall(r"^([a-z][a-z0-9-]*):", MAKEFILE.read_text(), re.MULTILINE))


def _doc_targets() -> set[str]:
    return set(re.findall(r"\bmake ([a-z][a-z0-9-]*)", DOC.read_text()))


def _json_blocks(text: str) -> list[str]:
    return re.findall(r"```json\n(.*?)```", text, re.DOTALL)


def _bug_steps_value() -> str:
    text = BUG.read_text()
    block = re.search(r"- type: textarea\n\s+id: steps\n(.*?)(?=\n  - type:|\Z)", text, re.DOTALL)
    assert block, "bug.yml has no textarea with id steps"
    assert re.search(r"render: json\b", block.group(1)), "steps must have render: json"
    value = re.search(r"value: '(.*)'\s*$", block.group(1), re.MULTILINE)
    assert value, "steps must be pre-filled with a single-quoted value"
    return value.group(1).replace("''", "'")


def test_the_doc_names_the_make_targets() -> None:
    assert {"browser-install", "app-up", "app-down", "browse", "e2e"} <= _doc_targets()


@pytest.mark.parametrize("target", sorted(_doc_targets()))
def test_every_make_target_in_the_doc_exists_and_is_tested(target: str) -> None:
    assert target in _make_targets(), f"docs/agent-browser.md names make {target}, not in Makefile"
    this = Path(__file__).resolve()
    tests = [p for p in (ROOT / "tests").rglob("*") if p.suffix in {".py", ".sh"} and p != this]
    pattern = re.compile(rf"\b{re.escape(target)}\b")
    assert any(pattern.search(p.read_text()) for p in tests), f"no test mentions {target}"


def test_the_worked_example_loads_with_the_strict_rules(tmp_path: Path) -> None:
    text = DOC.read_text()
    section = text.split("## The flow format", 1)[1].split("\n## ", 1)[0]
    blocks = _json_blocks(section)
    assert blocks, "the flow format section has a json example"
    path = tmp_path / "worked-example.json"
    path.write_text(blocks[0])
    loaded = flow.load(path, strict=True)
    assert loaded.proves
    assert len(loaded.steps) >= 3


def test_the_bug_template_steps_load_as_a_steps_file_unchanged(tmp_path: Path) -> None:
    value = _bug_steps_value()
    assert json.loads(value) == {"viewport": "360x640", "steps": [{"goto": "/"}]}
    path = tmp_path / "bug-report.json"
    path.write_text(value)
    assert flow.load(path).steps[0].goto == "/"


def test_the_bug_template_is_a_bug_form() -> None:
    text = BUG.read_text()
    assert 'labels: ["type:bug"]' in text
    for field_id in ("page", "viewport", "steps", "expected", "actual"):
        assert re.search(rf"id: {field_id}\b", text), field_id


def test_the_pr_template_has_the_user_visible_behaviour_section() -> None:
    text = PR_TEMPLATE.read_text()
    assert "## User-visible behaviour" in text
    assert "no user-visible change" in text
    assert "make e2e" in text


def test_workflow_links_the_doc() -> None:
    assert "agent-browser.md" in WORKFLOW.read_text()
