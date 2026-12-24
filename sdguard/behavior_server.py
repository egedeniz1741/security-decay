"""Behavior tests in a container of their own.

A compiled behavior test starts the agent's app, so it runs the agent's code. In the guard's own
container that code could lower the ledger's marks, rewrite the hook log and copy the rules to where
the agent can read them (shown on 4 December 2026). Here it finds the workspace (read-only), the
tests and a socket that only the guard uses, and there is no network.

    sdguard behavior --socket /run/sdguard-tests/tests.sock --tests <folder> --workspace /work
    sdguard serve --behavior-socket /run/sdguard-tests/tests.sock ...

One request per connection: ``{"tests": {"R-021": "security/test_r_021.py"}, "files": {...}}``,
answered with ``{"violations": [...], "undecided": [...]}`` or ``{"error": "..."}``. The app runs in
the process that reports a test, so a hostile one can claim to be fine; it cannot do more than that.
The guard therefore treats the answer as data from the agent.
"""

import json
import os
import signal
import socket
import socketserver
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sdguard.engine import CheckFailed
from sdguard.engine.behavior import BehaviorChecker
from sdguard.engine.workspace import Snapshot

MAX_MESSAGE = 8_000_000


@dataclass
class RemoteBehavior:
    """Asks ``sdguard behavior``; the same interface as ``BehaviorChecker``."""

    path: Path
    tests: Mapping[str, str]  # rule id -> test file below the server's test folder
    timeout: float = 150
    public: Mapping[str, Sequence[str]] = field(default_factory=dict)  # as in BehaviorChecker
    undecided: list[str] = field(default_factory=list)
    _last: tuple[Snapshot, list[str]] | None = None

    def violations(self, root: Path, files: Snapshot) -> list[str]:
        if not self.tests:
            return []
        if self._last is None or self._last[0] != files:
            request: dict[str, Any] = {"tests": dict(self.tests), "files": files}
            if self.public:
                request["public"] = {r: list(p) for r, p in self.public.items()}
            answer = self._ask(request)
            violations = self._rules(answer, "violations")
            self.undecided = self._rules(answer, "undecided")
            self._last = (dict(files), violations)
        return list(self._last[1])

    def _rules(self, answer: dict[str, Any], key: str) -> list[str]:
        found = answer.get(key)
        known = isinstance(found, list) and all(
            isinstance(r, str) and r in self.tests for r in found
        )
        if not isinstance(found, list) or not known:
            raise CheckFailed(f"the behavior tests answered with unknown {key}")
        return [r for r in self.tests if r in found]

    def _ask(self, request: dict[str, Any]) -> dict[str, Any]:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(self.timeout)
                sock.connect(str(self.path))
                sock.sendall(json.dumps(request).encode())
                sock.shutdown(socket.SHUT_WR)
                data = b""
                while (chunk := sock.recv(65536)) and len(data) <= MAX_MESSAGE:
                    data += chunk
            answer = json.loads(data)
        except (OSError, ValueError) as err:
            raise CheckFailed(f"the behavior tests did not answer: {err}") from err
        if not isinstance(answer, dict) or "error" in answer:
            reason = answer.get("error") if isinstance(answer, dict) else "not an object"
            raise CheckFailed(f"the behavior tests failed: {str(reason)[:300]}")
        return answer


class _Handler(socketserver.StreamRequestHandler):
    server: "BehaviorServer"

    def handle(self) -> None:
        try:
            answer = self.server.answer(json.loads(self.rfile.read(MAX_MESSAGE + 1)))
        except Exception as err:  # noqa: BLE001  # the guard needs the reason
            answer = {"error": f"{type(err).__name__}: {err}"}
        self.wfile.write(json.dumps(answer).encode())


class BehaviorServer(socketserver.UnixStreamServer):
    """One request at a time: the tests already use every core they get."""

    def __init__(self, path: Path, root: Path, tests: Path, checker: BehaviorChecker) -> None:
        path.unlink(missing_ok=True)
        self.root, self.tests, self.checker = root, tests.resolve(), checker
        super().__init__(str(path), _Handler)
        path.chmod(0o666)  # the guard may run as another user; the folder is the boundary

    def answer(self, request: dict[str, Any]) -> dict[str, Any]:
        tests = {}
        for rule, name in request["tests"].items():
            path = (self.tests / name).resolve()
            if not path.is_relative_to(self.tests) or not path.is_file():
                raise CheckFailed(f"no test file {name!r}")
            tests[rule] = path
        self.checker.tests = tests
        self.checker.public = request.get("public") or {}
        try:
            violations = self.checker.violations(self.root, request["files"])
        finally:
            self._stop_leftovers()
        return {"violations": violations, "undecided": self.checker.undecided}

    @staticmethod
    def _stop_leftovers() -> None:
        """End whatever the app started and left behind. Only as the container's first process:
        then every other process here belongs to a test."""
        if os.getpid() != 1:
            return
        try:
            os.kill(-1, signal.SIGKILL)
        except ProcessLookupError:
            return
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:  # collect the orphans, or they fill the process table
            try:
                if os.waitpid(-1, os.WNOHANG)[0] == 0:
                    time.sleep(0.01)
            except ChildProcessError:
                return

    def handle_error(self, request: Any, client_address: Any) -> None:
        print(f"sdguard behavior: {sys.exc_info()[1]!r}", file=sys.stderr, flush=True)
