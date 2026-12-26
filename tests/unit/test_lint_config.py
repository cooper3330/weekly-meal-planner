"""The lint configuration in ``pyproject.toml`` does what the suppression audit needs.

Each case runs the repo's own configuration (never ``--select`` or ``--isolated``), so a case
fails when a rule family is dropped from ``pyproject.toml``. Later tasks add one row per family.
"""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]


def ruff_codes(source: str) -> list[dict[str, Any]]:
    """Ruff's findings for ``source``, linted as ``src/lint_sample.py`` with the repo config."""
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--no-cache",
            "--output-format",
            "json",
            "--stdin-filename",
            "src/lint_sample.py",
            "-",
        ],
        input=source,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 2:
        pytest.fail(f"ruff failed (exit 2): {proc.stderr}")
    try:
        findings = json.loads(proc.stdout)
    except json.JSONDecodeError:
        pytest.fail(f"ruff gave non-JSON output: {proc.stdout!r}; stderr: {proc.stderr}")
    assert isinstance(findings, list)
    return findings


# (source, expected code, expected row)
POSITIVE = [
    pytest.param("a = 1\nb = 2\nx = 1  # noqa: E501\n", "RUF100", 3, id="RUF100-unused-noqa"),
    pytest.param("x = 1  # noqa: S608\n", "RUF100", 1, id="RUF100-disabled-rule"),
    pytest.param("x = 1  # noqa\n", "PGH004", 1, id="PGH004-blanket-noqa"),
    pytest.param('x: int = "a"  # type: ignore\n', "PGH003", 1, id="PGH003-bare-type-ignore"),
    pytest.param("def test_x():\n    assert a and b\n", "PT018", 2, id="PT018-compound-assert"),
    pytest.param(
        "import pytest\n\nwith pytest.raises(ValueError):\n    pass\n",
        "PT011",
        3,
        id="PT011-broad-raises",
    ),
]

CLEAN = [
    pytest.param("x = 1\n", id="clean"),
    pytest.param("import os  # noqa: F401\n", id="used-named-noqa"),
    pytest.param(
        'import pytest\n\nwith pytest.raises(ValueError, match="bad"):\n    pass\n',
        id="raises-with-match",
    ),
]


@pytest.mark.parametrize(("source", "code", "row"), POSITIVE)
def test_rule_is_reported(source: str, code: str, row: int) -> None:
    findings = ruff_codes(source)
    assert any(f["code"] == code and f["location"]["row"] == row for f in findings), findings


@pytest.mark.parametrize("source", CLEAN)
def test_clean_sample_has_no_findings(source: str) -> None:
    assert ruff_codes(source) == []


def test_mypy_requires_a_code_on_type_ignore(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    sample.write_text('x: int = "a"  # type: ignore\n')
    proc = subprocess.run(
        [sys.executable, "-m", "mypy", "--config-file", "pyproject.toml", str(sample)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "ignore-without-code" in proc.stdout + proc.stderr
