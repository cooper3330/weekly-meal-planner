"""ADR 0030's publisher rules, written out for the tests (#173).

The evidence publisher (#175) validates the downloaded bundle against these rules. ``problems``
applies them to a bundle the runner wrote, so a drift between the runner and the publisher shows
up here. The numbers and patterns are copied from the ADR on purpose: a test that imported the
runner's constants would agree with itself.
"""

import json
import re
from pathlib import Path
from typing import Any

NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
PNG_FILE = re.compile(r"^([0-9]{2}-[a-z_]+(--AC-[0-9]+[a-z]?)?|final-full)\.png$")
KIND = re.compile(r"^[a-z_]+$")
CRITERION = re.compile(r"^AC-[0-9]+[a-z]?$")
VIEWPORT = re.compile(r"^[0-9]{2,4}x[0-9]{2,4}$")
CHECK_NAME = re.compile(r"^[a-z0-9_]{1,64}$")
STATUS = ("passed", "failed")
LIMITS = ("time", "screenshots", "bytes")
PNG_SIGNATURE = bytes.fromhex("89504e470d0a1a0a")
MAX_PNG_BYTES = 1_048_576
MAX_PNGS = 400
MAX_TOTAL_BYTES = 62_914_560


def png_path_problem(path: str) -> str | None:
    """None when ``path`` is ``<flow>/<file>`` or ``walk/<feature>/<file>`` with valid names."""
    parts = path.split("/")
    if len(parts) == 2:
        folder, file = parts
        if not NAME.fullmatch(folder) or folder == "walk":
            return f"{path}: bad flow name"
    elif len(parts) == 3 and parts[0] == "walk":
        folder, file = parts[1], parts[2]
        if not NAME.fullmatch(folder):
            return f"{path}: bad feature name"
    else:
        return f"{path}: not <flow>/<file> or walk/<feature>/<file>"
    if not PNG_FILE.fullmatch(file):
        return f"{path}: bad file name"
    return None


def _pngs(bundle: Path) -> list[Path]:
    return sorted(p for p in bundle.rglob("*") if p.is_file() and p.suffix == ".png")


def _need(out: list[str], ok: bool, what: str) -> None:
    if not ok:
        out.append(what)


def _shot(out: list[str], pngs: set[str], value: Any, where: str) -> None:
    _need(
        out, value is None or value in pngs, f"{where}: screenshot {value!r} is not in the bundle"
    )


def _status(out: list[str], value: Any, where: str) -> None:
    _need(out, value in STATUS, f"{where}: status {value!r}")


def _step_problems(out: list[str], pngs: set[str], entry: dict[str, Any], where: str) -> None:
    for number, step in enumerate(entry["steps"], 1):
        at = f"{where}.steps[{number}]"
        _need(out, bool(KIND.fullmatch(step["kind"])), f"{at}: kind")
        _status(out, step["status"], at)
        _need(
            out,
            step["shows"] is None or bool(CRITERION.fullmatch(step["shows"])),
            f"{at}: shows",
        )
        _shot(out, pngs, step["screenshot"], at)


def _check_problems(out: list[str], pngs: set[str], entry: dict[str, Any], where: str) -> None:
    for page in entry["checks"]:
        _status(out, page["status"], f"{where}.checks")
        _shot(out, pngs, page["screenshot"], f"{where}.checks")
        for check in page["checks"]:
            _need(out, bool(CHECK_NAME.fullmatch(check["check"])), f"{where}: check name")
            _status(out, check["status"], f"{where}.checks.{check['check']}")


def _entry_problems(out: list[str], pngs: set[str], section: str, entry: dict[str, Any]) -> None:
    key = "name" if section == "flows" else "feature"
    where = f"{section}.{entry[key]}"
    _need(out, bool(NAME.fullmatch(entry[key])), f"{where}: name")
    _status(out, entry["status"], where)
    _need(out, bool(VIEWPORT.fullmatch(str(entry["viewport"]))), f"{where}: viewport")
    for item in entry.get("proves", []):
        _need(out, isinstance(item["issue"], int) and item["issue"] >= 0, f"{where}: proves.issue")
        for criterion in item["criteria"]:
            _need(out, bool(CRITERION.fullmatch(criterion)), f"{where}: proves {criterion!r}")
    _step_problems(out, pngs, entry, where)
    _check_problems(out, pngs, entry, where)


def _oversized_problems(out: list[str], summary: dict[str, Any]) -> None:
    for item in summary["oversized"]:
        problem = png_path_problem(item["path"])
        _need(out, problem is None, problem or "")
        _need(out, isinstance(item["bytes"], int) and item["bytes"] > 0, "oversized.bytes")


def _cut_off_problems(out: list[str], summary: dict[str, Any]) -> None:
    cut = summary.get("cut_off")
    if cut is not None:
        _need(out, cut["limit"] in LIMITS, f"cut_off.limit {cut['limit']!r}")
        _need(
            out,
            isinstance(cut["after_flows"], int) and cut["after_flows"] >= 0,
            "cut_off.after_flows",
        )


def _summary_problems(summary: dict[str, Any], pngs: set[str]) -> list[str]:
    out: list[str] = []
    _need(out, bool(VIEWPORT.fullmatch(str(summary.get("viewport")))), "viewport")
    entries = [("flows", f) for f in summary["flows"]] + [("walk", w) for w in summary["walk"]]
    for section, entry in entries:
        _entry_problems(out, pngs, section, entry)
    _oversized_problems(out, summary)
    _cut_off_problems(out, summary)
    return out


def problems(bundle: Path) -> list[str]:
    """Every way ``bundle`` breaks the publisher's rules (an empty list means it is accepted)."""
    out: list[str] = []
    pngs = _pngs(bundle)
    total = 0
    names: set[str] = set()
    for path in pngs:
        rel = path.relative_to(bundle).as_posix()
        names.add(rel)
        problem = png_path_problem(rel)
        if problem:
            out.append(problem)
        data = path.read_bytes()
        total += len(data)
        if not data.startswith(PNG_SIGNATURE):
            out.append(f"{rel}: not a PNG")
        if len(data) > MAX_PNG_BYTES:
            out.append(f"{rel}: {len(data)} bytes, over 1 MB")
    if len(pngs) > MAX_PNGS:
        out.append(f"{len(pngs)} PNGs, over {MAX_PNGS}")
    if total > MAX_TOTAL_BYTES:
        out.append(f"{total} PNG bytes, over 60 MB")
    summary_file = bundle / "summary.json"
    if not summary_file.is_file():
        return [*out, "no summary.json"]
    out.extend(_summary_problems(json.loads(summary_file.read_text()), names))
    return out
