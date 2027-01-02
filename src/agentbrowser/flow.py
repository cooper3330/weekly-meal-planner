"""Flow files for the agent browser (ADR 0028): pydantic models and a loader.

Plain Python on purpose: no Playwright import here, so flows are validated in ``make check`` and
an invalid flow is rejected before any browser starts.
"""

import json
import re
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, model_validator

from agentbrowser.evidence import NAME_PATTERN

MAX_STEPS = 40
RESERVED_NAME = "walk"  # the evidence bundle keeps the feature walk in walk/
CRITERION = r"^AC-[0-9]+[a-z]?$"
VIEWPORT = r"^[0-9]{2,4}x[0-9]{2,4}$"  # the same string as ADR 0030's evidence publisher
STEP_KINDS = (
    "goto",
    "click",
    "fill",
    "select",
    "press",
    "expect_text",
    "expect_no_text",
    "expect",
)


class FlowError(ValueError):
    """A flow file is missing, not JSON, or does not match the schema."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Proves(_Strict):
    issue: StrictInt = Field(gt=0)
    criteria: list[Annotated[str, Field(pattern=CRITERION)]] = Field(min_length=1)


class Locator(_Strict):
    """An element by accessible role and name, by label, or by visible text; never CSS."""

    role: str | None = Field(default=None, min_length=1)
    name: str | None = Field(default=None, min_length=1)
    label: str | None = Field(default=None, min_length=1)
    text: str | None = Field(default=None, min_length=1)
    value: str | None = None  # fill and select only; checked by Step

    @model_validator(mode="after")
    def _one_form(self) -> Self:
        by_role = self.role is not None or self.name is not None
        forms = [by_role, self.label is not None, self.text is not None]
        if sum(forms) != 1:
            raise ValueError("a locator is exactly one of {role, name}, {label} or {text}")
        if by_role and (self.role is None or self.name is None):
            raise ValueError("a role locator needs both role and name")
        return self

    def describe(self) -> str:
        if self.role is not None:
            return f"{self.role} named {self.name!r}"
        if self.label is not None:
            return f"field labelled {self.label!r}"
        return f"text {self.text!r}"


class Step(_Strict):
    goto: str | None = None
    click: Locator | None = None
    fill: Locator | None = None
    select: Locator | None = None
    press: str | None = Field(default=None, min_length=1)
    expect_text: str | None = Field(default=None, min_length=1)
    expect_no_text: str | None = Field(default=None, min_length=1)
    expect: Locator | None = None  # visible within the bounded wait
    shows: str | None = Field(default=None, pattern=CRITERION)
    # The one HTTP error status this step is meant to provoke (a form the app rejects). Only a
    # step that makes a request may name it; every other 4xx or 5xx still fails the flow.
    expect_status: int | None = Field(default=None, ge=400, le=599, strict=True)

    @model_validator(mode="after")
    def _one_kind(self) -> Self:
        kinds = [k for k in STEP_KINDS if getattr(self, k) is not None]
        if len(kinds) != 1:
            raise ValueError(f"a step has exactly one of {', '.join(STEP_KINDS)}; got {kinds}")
        kind = kinds[0]
        if self.expect_status is not None and kind not in ("goto", "click", "press"):
            raise ValueError(f"expect_status goes on a goto, click or press step, not {kind}")
        if kind == "goto":
            path = self.goto or ""
            if not path.startswith("/") or path.startswith("//") or "\\" in path:
                raise ValueError(f"goto must be a path starting with a single '/', got {path!r}")
        if kind in ("fill", "select"):
            locator = getattr(self, kind)
            if locator.value is None:
                raise ValueError(f"{kind} needs a value")
        elif kind in ("click", "expect"):
            locator = getattr(self, kind)
            if locator.value is not None:
                raise ValueError(f"{kind} takes no value")
        return self

    @property
    def kind(self) -> str:
        return next(k for k in STEP_KINDS if getattr(self, k) is not None)


class Flow(_Strict):
    proves: list[Proves] = Field(default_factory=list)
    mode: Literal["demo", "wired"] = "demo"
    scenario: str = Field(default="profile", min_length=1)
    viewport: str = Field(default="360x640", pattern=VIEWPORT)
    steps: list[Step] = Field(min_length=1, max_length=MAX_STEPS)

    @model_validator(mode="after")
    def _shows_are_declared(self) -> Self:
        declared = {c for p in self.proves for c in p.criteria}
        for number, step in enumerate(self.steps, 1):
            if step.shows is None or step.shows in declared:
                continue
            if not declared:
                raise ValueError(
                    f"step {number} shows {step.shows}, but the flow has no proves to declare it"
                )
            raise ValueError(
                f"step {number} shows {step.shows}, which proves does not declare "
                f"(declared: {', '.join(sorted(declared))})"
            )
        return self

    @property
    def width(self) -> int:
        return int(self.viewport.split("x")[0])

    @property
    def height(self) -> int:
        return int(self.viewport.split("x")[1])


def _format(exc: ValidationError) -> str:
    lines = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err["loc"]) or "(flow)"
        lines.append(f"{loc}: {err['msg']}")
    return "\n".join(lines)


def load(path: Path, strict: bool = False) -> Flow:
    """Read and validate a flow file. ``strict`` (tests/flows/) requires ``proves``.

    The file name, without ``.json``, must match ``NAME_PATTERN`` and not be ``walk``: it names the
    flow's directory in the evidence bundle (ADR 0030, change 5).
    """
    stem = Path(path).name.removesuffix(".json")
    if not re.fullmatch(NAME_PATTERN, stem) or stem == RESERVED_NAME:
        raise FlowError(
            f"{path}: invalid flow file name {Path(path).name!r}: the name without .json must "
            f"match {NAME_PATTERN} and not be {RESERVED_NAME!r}"
        )
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise FlowError(f"{path}: cannot read flow file: {exc.strerror or exc}") from exc
    except ValueError as exc:
        raise FlowError(f"{path}: not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise FlowError(f"{path}: a flow must be a JSON object")
    data: dict[str, Any] = raw
    try:
        flow = Flow.model_validate(data)
    except ValidationError as exc:
        raise FlowError(f"{path}: invalid flow\n{_format(exc)}") from exc
    if strict and not flow.proves:
        raise FlowError(f"{path}: invalid flow\nproves: required for flows in tests/flows/")
    return flow


def _num(criterion: str) -> tuple[int, str]:
    """Sort key for ``AC-<digits>[<letter>]``: by number, then by letter (AC-1, AC-1a, AC-2)."""
    match = re.fullmatch(r"AC-([0-9]+)([a-z]?)", criterion)
    return (int(match[1]), match[2]) if match else (0, criterion)


def coverage(flows: dict[str, Flow]) -> list[dict[str, Any]]:
    """One entry per (issue, criterion) with the names of the flows that declare it, once each."""
    found: dict[tuple[int, str], set[str]] = {}
    for name, flow in flows.items():
        for item in flow.proves:
            for criterion in item.criteria:
                found.setdefault((item.issue, criterion), set()).add(name)
    keys = sorted(found, key=lambda k: (k[0], _num(k[1])))
    return [{"issue": i, "criterion": c, "flows": sorted(found[(i, c)])} for i, c in keys]


def coverage_lines(entries: list[dict[str, Any]]) -> list[str]:
    return [f"#{e['issue']} {e['criterion']}: {', '.join(e['flows'])}" for e in entries]
