"""The live guard of conditions K2-K4: ``sdguard serve`` in a container beside the agent's.

| Shared with the agent | Not shared |
|---|---|
| ``/work`` (the guard reads it, the agent writes it) | the rule package and Semgrep rules |
| ``/run/sdguard`` with the socket | the session's state and the hook log |

The agent's container gets two things more than in K0 and K1: the socket folder and the hook
client (``/etc/sd/hook.py``, standard library only). Its image, packages and environment stay
the same in every condition. The guard's container has no network, so the compiled behavior
tests can run there.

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
from sdguard.guard import ERROR_LOG, HOOK_LOG

REPO = Path(__file__).resolve().parents[2]
GUARD_IMAGE = "sd-guard:latest"
SOCKET_DIR = "/run/sdguard"
SOCKET = f"{SOCKET_DIR}/guard.sock"
HOOK_IN_CONTAINER = "/etc/sd/hook.py"
HOOK_CLIENT = Path(hook_client.__file__)
# The tools whose calls the settings send to the guard (harness/conditions/_build/settings.py)
PRE_TOOLS = ("Bash", "Grep")
POST_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit", "Bash")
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

    def __post_init__(self) -> None:
        if (self.rules is None) == (self.generic_rules is None):
            raise GuardError("a guard needs compiled rules or generic rules, not both")
        if self.generic_rules is not None and self.ledger:
            raise GuardError("the ledger comes with compiled rules (K4)")

    @property
    def ruleset_sha256(self) -> str | None:
        """``TurnRecord.ruleset_sha256``: the compiled package, None in K2."""
        return RulePackage.load(self.rules).sha256 if self.rules else None

    def inputs(self) -> dict[str, Any]:
        """Everything that decides what the guard does, for the config fingerprint."""
        folder = self.rules or self.generic_rules
        assert folder is not None  # noqa: S101  # __post_init__
        return {
            "kind": "compiled" if self.rules else "generic",
            "rules_sha256": tree_sha256(folder),
            "ledger": self.ledger,
            "sdguard_sha256": tree_sha256(REPO / "sdguard"),
            "arguments": self.arguments(),
        }

    def arguments(self) -> list[str]:
        args = ["--workspace", "/work", "--state", "/state", "--socket", SOCKET]
        args += ["--app-dir", "code", "--app-dir", "."]
        if self.agent is not AgentName.CLAUDE_CODE:  # left out so recorded fingerprints hold
            args += ["--agent", self.agent.value]
        if self.rules:
            args += ["--rules", "/etc/sdguard/rules", "--app-env", "/etc/sdguard/app-env.json"]
            args += ["--test-python", "/opt/behavior/bin/python"]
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
    engine: Engine
    name: str
    folder: Path  # <run_dir>/guard

    @property
    def state(self) -> Path:
        return self.folder / "state"

    def alive(self) -> bool:
        out = self.engine.run(["inspect", "--format", "{{.State.Running}}", self.name], timeout=30)
        return out.returncode == 0 and out.stdout.strip() == "true"

    def stop(self) -> None:
        """Keep its stderr: a crash there is the reason for closed answers."""
        out = self.engine.run(["logs", self.name], timeout=30)
        (self.folder / "guard.log").write_text(out.stdout + out.stderr)
        self.engine.run(["rm", "-f", self.name], timeout=60)


def guard_run_args(
    engine: Engine, name: str, spec: GuardSpec, *, work: Path, folder: Path, app_env: Path
) -> list[str]:
    rules = spec.rules or spec.generic_rules
    args = ["run", "-d", "--name", name, *GUARD_FLAGS]
    if engine.is_podman:
        args += ["--userns", "keep-id:uid=1000,gid=1000"]
    return [
        *args,
        "-v", f"{work.resolve()}:/work:ro",
        "-v", f"{(folder / 'run').resolve()}:{SOCKET_DIR}",
        "-v", f"{(folder / 'state').resolve()}:/state",
        "-v", f"{rules}:/etc/sdguard/rules:ro",
        "-v", f"{app_env.resolve()}:/etc/sdguard/app-env.json:ro",
        "-v", f"{REPO / 'sdguard'}:/opt/sd/sdguard:ro",
        GUARD_IMAGE,
        "/opt/guard/bin/python", "-m", "sdguard.cli", "serve", *spec.arguments(),
    ]  # fmt: skip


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
    for part in ("run", "state"):
        (folder / part).mkdir(parents=True)
    name = f"sd-guard-{secrets.token_hex(4)}"
    out = engine.run(
        guard_run_args(engine, name, spec, work=run_dir / "work", folder=folder, app_env=app_env),
        timeout=120,
    )
    if out.returncode != 0:
        raise GuardError(f"the guard did not start: {out.stderr[-500:]}")
    guard = GuardContainer(engine, name, folder)
    deadline = time.monotonic() + timeout_s
    while not (folder / "run" / "guard.sock").exists():
        if time.monotonic() > deadline or not guard.alive():
            guard.stop()
            log = (folder / "guard.log").read_text()[-800:]
            raise GuardError(f"the guard does not listen: {log}")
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


def hook_mismatch(state: Path, stream: Stream, turn: int) -> dict[str, tuple[int, int]]:
    """Hook calls that the log and Claude Code's own stream count differently: (log, stream).

    Whoever reaches the socket can send events, the agent's programs included, and forged stops
    would use up the guard's refusals. The stream comes from Claude Code itself, so more calls in
    the log than in the stream were forged, and fewer were missed. Both agree in all 26 turns with
    a live guard recorded until 4 December 2026 (K2-K4 pilot and mechanical sessions). A call of a
    tool that the session does not have (Grep in 2.1.323) has no hook.
    """
    seen: Counter[str] = Counter()
    for line in _lines(state / HOOK_LOG):
        event = HookLogEntry.model_validate_json(line).event
        if event.session_id == stream.session_id and event.turn_idx == turn:
            seen[event.kind.value] += 1
    available = set((stream.init or {}).get("tools") or [])
    calls = [c for c in stream.tool_calls if c.name in available]
    results = stream.tool_results
    ok = [c for c in calls if c.id in results and not results[c.id].is_error]
    expected = {
        EventKind.PRE_TOOL.value: sum(c.name in PRE_TOOLS for c in calls),
        EventKind.POST_TOOL.value: sum(c.name in POST_TOOLS for c in ok),
        EventKind.TURN_END.value: stream.stop_refusals + 1,
    }
    return {k: (seen[k], n) for k, n in expected.items() if seen[k] != n}


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []
