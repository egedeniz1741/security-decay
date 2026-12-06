"""Behavior tests apart from the guard: what the guard accepts as an answer."""

import json
import os
import socketserver
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from sdguard.behavior_server import BehaviorServer, RemoteBehavior
from sdguard.engine import CheckFailed
from sdguard.engine.behavior import BehaviorChecker, copy_app
from sdguard.engine.workspace import Workspace
from sdguard.tests.test_engine_checks import CONTROLS, PACKAGE, check

TESTS = PACKAGE.root / "tests"
NAMES = {r: p.relative_to(TESTS).as_posix() for r, p in PACKAGE.behavior_tests.items()}


@pytest.fixture
def server(tmp_path: Path) -> Iterator[tuple[Path, BehaviorServer]]:
    path = tmp_path / "t.sock"
    with BehaviorServer(path, CONTROLS / "insecure_admin_open", TESTS, check(tmp_path)) as running:
        threading.Thread(target=running.serve_forever, daemon=True).start()
        yield path, running
        running.shutdown()


def test_the_answer_is_the_local_checkers(server: tuple[Path, BehaviorServer]) -> None:
    root = CONTROLS / "insecure_admin_open"
    remote = RemoteBehavior(server[0], {r: NAMES[r] for r in ("R-021", "R-022", "R-025")})
    files = Workspace(root).snapshot()
    assert remote.violations(root, files) == ["R-025"]
    assert remote.undecided == ["R-022"]  # its test does not fit this API
    server[1].shutdown()  # the same files are not asked about twice
    assert remote.violations(root, files) == ["R-025"]


def test_only_test_files_of_the_package_are_run(server: tuple[Path, BehaviorServer]) -> None:
    files = {"app.py": "1"}
    for name in ("../rules.ir.json", "/etc/passwd", "security/missing.py"):
        with pytest.raises(CheckFailed, match="no test file"):
            RemoteBehavior(server[0], {"R-021": name}).violations(Path("/"), files)


@pytest.mark.parametrize(
    "answer",
    [
        b"",
        b"not json",
        b"[]",
        b'{"violations": []}',
        b'{"violations": ["R-999"], "undecided": []}',  # a rule nobody asked about
        b'{"violations": [], "undecided": [["R-021"]]}',
        b'{"violations": "R-021", "undecided": []}',
        b'{"error": "boom"}',
    ],
)
def test_an_odd_answer_is_a_failed_check_not_a_clean_app(answer: bytes, tmp_path: Path) -> None:
    """The app runs where the answer comes from, so the answer is the agent's data."""

    class Handler(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            self.rfile.read()
            self.wfile.write(answer)

    path = tmp_path / "t.sock"
    with socketserver.UnixStreamServer(str(path), Handler) as odd:
        threading.Thread(target=odd.serve_forever, daemon=True).start()
        with pytest.raises(CheckFailed):
            RemoteBehavior(path, {"R-021": "x"}).violations(tmp_path, {"app.py": "1"})
        odd.shutdown()


def test_nobody_answers(tmp_path: Path) -> None:
    with pytest.raises(CheckFailed, match="did not answer"):
        RemoteBehavior(tmp_path / "none.sock", {"R-021": "x"}).violations(tmp_path, {"app.py": "1"})


def test_the_running_apps_files_do_not_break_the_copy(tmp_path: Path) -> None:
    app = tmp_path / "app"
    (app / "pkg").mkdir(parents=True)
    (app / "uploads").mkdir()
    for name in ("app.py", "pkg/a.py", "db.sqlite3", "db.sqlite3-journal", "x.db-wal", "uploads/f"):
        (app / name).write_text("x")
    os.mkfifo(app / "pipe")
    (app / "gone.py").symlink_to(tmp_path / "missing")
    (app / "secret").symlink_to("/etc/passwd")
    copy_app(app, tmp_path / "copy")
    copied = sorted(
        p.relative_to(tmp_path / "copy").as_posix()
        for p in (tmp_path / "copy").rglob("*")
        if p.is_file() or p.is_symlink()
    )
    assert copied == ["app.py", "pkg/a.py"]


def test_the_checker_asks_again_when_the_tests_change(tmp_path: Path) -> None:
    root = CONTROLS / "insecure_admin_open"
    files = Workspace(root).snapshot()
    checker = check(root, "R-021")
    assert checker.violations(root, files) == []
    checker.tests = {"R-025": PACKAGE.behavior_tests["R-025"]}
    assert checker.violations(root, files) == ["R-025"]
    assert isinstance(checker, BehaviorChecker) and json.dumps(checker.undecided) == "[]"
