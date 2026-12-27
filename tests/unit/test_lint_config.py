"""The lint configuration in ``pyproject.toml`` does what the suppression audit needs.

Each case runs the repo's own configuration (never ``--select`` or ``--isolated``), so a case
fails when a rule family is dropped from ``pyproject.toml``. Later tasks add one row per family.
"""

import json
import subprocess
import sys
import tomllib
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
    pytest.param("try:\n    f()\nexcept OSError:\n    pass\n", "SIM105", 1, id="SIM105"),
    pytest.param("y = list(x for x in z)\n", "C400", 1, id="C4-C400"),
    pytest.param('s = "q"\nt = s.startswith("a") or s.startswith("b")\n', "PIE810", 2, id="PIE810"),
    pytest.param(
        "out = []\nfor v in range(3):\n    out.append(v * 2)\n", "PERF401", 3, id="PERF401"
    ),
    pytest.param('x = ["a" "b"]\n', "ISC004", 1, id="ISC004"),
    pytest.param("id = 1\n", "A001", 1, id="A001"),
    pytest.param("def f(id):\n    return id\n", "A002", 1, id="A002"),
]

CLEAN = [
    pytest.param("x = 1\n", id="clean"),
    pytest.param("import os  # noqa: F401\n", id="used-named-noqa"),
    pytest.param(
        'import pytest\n\nwith pytest.raises(ValueError, match="bad"):\n    pass\n',
        id="raises-with-match",
    ),
    pytest.param(
        "import contextlib\n\nwith contextlib.suppress(OSError):\n    print(1)\n",
        id="suppress-not-reported",
    ),
    pytest.param('x = [\n    (\n        "a"\n        "b"\n    ),\n]\n', id="parenthesized-concat"),
    pytest.param("def f(item_id):\n    return item_id\n", id="descriptive-name"),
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


def test_mypy_strict_flags_an_unannotated_test_function(tmp_path: Path) -> None:
    package = tmp_path / "sample_tests"
    package.mkdir()
    (package / "__init__.py").write_text("")
    sample = package / "test_sample.py"
    sample.write_text("def test_x(client):\n    assert client\n")
    proc = subprocess.run(
        [sys.executable, "-m", "mypy", "--config-file", "pyproject.toml", str(sample)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "no-untyped-def" in proc.stdout + proc.stderr


def test_mypy_files_include_tests() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["mypy"]
    assert "tests" in config["files"]
    assert "src" in config["files"]
    assert config["strict"] is True


def test_every_tests_directory_with_python_is_a_package() -> None:
    tests_dir = ROOT / "tests"
    missing = sorted(
        str(d.relative_to(ROOT))
        for d in {p.parent for p in tests_dir.rglob("*.py")}
        if "__pycache__" not in d.parts and not (d / "__init__.py").exists()
    )
    assert missing == [], f"add an __init__.py to: {missing}"


def test_tests_package_resolves_to_this_repository() -> None:
    import tests

    assert Path(tests.__file__ or "").resolve() == ROOT / "tests" / "__init__.py"


@pytest.mark.parametrize("path", ["src/bridge", "src/agentbrowser"])
def test_complexity_within_limit(path: str) -> None:
    # `--select` is deliberate: this checks the code (McCabe 10, ruff's default), not the config.
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--no-cache",
            "--select",
            "C901",
            "--output-format",
            "json",
            path,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 2:
        pytest.fail(f"ruff failed (exit 2): {proc.stderr}")
    findings = json.loads(proc.stdout)
    assert findings == [], "too complex: " + ", ".join(f["message"] for f in findings)


def _sample_with_ifs(count: int, def_comment: str = "") -> str:
    body = "".join(f"    if x == {n}:\n        y = {n}\n" for n in range(count))
    return f"def busy(x):{def_comment}\n    y = 0\n{body}    return y\n"


def test_complexity_over_the_limit_is_reported_and_names_the_function() -> None:
    findings = [f for f in ruff_codes(_sample_with_ifs(10)) if f["code"] == "C901"]
    assert len(findings) == 1, findings
    assert "busy" in findings[0]["message"]


def test_complexity_at_the_limit_is_not_reported() -> None:
    assert ruff_codes(_sample_with_ifs(9)) == []


def test_a_needed_noqa_c901_with_a_reason_is_not_reported() -> None:
    assert ruff_codes(_sample_with_ifs(10, "  # noqa: C901 - reason")) == []


def test_an_unneeded_noqa_c901_is_reported_as_ruf100() -> None:
    findings = ruff_codes("def f(x):  # noqa: C901 - reason\n    return x\n")
    assert [f["code"] for f in findings] == ["RUF100"], findings


def test_mccabe_max_complexity_is_ten() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["ruff"]["lint"]
    assert config["mccabe"]["max-complexity"] == 10
