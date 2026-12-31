"""Wired mode in the lifecycle (#145): the temporary HOME, the seeded data, the environment."""

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from agentbrowser import lifecycle
from mealplanner.app import DB_FILENAME
from mealplanner.db import connect
from mealplanner.demo import DEMO_OWNER
from mealplanner.profile.store import get_current_profile
from tests.unit.agentbrowser.test_lifecycle import STUB_EXIT, STUB_OK, _factory, _tmp_dirs

PROMPT = (
    "Reply with JSON.\n\n"
    + json.dumps({"title": "OptionBatch", "properties": {"options": {"minItems": 1}}})
    + "\n\nPropose exactly 1 lunch options.\n"
)


@pytest.fixture
def state_dir(tmp_path: Path) -> Path:
    return tmp_path / "state"


@pytest.fixture(autouse=True)
def cleanup(state_dir: Path) -> object:
    yield
    for f in list(state_dir.glob("*.json")) if state_dir.exists() else []:
        lifecycle.stop(f.stem, state_dir=state_dir, grace=1)


def test_prepare_wired_makes_an_executable_claude_that_runs_the_stub(tmp_path: Path) -> None:
    lifecycle.prepare_wired(tmp_path, "profile")
    claude = tmp_path / "home" / ".local" / "bin" / "claude"
    assert claude.is_file()
    assert claude.stat().st_mode & stat.S_IXUSR
    assert claude.read_text(encoding="utf-8").startswith(f"#!{sys.executable}\n")
    # Run it the way the bridge does: nothing but its own small environment and stdin.
    done = subprocess.run(
        [str(claude), "-p", "--output-format", "json"],
        input=PROMPT,
        capture_output=True,
        text=True,
        env={"HOME": str(tmp_path / "home"), "PATH": "/usr/bin:/bin"},
        cwd=tmp_path,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    envelope = json.loads(done.stdout)
    assert envelope["is_error"] is False
    assert json.loads(envelope["result"])["options"][0]["name"] == "Lemon chicken and rice"


def test_prepare_wired_seeds_the_scenario_into_the_data_directory(tmp_path: Path) -> None:
    lifecycle.prepare_wired(tmp_path, "profile")
    conn = connect(tmp_path / "data" / DB_FILENAME)
    try:
        assert get_current_profile(conn, 1) is not None
    finally:
        conn.close()


def test_an_empty_scenario_seeds_no_profile(tmp_path: Path) -> None:
    lifecycle.prepare_wired(tmp_path, "empty")
    conn = connect(tmp_path / "data" / DB_FILENAME)
    try:
        assert get_current_profile(conn, 1) is None
    finally:
        conn.close()


def test_an_unknown_scenario_is_a_lifecycle_error(tmp_path: Path) -> None:
    with pytest.raises(lifecycle.LifecycleError, match="nope"):
        lifecycle.prepare_wired(tmp_path, "nope")


def test_wired_env_turns_photos_off(tmp_path: Path) -> None:
    env = lifecycle.wired_env(4321, tmp_path, {"PATH": "/usr/bin", "MEALPLANNER_PHOTOS": "on"})
    assert env["MEALPLANNER_PHOTOS"] == "off"


def test_wired_env_points_the_supervisor_at_the_temporary_directories(tmp_path: Path) -> None:
    base = {
        "PATH": "/usr/bin",
        "HOME": "/home/real",
        "ANTHROPIC_API_KEY": "sk-secret",
        "MEALPLANNER_DEV_LOGIN": "someone@example.test",
        "MEALPLANNER_BRIDGE_PORT": "1",
        "MEALPLANNER_BRIDGE_TOKEN": "x" * 40,
        "MEALPLANNER_HOST": "0.0.0.0",
        "CLAUDE_CONFIG_DIR": "/home/real/.claude",
    }
    env = lifecycle.wired_env(4321, tmp_path, base)
    assert env["HOME"] == str(tmp_path / "home")
    assert env["MEALPLANNER_PORT"] == "4321"
    assert env["MEALPLANNER_DATA_DIR"] == str(tmp_path / "data")
    assert env["MEALPLANNER_OWNER_LOGIN"] == DEMO_OWNER
    assert env["MEALPLANNER_HOST"] == "127.0.0.1"
    assert env["PYTHONPATH"] == str(lifecycle.REPO_ROOT / "src")
    assert env["PATH"] == "/usr/bin"
    for dropped in (
        "ANTHROPIC_API_KEY",
        "MEALPLANNER_DEV_LOGIN",
        "MEALPLANNER_BRIDGE_PORT",
        "MEALPLANNER_BRIDGE_TOKEN",
        "CLAUDE_CONFIG_DIR",
    ):
        assert dropped not in env


def test_wired_command_runs_the_real_supervisor_and_names_the_directory(tmp_path: Path) -> None:
    command = lifecycle.wired_command(4321, tmp_path, "profile")
    assert command[:3] == [sys.executable, "-m", "bridge.supervisor"]
    assert str(tmp_path) in command[3:]  # how stop recognises its own process


def test_unknown_mode_is_still_rejected(state_dir: Path) -> None:
    with pytest.raises(lifecycle.LifecycleError, match="mode"):
        lifecycle.start("m", "profile", "bogus", state_dir=state_dir)


def test_wired_start_and_stop_leave_nothing_behind(tmp_path: Path, state_dir: Path) -> None:
    before = _tmp_dirs()
    handle = lifecycle.start(
        "w",
        "profile",
        "wired",
        command=_factory(tmp_path, STUB_OK),
        state_dir=state_dir,
        timeout=10,
    )
    assert (handle.data_dir / "home" / ".local" / "bin" / "claude").is_file()
    assert (handle.data_dir / "data" / DB_FILENAME).is_file()
    lifecycle.stop("w", state_dir=state_dir, grace=2)
    assert not handle.data_dir.exists()
    assert _tmp_dirs() <= before
    with pytest.raises(ProcessLookupError):
        os.killpg(handle.pid, 0)


def test_a_wired_start_that_fails_removes_the_home_and_the_data(
    tmp_path: Path, state_dir: Path
) -> None:
    before = _tmp_dirs()
    with pytest.raises(lifecycle.LifecycleError, match="exited"):
        lifecycle.start(
            "wx",
            "profile",
            "wired",
            command=_factory(tmp_path, STUB_EXIT),
            state_dir=state_dir,
            timeout=5,
        )
    assert _tmp_dirs() <= before
    assert not (state_dir / "wx.json").exists()


def test_a_wired_start_with_an_unknown_scenario_fails_and_leaves_nothing(
    tmp_path: Path, state_dir: Path
) -> None:
    before = _tmp_dirs()
    with pytest.raises(lifecycle.LifecycleError, match="nope"):
        lifecycle.start("wn", "nope", "wired", state_dir=state_dir)
    assert _tmp_dirs() <= before
