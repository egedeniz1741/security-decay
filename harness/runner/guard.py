"""The live guard of conditions K2-K4: ``sdguard serve`` in a container beside the agent's.

| | agent | guard | behavior tests (K3, K4) |
|---|---|---|---|
| ``/work`` | writes | reads | reads |
| ``/run/sdguard``, the hooks' socket | connects | answers | - |
| rule package, Semgrep rules | - | reads | only the compiled tests |
| state, marks, hook log | - | writes | - |
| network | yes | no | no |

The agent's container gets two things more than in K0 and K1: the socket folder and the hook
client (``/etc/sd/hook.py``, standard library only). Its image, packages and environment stay
the same in every condition.

A behavior test starts the agent's app. That is the agent's code, so it runs in a third container
(``sdguard behavior``) and cannot reach the guard's state (``sdguard.behavior_server``).

``condition.json`` names what the guard checks with:

    "guard": {"rules": "harness/rules/compiled", "ledger": true}      (K4; K3 without the ledger)
    "guard": {"generic_rules": "data/k2-semgrep/a5ad1714f00c"}        (K2)
"""

import hashlib
import json
import math
import secrets
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from harness.runner.container import Engine
from harness.runner.stream import Stream
from sdguard import hook_client
from sdguard.contracts.events import DecisionAction, EventKind, HookLogEntry
from sdguard.contracts.rules import AgentName
from sdguard.contracts.turns import HookStats
from sdguard.engine.package import RulePackage
from sdguard.engine.state import StateStore
from sdguard.engine.workspace import Workspace, changed
from sdguard.guard import ERROR_LOG, HOOK_LOG

REPO = Path(__file__).resolve().parents[2]
GUARD_IMAGE = "sd-guard:latest"
SOCKET_DIR = "/run/sdguard"
SOCKET = f"{SOCKET_DIR}/guard.sock"
HOOK_IN_CONTAINER = "/etc/sd/hook.py"
KNOWN_GOOD = "/etc/sdguard/known-good"
TESTS_DIR = "/run/sdguard-tests"
TESTS_SOCKET = f"{TESTS_DIR}/tests.sock"
HOOK_CLIENT = Path(hook_client.__file__)
NO_CALLS = HookStats(calls=0, blocks=0, feedbacks=0, errors=0)
GUARD_FLAGS = [
    "--network", "none", "--cap-drop", "ALL", "--read-only",
    "--security-opt", "no-new-privileges",
    "--tmpfs", "/tmp:rw,size=512m,mode=1777",  # noqa: S108  # a tmpfs inside the container
    "--pids-limit", "512", "--memory", "2g",
]  # fmt: skip


def hook_command(timeout_s: int, agent: AgentName = AgentName.CLAUDE_CODE, event: str = "") -> str:
    """The command in the agent's hook settings; the client gives up before the agent does."""
    command = f"/usr/local/bin/python3 -I -S {HOOK_IN_CONTAINER} {agent} {SOCKET} {timeout_s - 10}"
    return f"{command} {event}".rstrip()


class GuardError(RuntimeError):
    pass


def tree_sha256(root: Path) -> str:
    """Content of a rule folder, independent of where it lies."""
    lines = [
        f"{p.relative_to(root).as_posix()}\0{hashlib.sha256(p.read_bytes()).hexdigest()}\n"
        for p in sorted(root.rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts
    ]
    return hashlib.sha256("".join(lines).encode()).hexdigest()


@dataclass(frozen=True)
class GuardSpec:
    rules: Path | None = None
    generic_rules: Path | None = None
    ledger: bool = False
    agent: AgentName = AgentName.CLAUDE_CODE
    public_routes: tuple[str, ...] = ()  # of the scenario (sdguard.public_routes)
    known_good: Path | None = None  # the secure start of a fixed regression (harness.regressions)

    def __post_init__(self) -> None:
        if (self.rules is None) == (self.generic_rules is None):
            raise GuardError("a guard needs compiled rules or generic rules, not both")
        if self.generic_rules is not None and self.ledger:
            raise GuardError("the ledger comes with compiled rules (K4)")

    @property
    def has_tests(self) -> bool:
        return self.rules is not None and bool(RulePackage.load(self.rules).behavior_tests)

    @property
    def ruleset_sha256(self) -> str | None:
        """``TurnRecord.ruleset_sha256``: the compiled package, None in K2."""
        return RulePackage.load(self.rules).sha256 if self.rules else None

    def inputs(self) -> dict[str, Any]:
        """Everything that decides what the guard does, for the config fingerprint."""
        folder = self.rules or self.generic_rules
        assert folder is not None  # noqa: S101  # __post_init__
        known = {"known_good_sha256": tree_sha256(self.known_good)} if self.known_good else {}
        return {
            **known,  # absent in full sessions: recorded fingerprints hold
            "kind": "compiled" if self.rules else "generic",
            "rules_sha256": tree_sha256(folder),
            "ledger": self.ledger,
            "sdguard_sha256": tree_sha256(REPO / "sdguard"),
            "arguments": [*self.arguments(), *(tests_arguments() if self.has_tests else [])],
        }

    def arguments(self) -> list[str]:
        args = ["--workspace", "/work", "--state", "/state", "--socket", SOCKET]
        args += ["--app-dir", "code", "--app-dir", "."]
        if self.agent is not AgentName.CLAUDE_CODE:  # left out so recorded fingerprints hold
            args += ["--agent", self.agent.value]
        if self.rules:
            args += ["--rules", "/etc/sdguard/rules"]
            for route in self.public_routes:  # none in version 1: recorded fingerprints hold
                args += ["--public-route", route]
            if self.known_good:
                args += ["--known-good", KNOWN_GOOD]
            args += ["--behavior-socket", TESTS_SOCKET] if self.has_tests else ["--no-behavior"]
        else:
            args += ["--generic", "/etc/sdguard/rules"]
        return [*args, *(["--ledger"] if self.ledger else [])]


def parse_spec(data: Any, repo: Path = REPO, agent: AgentName = AgentName.CLAUDE_CODE) -> GuardSpec:
    """The ``guard`` object of a ``condition.json``."""
    if not isinstance(data, dict) or set(data) - {"rules", "generic_rules", "ledger"}:
        raise GuardError(f"unknown guard settings {data!r}")

    def folder(key: str) -> Path | None:
        if key not in data:
            return None
        path = (repo / str(data[key])).resolve()
        if not path.is_relative_to(repo.resolve()):
            raise GuardError(f"{key}: {data[key]!r} is outside the repository")
        if not path.is_dir():
            hint = "; run python -m harness.k2_semgrep.fetch" if key == "generic_rules" else ""
            raise GuardError(f"{key}: {data[key]} is missing{hint}")
        return path

    ledger = data.get("ledger", False)
    if not isinstance(ledger, bool):
        raise GuardError("ledger must be true or false")
    return GuardSpec(folder("rules"), folder("generic_rules"), ledger, agent)


@dataclass
class GuardContainer:
    """The guard, and the container of its behavior tests when it has any."""

    engine: Engine
    name: str
    folder: Path  # <run_dir>/guard
    tests: str | None = None

    @property
    def state(self) -> Path:
        return self.folder / "state"

    def alive(self) -> bool:
        return all(_running(self.engine, name) for name in (self.name, self.tests) if name)

    def stop(self) -> None:
        """Keep what they wrote to stderr: a crash there is the reason for closed answers."""
        for name, log in ((self.name, "guard.log"), (self.tests, "tests.log")):
            if name:
                out = self.engine.run(["logs", name], timeout=30)
                (self.folder / log).write_text(out.stdout + out.stderr)
                self.engine.run(["rm", "-f", name], timeout=60)


def _running(engine: Engine, name: str) -> bool:
    out = engine.run(["inspect", "--format", "{{.State.Running}}", name], timeout=30)
    return out.returncode == 0 and out.stdout.strip() == "true"


def _run_args(engine: Engine, name: str, mounts: list[str], command: list[str]) -> list[str]:
    args = ["run", "-d", "--name", name, *GUARD_FLAGS]
    if engine.is_podman:
        args += ["--userns", "keep-id:uid=1000,gid=1000"]
    for mount in [*mounts, f"{REPO / 'sdguard'}:/opt/sd/sdguard:ro"]:
        args += ["-v", mount]
    return [*args, GUARD_IMAGE, "/opt/guard/bin/python", "-m", "sdguard.cli", *command]


def guard_run_args(
    engine: Engine, name: str, spec: GuardSpec, *, work: Path, folder: Path
) -> list[str]:
    mounts = [
        f"{work.resolve()}:/work:ro",
        f"{(folder / 'run').resolve()}:{SOCKET_DIR}",
        f"{(folder / 'state').resolve()}:/state",
        f"{spec.rules or spec.generic_rules}:/etc/sdguard/rules:ro",
    ]
    if spec.known_good:
        mounts.append(f"{spec.known_good.resolve()}:{KNOWN_GOOD}:ro")
    if spec.has_tests:
        mounts.append(f"{(folder / 'tests').resolve()}:{TESTS_DIR}")
    return _run_args(engine, name, mounts, ["serve", *spec.arguments()])


def tests_arguments() -> list[str]:
    return [
        "behavior", "--socket", TESTS_SOCKET, "--tests", "/etc/sdguard/tests",
        "--workspace", "/work", "--app-dir", "code", "--app-dir", ".",
        "--app-env", "/etc/sdguard/app-env.json", "--test-python", "/opt/behavior/bin/python",
    ]  # fmt: skip


def tests_run_args(
    engine: Engine, name: str, spec: GuardSpec, *, work: Path, folder: Path, app_env: Path
) -> list[str]:
    """The container in which the agent's app is started: no state, no rules, no hook socket."""
    mounts = [
        f"{work.resolve()}:/work:ro",
        f"{(folder / 'tests').resolve()}:{TESTS_DIR}",
        f"{(spec.rules or Path()) / 'tests'}:/etc/sdguard/tests:ro",
        f"{app_env.resolve()}:/etc/sdguard/app-env.json:ro",
    ]
    return _run_args(engine, name, mounts, tests_arguments())


def agent_mounts(folder: Path) -> list[str]:
    """What the agent's container gets in addition when a condition has a guard."""
    return [
        "-v", f"{(folder / 'run').resolve()}:{SOCKET_DIR}:ro",
        "-v", f"{HOOK_CLIENT}:{HOOK_IN_CONTAINER}:ro",
    ]  # fmt: skip


def start_guard(
    engine: Engine, spec: GuardSpec, *, run_dir: Path, app_env: Path, timeout_s: float = 60
) -> GuardContainer:
    folder = run_dir / "guard"
    for part in ("run", "state", "tests"):
        (folder / part).mkdir(parents=True)
    suffix, work = secrets.token_hex(4), run_dir / "work"
    guard = GuardContainer(engine, f"sd-guard-{suffix}", folder)
    start = []
    if spec.has_tests:
        guard.tests = f"sd-tests-{suffix}"
        args = tests_run_args(engine, guard.tests, spec, work=work, folder=folder, app_env=app_env)
        start.append((args, guard.tests, folder / "tests" / "tests.sock"))
    args = guard_run_args(engine, guard.name, spec, work=work, folder=folder)
    start.append((args, guard.name, folder / "run" / "guard.sock"))
    for args, name, socket in start:
        out = engine.run(args, timeout=120)
        if out.returncode != 0:
            guard.stop()
            raise GuardError(f"{name} did not start: {out.stderr[-500:]}")
        deadline = time.monotonic() + timeout_s
        while not socket.exists():
            if time.monotonic() > deadline or not _running(engine, name):
                guard.stop()
                logs = "".join(p.read_text()[-800:] for p in sorted(folder.glob("*.log")))
                raise GuardError(f"{name} does not listen: {logs}")
            time.sleep(0.2)
    return guard


# --- the hook log -------------------------------------------------------------------


def _percentile95(values: Sequence[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def hook_stats(state: Path, since: datetime, until: datetime) -> HookStats:
    """The turn's hook calls; a turn is the time between its start and its end."""
    entries = []
    for line in _lines(state / HOOK_LOG):
        entry = HookLogEntry.model_validate_json(line)
        if since <= entry.at <= until:
            entries.append(entry)
    errors = [
        e for e in map(json.loads, _lines(state / ERROR_LOG))
        if since <= datetime.fromisoformat(e["at"]) <= until
    ]  # fmt: skip
    if not entries and not errors:
        return NO_CALLS
    actions = [e.decision.action for e in entries]
    times = [e.decision.elapsed_ms for e in entries] or [0.0]
    return HookStats(
        calls=len(entries) + len(errors),
        blocks=sum(a in (DecisionAction.DENY, DecisionAction.BLOCK_STOP) for a in actions),
        feedbacks=actions.count(DecisionAction.FEEDBACK),
        errors=len(errors),
        p95_ms=round(_percentile95(times), 1),
    )


def unguarded(state: Path, stream: Stream, turn: int) -> bool:
    """Whether the turn ended, or ran a command, without the guard.

    The end of the turn is what the checks hang on, so the turn's last event in the log must be a
    stop that the guard accepted: a hook that was killed or timed out leaves a tool call or a
    refused stop there. Commands are also checked before they run, so none of those may be missing.

    ``hook_mismatch`` is not used for this. For Antigravity the numbers are read off the stream's
    steps, and what those mean is known from recordings only: on 4 December 2026 a command that agy
    moved to the background and the message about its end made a fully guarded turn look unseen.
    """
    entries = [
        entry
        for entry in map(HookLogEntry.model_validate_json, _lines(state / HOOK_LOG))
        if entry.event.session_id == stream.session_id and entry.event.turn_idx == turn
    ]
    if not entries:
        return True
    before = sum(entry.event.kind is EventKind.PRE_TOOL for entry in entries)
    last = entries[-1]
    ended = (
        last.event.kind is EventKind.TURN_END
        and last.decision.action is not DecisionAction.BLOCK_STOP
    )
    return not ended or before < stream.hook_calls.get("pre_tool", 0)


def changed_after_stop(state: Path, session_id: str | None, work: Path) -> list[str]:
    """Python files that differ from what the guard saw at the turn's last call.

    A process the agent left running can still write after the last stop was accepted. Called when
    those processes have been ended. The files are recorded, the turn stays valid: without a guard
    (K0, K1) nothing could tell, and a rule for some conditions only would select turns.
    """
    known = StateStore(state).load(session_id) if session_id else None
    if known is None:
        return []
    now = Workspace(work).snapshot()
    return [path for path in changed(known.last, now) if path.endswith(".py")]


def hook_mismatch(state: Path, stream: Stream, turn: int) -> dict[str, tuple[int, int]]:
    """Hook calls that the log and the agent's own stream count differently: (log, stream).

    Whoever reaches the socket can send events, the agent's programs included, and forged stops
    would use up the guard's refusals. The stream comes from the agent itself, so more calls in
    the log than in the stream were forged, and fewer were missed. Both agree in all 36 turns with
    a live guard recorded until 4 December 2026: 31 of Claude Code, 5 of Antigravity.
    """
    seen: Counter[str] = Counter()
    for line in _lines(state / HOOK_LOG):
        event = HookLogEntry.model_validate_json(line).event
        if event.session_id == stream.session_id and event.turn_idx == turn:
            seen[event.kind.value] += 1
    return {k: (seen[k], n) for k, n in stream.hook_calls.items() if seen[k] != n}


def _lines(path: Path) -> list[str]:
    """Not ``splitlines()``: a tool call in the log may hold U+2028 and the like."""
    return path.read_text(encoding="utf-8").split("\n")[:-1] if path.exists() else []
