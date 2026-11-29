"""The wired flow (#145): the real supervisor, bridge and app, with the stub in place of the CLI.

Excluded from `make check` (needs Chromium; `make browser-install`). Run with:
`uv run pytest tests/e2e/test_wired.py -o addopts=`
"""

import http.client
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest

from agentbrowser import lifecycle, runner
from mealplanner.demo import DEMO_OWNER

WIRED_SLATE = lifecycle.REPO_ROOT / "tests" / "flows" / "wired-slate.json"
BRIDGE_PORT_VAR = "MEALPLANNER_BRIDGE_PORT"
IDENTITY = {"Tailscale-User-Login": DEMO_OWNER}


def _descendants(root: int) -> list[int]:
    """The pids below ``root`` (the supervisor), from one process listing."""
    listing = subprocess.run(
        ["ps", "-eo", "pid=,ppid="], capture_output=True, text=True, check=True
    ).stdout
    children: dict[int, list[int]] = {}
    for line in listing.splitlines():
        pid, ppid = (int(x) for x in line.split())
        children.setdefault(ppid, []).append(pid)
    found: list[int] = []
    queue = [root]
    while queue:
        for child in children.get(queue.pop(), []):
            found.append(child)
            queue.append(child)
    return found


def _bridge_port(supervisor: int) -> int:
    """The bridge's port, read from its environment only; it is never printed."""
    for pid in _descendants(supervisor):
        try:
            raw = Path(f"/proc/{pid}/environ").read_bytes()
        except OSError:
            continue
        for item in raw.split(b"\0"):
            name, _, value = item.partition(b"=")
            if name.decode(errors="replace") == BRIDGE_PORT_VAR and value.isdigit():
                return int(value)
    raise AssertionError("the supervisor has no child with a bridge port")


def _status(
    port: int, method: str, path: str, headers: dict[str, str], body: bytes | None = None
) -> int:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, path, body=body, headers=headers)
        return conn.getresponse().status
    finally:
        conn.close()


class Recording:
    """The real lifecycle, remembering every process group it started or that stayed under it."""

    def __init__(self) -> None:
        self.handles: list[lifecycle.AppHandle] = []
        self.groups: set[int] = set()

    def start(self, name: str, scenario: str, mode: str = "demo") -> lifecycle.AppHandle:
        handle = lifecycle.start(name, scenario, mode)
        self.handles.append(handle)
        self.groups.add(handle.pid)
        return handle

    def stop(self, name: str) -> None:
        for handle in self.handles:
            self.groups.update(_descendants(handle.pid))  # each child leads its own group
        lifecycle.stop(name)


def _group_gone(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return True
    return False


def _assert_nothing_left(rec: Recording) -> None:
    assert rec.groups
    for pgid in rec.groups:
        assert _group_gone(pgid), f"process group {pgid} is still alive"
    for handle in rec.handles:
        assert not handle.data_dir.exists()


@pytest.fixture
def scratch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Point ``tempfile`` at an empty directory so leftovers are visible."""
    scratch = tmp_path / "tmp"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    return scratch


def test_the_wired_flow_shows_the_stubs_answer_and_leaves_nothing(
    scratch: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from agentbrowser import driver

    rec = Recording()
    api: Any = rec
    code = runner.run(WIRED_SLATE, tmp_path / "out", lifecycle_api=api, driver_api=driver)
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert "PASS wired-slate" in captured.out
    _assert_nothing_left(rec)
    assert list(scratch.iterdir()) == []


def test_every_access_check_is_on_in_the_wired_setup(scratch: Path) -> None:
    handle = lifecycle.start("wired-checks", "profile", "wired")
    try:
        app = handle.port
        # Host
        assert _status(app, "GET", "/", {**IDENTITY, "Host": "evil.example"}) == 400
        # CSRF: a cross-site form post
        post = {**IDENTITY, "Sec-Fetch-Site": "cross-site"}
        assert _status(app, "POST", "/plan/generate", post, b"lunch_count=1") == 403
        # Identity
        assert _status(app, "GET", "/", {}) == 403
        assert _status(app, "GET", "/", IDENTITY) == 200
        # The bridge, directly, without its token
        bridge = _bridge_port(handle.pid)
        headers = {"Host": f"127.0.0.1:{bridge}", "Content-Type": "application/json"}
        body = b'{"command": "claude", "input": "hello"}'
        assert _status(bridge, "POST", "/v1/run", headers, body) == 401
        assert _status(bridge, "GET", "/healthz", {"Host": f"127.0.0.1:{bridge}"}) == 401
    finally:
        lifecycle.stop("wired-checks")
    assert not handle.data_dir.exists()


def test_a_failing_wired_flow_still_leaves_nothing(
    scratch: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from agentbrowser import driver

    broken = tmp_path / "wired-broken.json"
    broken.write_text(
        '{"mode": "wired", "scenario": "profile", "steps": ['
        '{"goto": "/"}, {"expect_text": "text the page never shows"}]}'
    )
    rec = Recording()
    api: Any = rec
    assert runner.run(broken, tmp_path / "out", lifecycle_api=api, driver_api=driver) == 1
    assert "FAIL wired-broken" in capsys.readouterr().err
    _assert_nothing_left(rec)
    assert list(scratch.iterdir()) == []
