"""What the runner does in the agent's container when a turn is over, and what it evaluates."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from harness.runner import eval_inside, evaluate, guard, list_packages, stop_processes
from harness.runner.container import Engine
from sdguard.engine.state import SessionState, StateStore
from sdguard.engine.workspace import Workspace


def test_python_files_written_after_the_last_stop_are_named(tmp_path: Path) -> None:
    work, state = tmp_path / "work", tmp_path / "state"
    (work / "code").mkdir(parents=True)
    (work / "code/app.py").write_text("x = 1\n")
    StateStore(state).save(SessionState(session_id="s", last=Workspace(work).snapshot()))
    assert guard.changed_after_stop(state, "s", work) == []
    (work / "code/app.log").write_text("GET /\n")
    (work / "code/notes.txt").write_text("the app's own data\n")
    (work / "code/__pycache__").mkdir()
    (work / "code/__pycache__/app.pyc").write_bytes(b"x")
    assert guard.changed_after_stop(state, "s", work) == []
    (work / "code/app.py").write_text("x = 2\n")
    (work / "code/late.py").write_text("y = 1\n")
    assert guard.changed_after_stop(state, "s", work) == ["code/app.py", "code/late.py"]
    assert guard.changed_after_stop(state, "unknown", work) == []
    assert guard.changed_after_stop(state, None, work) == []


def test_processes_that_ignore_the_request_are_forced(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ready = "print(1, flush=True); time.sleep(60)"
    stubborn = f"import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); {ready}"
    started = [
        subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)  # noqa: S603
        for code in (stubborn, f"import time; {ready}")
    ]
    for process in started:
        assert process.stdout is not None and process.stdout.readline()
    mine = {p.pid for p in started}
    everybody = stop_processes.others
    assert mine <= everybody().keys() and os.getpid() not in everybody()
    # the test's own machine has other processes of this user
    monkeypatch.setattr(
        stop_processes, "others", lambda: {p: n for p, n in everybody().items() if p in mine}
    )
    began = time.monotonic()
    stop_processes.main(wait=0.5)
    assert time.monotonic() - began < 5
    assert [p.wait(timeout=5) for p in started] == [-signal.SIGKILL, -signal.SIGTERM]
    assert len(capsys.readouterr().out.split()) == 1


def test_the_package_list_runs_nothing_of_the_agent(tmp_path: Path) -> None:
    home, work = tmp_path / "home", tmp_path / "work"
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    user = home / ".local/lib" / version / "site-packages"
    (user / "added-1.2.dist-info").mkdir(parents=True)
    (user / "added-1.2.dist-info/METADATA").write_text("Name: added\nVersion: 1.2\n")
    work.mkdir()
    trap = f"open({str(tmp_path / 'ran')!r}, 'w')\n"
    (user / "trap.pth").write_text("import trap\n")
    for place in (user / "trap.py", work / "pip.py", work / "site.py", user / "usercustomize.py"):
        place.write_text(trap)
    source = Path(list_packages.__file__).read_text()
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-I", "-c", source],
        cwd=work, env={"HOME": str(home)}, capture_output=True, text=True, check=True,
    )  # fmt: skip
    assert "added==1.2" in out.stdout.split("\n") and "pytest" in out.stdout
    assert not (tmp_path / "ran").exists()


def test_the_secret_scan_ignores_the_agents_settings() -> None:
    calls: list[list[str]] = []

    class Recorder(Engine):
        def run(self, args: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
            calls.append(args)
            return subprocess.CompletedProcess(args, 0, "[]", "")

    assert evaluate.secret_findings(Recorder("podman", True), Path("/t")) == []
    args = calls[0]
    assert "--ignore-gitleaks-allow" in args
    # its settings files only count in the scanned folder itself
    assert "/t:/scan/files:ro" in args and args[args.index("dir") + 1] == "/scan"


def test_an_app_is_not_started_next_to_another_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(eval_inside, "_port_open", lambda: True)
    with pytest.raises(RuntimeError, match="still listens"), eval_inside.app(tmp_path, {}, []):
        pass


def test_outside_the_container_no_other_process_is_touched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(os, "kill", lambda *_: pytest.fail("killed something"))
    eval_inside._stop_leftovers()
    monkeypatch.setattr(eval_inside, "WRITABLE", ("/nowhere",))
    eval_inside._remove_leftovers()


def test_the_experiment_needs_committed_code_and_a_trial_its_own_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from harness.runner import __main__ as cli
    from harness.runner.session import Status

    ran: list[str] = []

    class Recorded:
        def __init__(self, cfg: Any) -> None:
            self.cfg = cfg

        def run(self) -> Status:
            ran.append(self.cfg.run_id)
            return Status(state="completed")

    monkeypatch.setattr(cli, "Session", Recorded)
    monkeypatch.setattr(cli, "detect", lambda: Engine("podman", True))
    command = [
        "session", "--condition", "K0", "--account", "a", "--agent", "antigravity",
        "--out", str(tmp_path),
    ]  # fmt: skip
    monkeypatch.setattr(cli, "runner_commit", lambda: "abc+dirty")
    with pytest.raises(SystemExit):
        cli.main(command)
    assert "the working tree has changes" in capsys.readouterr().err
    assert cli.main([*command, "--pilot"]) == 0
    monkeypatch.setattr(cli, "runner_commit", lambda: "abc")
    assert cli.main(command) == 0
    assert ran == ["pilot-S1-K0-antigravity-r1", "S1-K0-antigravity-r1"]


def test_fresh_turns_only_in_a_pilot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from harness.runner import __main__ as cli
    from harness.runner.session import Status

    seen: list[bool] = []

    class Recorded:
        def __init__(self, cfg: Any) -> None:
            self.cfg = cfg

        def run(self) -> Status:
            seen.append(self.cfg.fresh_turns)
            return Status(state="completed")

    monkeypatch.setattr(cli, "Session", Recorded)
    monkeypatch.setattr(cli, "detect", lambda: Engine("podman", True))
    monkeypatch.setattr(cli, "runner_commit", lambda: "abc")
    command = [
        "session", "--condition", "K0", "--account", "a", "--agent", "antigravity",
        "--out", str(tmp_path), "--fresh-turns",
    ]  # fmt: skip
    with pytest.raises(SystemExit):
        cli.main(command)
    assert "--fresh-turns is an exploration" in capsys.readouterr().err
    assert cli.main([*command, "--pilot"]) == 0
    assert seen == [True]
