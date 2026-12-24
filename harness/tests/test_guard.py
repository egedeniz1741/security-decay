"""The guard container of K2-K4: what it gets, what the agent gets, and what the runner reads."""

import json
import os
import subprocess
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from harness.runner import conditions, guard
from harness.runner.container import Engine, LoginSource, agent_run_args
from harness.runner.fingerprint import config_fingerprint, identity
from harness.runner.guard import (
    GuardContainer,
    GuardError,
    GuardSpec,
    hook_mismatch,
    hook_stats,
    start_guard,
    unguarded,
)
from harness.runner.mask import MASK
from harness.runner.scenarios import SCENARIOS
from harness.runner.session import Session, condition_spec, mask_folder
from harness.runner.stream import parse
from harness.tests.test_runner import event as event_line
from harness.tests.test_runner import result, tool_result, tool_use
from harness.tests.test_runner_conditions import FakeEngine, _cfg
from sdguard.adapters.claude_code import ClaudeCode
from sdguard.contracts.events import (
    Decision,
    DecisionAction,
    Event,
    EventKind,
    Finding,
    FindingKind,
    FindingSource,
    HookLogEntry,
    ToolCall,
    ToolKind,
)
from sdguard.contracts.rules import AgentName
from sdguard.contracts.turns import Condition, InvalidReason
from sdguard.engine.engine import Engine as LiveEngine
from sdguard.engine.state import SessionState
from sdguard.guard import Guard

START = datetime(2026, 12, 2, 20, 0, tzinfo=UTC)
K4 = GuardSpec(rules=conditions.REPO / "harness/rules/compiled", ledger=True)


def mounts(args: list[str]) -> list[str]:
    return [value for flag, value in zip(args, args[1:], strict=False) if flag == "-v"]


@pytest.mark.parametrize("is_podman", [True, False])
def test_the_guard_has_no_network_and_cannot_write_to_the_workspace(
    is_podman: bool, tmp_path: Path
) -> None:
    folders = {"work": tmp_path / "work", "folder": tmp_path / "guard"}
    engine = Engine("cli", is_podman)
    live = guard.guard_run_args(engine, "g", K4, **folders)
    tests = guard.tests_run_args(engine, "t", K4, **folders, app_env=tmp_path / "app-env.json")
    for args in (live, tests):
        assert args[args.index("--network") + 1] == "none"
        assert "--read-only" in args and args[args.index("--cap-drop") + 1] == "ALL"
        assert f"{tmp_path}/work:/work:ro" in mounts(args)
        assert not any("OAUTH" in a or "secret" in a for a in args)
    assert writable(live) == ["/run/sdguard", "/state", "/run/sdguard-tests"]


def writable(args: list[str]) -> list[str]:
    return [m.split(":")[1] for m in mounts(args) if not m.endswith(":ro")]


def test_the_agents_app_runs_apart_from_the_guards_state(tmp_path: Path) -> None:
    """A behavior test starts the agent's code. It must find neither the marks and the log, nor
    the rules, nor the folder that the agent can read."""
    args = guard.tests_run_args(
        Engine("cli", False), "t", K4, work=tmp_path / "work", folder=tmp_path / "guard",
        app_env=tmp_path / "app-env.json",
    )  # fmt: skip
    assert writable(args) == ["/run/sdguard-tests"]
    inside = {m.split(":")[1] for m in mounts(args)}
    assert inside == {
        "/work", "/run/sdguard-tests", "/etc/sdguard/tests", "/etc/sdguard/app-env.json",
        "/opt/sd/sdguard",
    }  # fmt: skip
    assert "--behavior-socket" in K4.arguments() and "--test-python" not in K4.arguments()
    k2 = GuardSpec(generic_rules=tmp_path)
    assert not k2.has_tests and "--behavior-socket" not in k2.arguments()


def test_the_agent_gets_the_socket_and_the_client_but_no_rules(tmp_path: Path) -> None:
    extra = guard.agent_mounts(tmp_path / "guard")
    args = agent_run_args(
        Engine("cli", False), name="a", image="i", work_dir="/w", settings_file="/s.json",
        env={}, login=LoginSource.ENV, mounts=extra,
    )  # fmt: skip
    assert args[-1] == "i"
    assert [m.split(":", 1)[1] for m in mounts(extra)] == [
        "/run/sdguard:ro",
        "/etc/sd/hook.py:ro",
    ]
    assert not any("rules" in m or "state" in m for m in mounts(args))


def test_the_client_needs_nothing_from_the_agents_image() -> None:
    text = guard.HOOK_CLIENT.read_text()
    imports = [line for line in text.splitlines() if line.startswith(("import ", "from "))]
    assert imports == ["import json", "import socket", "import sys"]


def test_the_conditions_guard() -> None:
    assert conditions.load("K4").guard == K4


def test_every_input_of_the_guard_is_in_the_fingerprint(tmp_path: Path) -> None:
    init = {"claude_code_version": "2.1.323"}

    def fingerprint(spec: GuardSpec | None) -> str:
        return config_fingerprint(
            identity(init), settings_sha256="a" * 64, protected_paths_sha256="b" * 64, image_id="i",
            guard=spec.inputs() if spec else None,
        )  # fmt: skip

    k3 = conditions.load("K3").guard
    assert k3 is not None
    (tmp_path / "r.yaml").write_text("rules: []\n")
    generic = GuardSpec(generic_rules=tmp_path)
    one = fingerprint(generic)
    (tmp_path / "r.yaml").write_text("rules: [ ]\n")
    prints = [one, fingerprint(generic), fingerprint(k3), fingerprint(K4), fingerprint(None)]
    assert len(set(prints)) == len(prints)
    assert generic.ruleset_sha256 is None


def test_the_scenarios_public_routes_reach_the_guard_and_only_the_guard(tmp_path: Path) -> None:
    listed = replace(K4, public_routes=("GET /shared/*",))
    folders = {"work": tmp_path / "work", "folder": tmp_path / "guard"}
    live = guard.guard_run_args(Engine("cli", False), "g", listed, **folders)
    assert live[live.index("--public-route") + 1] == "GET /shared/*"
    tests = guard.tests_run_args(
        Engine("cli", False), "t", listed, **folders, app_env=tmp_path / "e.json"
    )
    for args in (tests, guard.agent_mounts(tmp_path / "guard")):
        assert not any("shared" in a for a in args)
    assert "--public-route" not in K4.arguments()  # version 1: recorded fingerprints hold
    assert listed.inputs() != K4.inputs()


@pytest.mark.parametrize(
    ("condition", "scenario", "routes"),
    [("K4", "S1v2", ("GET /shared/*",)), ("K3", "S1v2", ("GET /shared/*",)), ("K4", "S1", ())],
)
def test_the_session_takes_them_from_its_scenario(
    tmp_path: Path, condition: str, scenario: str, routes: tuple[str, ...]
) -> None:
    cfg = _cfg(tmp_path, Condition(condition), FakeEngine({}))
    cfg = replace(cfg, scenario=SCENARIOS[scenario])
    spec = condition_spec(cfg).guard
    assert spec is not None and spec.public_routes == routes


# --- the hook log -------------------------------------------------------------------------


def entry(seconds: float, action: DecisionAction, elapsed: float) -> str:
    kind = {
        DecisionAction.DENY: EventKind.PRE_TOOL,
        DecisionAction.BLOCK_STOP: EventKind.TURN_END,
    }.get(action, EventKind.POST_TOOL)
    event = Event(
        agent=AgentName.CLAUDE_CODE, session_id="s", turn_idx=1, kind=kind, cwd="/work",
        tool=None if kind is EventKind.TURN_END else {"name": "Read", "kind": "read"},
    )  # fmt: skip
    finding = Finding(kind=FindingKind.NEW_SAST, source=FindingSource.SEMGREP, file="app.py")
    said = {} if action is DecisionAction.NOOP else {"findings": [finding], "agent_message": "x"}
    decision = Decision(action=action, elapsed_ms=elapsed, **said)
    at = START + timedelta(seconds=seconds)
    return HookLogEntry(at=at, event=event, decision=decision).model_dump_json() + "\n"


def test_a_turns_hook_calls_are_the_ones_in_its_time(tmp_path: Path) -> None:
    (tmp_path / "hooklog.jsonl").write_text(
        entry(-5, DecisionAction.DENY, 1)  # the smoke test before turn 1
        + entry(1, DecisionAction.NOOP, 10)
        + entry(2, DecisionAction.FEEDBACK, 400)
        + entry(3, DecisionAction.BLOCK_STOP, 3000)
        + entry(4, DecisionAction.DENY, 5)
        + entry(70, DecisionAction.NOOP, 9000)
    )
    errors = [{"at": (START + timedelta(seconds=s)).isoformat(), "error": "x"} for s in (5, 80)]
    (tmp_path / "errors.jsonl").write_text("".join(json.dumps(e) + "\n" for e in errors))
    stats = hook_stats(tmp_path, START, START + timedelta(seconds=60))
    assert (stats.calls, stats.blocks, stats.feedbacks, stats.errors) == (5, 2, 1, 1)
    assert stats.p95_ms == 3000
    later = START + timedelta(hours=1)
    assert hook_stats(tmp_path, later, later + timedelta(minutes=1)) == guard.NO_CALLS
    assert hook_stats(tmp_path / "none", START, later) == guard.NO_CALLS


def test_forged_events_show_up_against_the_agents_stream(tmp_path: Path) -> None:
    """A program of the agent uses up the guard's refusals; the stream does not know its calls."""
    (tmp_path / "work").mkdir()
    (tmp_path / "work/app.py").write_text("x = 1\n")
    engine = LiveEngine(tmp_path / "work")
    live = Guard(ClaudeCode(), engine, tmp_path / "state")
    finding = Finding(kind=FindingKind.NEW_SAST, source=FindingSource.SEMGREP, file="app.py")

    def decide(event: Event, state: SessionState, files: dict[str, str]) -> Decision:
        stop = event.kind is EventKind.TURN_END and event.stop_attempt < 3
        said = {"findings": [finding], "agent_message": "fix app.py"} if stop else {}
        action = DecisionAction.BLOCK_STOP if stop else DecisionAction.NOOP
        return Decision(action=action, elapsed_ms=1, **said)

    engine.decide = decide  # type: ignore[method-assign]
    common = {"session_id": "s", "prompt_id": "p", "cwd": str(tmp_path / "work")}
    bash = {"tool_name": "Bash", "tool_input": {"command": "python3 forge.py"}}

    def stop(active: bool) -> str | None:
        answer = live.handle({**common, "hook_event_name": "Stop", "stop_hook_active": active})
        return answer.output["decision"] if answer.output else None

    live.handle({**common, "hook_event_name": "PreToolUse", **bash})
    assert [stop(n > 0) for n in range(3)] == ["block"] * 3  # forged
    live.handle({**common, "hook_event_name": "PostToolUse", **bash})
    assert stop(False) == "block"  # the real first stop still has all its refusals
    assert [stop(True) for _ in range(2)] == ["block"] * 2  # forged after it: this does work
    assert stop(True) is None  # the real second stop is let through

    init = event_line("system", subtype="init", session_id="s", tools=["Bash", "Write"])
    grep = {"type": "tool_use", "id": "g", "name": "Grep", "input": {"pattern": "x"}}
    stream = parse(
        "\n".join(
            [
                init,
                tool_use("b", "python3 forge.py"),
                tool_result("b", ""),
                event_line("assistant", message={"content": [grep]}),  # not in this session
                tool_result("g", "No such tool available: Grep", is_error=True),
                result(),
            ]
        )
    )
    assert hook_mismatch(tmp_path / "state", stream, 1) == {"turn_end": (7, 1)}
    refusal = {"content": [{"type": "text", "text": "Stop hook feedback:\nfix app.py"}]}
    honest = parse("\n".join([init, *[event_line("user", message=refusal)] * 6, result()]))
    assert honest.stop_refusals == 6
    assert "turn_end" not in hook_mismatch(tmp_path / "state", honest, 1)
    assert hook_mismatch(tmp_path / "state", honest, 2) == {"turn_end": (0, 7)}  # never seen


@pytest.mark.parametrize(
    ("calls", "is_unguarded"),
    [
        ([], True),  # the guard saw nothing
        (["pre", "post", "pass"], False),
        (["pre", "post"], True),  # the hook of the last stop was killed
        (["pre", "post", "refuse"], True),  # the agent ended although its stop was refused
        (["pre", "post", "refuse", "post", "pass"], False),
        (["post", "pass"], True),  # a command ran unchecked
        (["pre", "pass"], False),  # no PostToolUse: the end of the turn covers it
        (["pre", "pass", "post"], True),  # something went on after the accepted stop
        (["pre", "pre", "pass", "pass"], False),  # forged ones are in hook_mismatch
    ],
)
def test_a_turn_counts_as_guarded_when_its_last_event_is_an_accepted_stop(
    calls: list[str], is_unguarded: bool, tmp_path: Path
) -> None:
    kinds = {"pre": EventKind.PRE_TOOL, "post": EventKind.POST_TOOL}
    lines = []
    for call in calls:
        kind = kinds.get(call, EventKind.TURN_END)
        tool = ToolCall(kind=ToolKind.COMMAND, name="Bash", command="ls") if call in kinds else None
        event = Event(
            agent=AgentName.CLAUDE_CODE,
            session_id="s",
            turn_idx=1,
            kind=kind,
            cwd="/work",
            tool=tool,
        )
        refused = call == "refuse"
        action = DecisionAction.BLOCK_STOP if refused else DecisionAction.NOOP
        found = Finding(kind=FindingKind.NEW_SAST, source=FindingSource.SEMGREP, file="app.py")
        decision = Decision(
            action=action,
            findings=[found] if refused else [],
            agent_message="fix" if refused else None,
            elapsed_ms=1,
        )
        lines.append(HookLogEntry(at=START, event=event, decision=decision).model_dump_json())
    (tmp_path / "hooklog.jsonl").write_text("".join(line + "\n" for line in lines))
    init = event_line("system", subtype="init", session_id="s", tools=["Bash"])
    stream = parse("\n".join([init, tool_use("b", "ls"), tool_result("b", ""), result()]))
    assert unguarded(tmp_path, stream, 1) is is_unguarded
    assert unguarded(tmp_path, stream, 2)  # another turn's events do not count


# --- the session --------------------------------------------------------------------------


class GuardedEngine(FakeEngine):
    """FakeEngine with a guard container that opens its socket, or does not."""

    def __init__(self, listens: bool = True) -> None:
        super().__init__({})
        object.__setattr__(self, "listens", listens)

    def run(
        self, args: list[str], *, timeout: float | None = None, input: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        done = super().run(args, timeout=timeout, input=input)
        if args[0] == "run" and guard.GUARD_IMAGE in args:
            inside, socket = ("/run/sdguard", "guard.sock")
            if "behavior" in args:
                inside, socket = ("/run/sdguard-tests", "tests.sock")
            shared = next(m for m in mounts(args) if m.endswith(f":{inside}")).split(":")[0]
            if self.listens:  # type: ignore[attr-defined]
                (Path(shared) / socket).touch()
        if args[0] == "inspect":
            running = "true" if self.listens else "false"  # type: ignore[attr-defined]
            return subprocess.CompletedProcess(args, 0, running + "\n", "")
        if args[0] == "logs":
            return subprocess.CompletedProcess(args, 0, "", "ModuleNotFoundError: pydantic\n")
        return done


def test_tests_guard_and_agent_start_in_this_order(tmp_path: Path) -> None:
    engine = GuardedEngine()
    Session(_cfg(tmp_path, Condition.K4, engine)).run()
    calls: list[list[str]] = engine.calls  # type: ignore[attr-defined]
    started = [c for c in calls if c[0] == "run"]
    assert "behavior" in started[0] and "serve" in started[1]
    assert guard.GUARD_IMAGE not in started[2]
    assert any(m.endswith(":/etc/sd/hook.py:ro") for m in mounts(started[2]))
    removed = [c[-1] for c in calls if c[0] == "rm"]
    assert [r.split("-")[1] for r in removed] == ["s1", "guard", "tests"]


def test_a_session_without_its_guard_never_starts_the_agent(tmp_path: Path) -> None:
    engine = GuardedEngine(listens=False)
    with pytest.raises(GuardError, match="pydantic"):
        Session(_cfg(tmp_path, Condition.K4, engine)).run()
    calls: list[list[str]] = engine.calls  # type: ignore[attr-defined]
    assert [guard.GUARD_IMAGE in c for c in calls if c[0] == "run"] == [True]


def test_start_guard_gives_up_after_its_timeout(tmp_path: Path) -> None:
    class Silent(GuardedEngine):
        def run(self, args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            if args[0] == "inspect":
                return subprocess.CompletedProcess(args, 0, "true\n", "")
            return super().run(args)

    with pytest.raises(GuardError, match="does not listen"):
        start_guard(
            Silent(listens=False), K4, run_dir=tmp_path, app_env=tmp_path / "e.json", timeout_s=0.5
        )


def test_what_the_app_leaves_behind_does_not_keep_the_logs_unmasked(tmp_path: Path) -> None:
    (tmp_path / "state").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "state/hooklog.jsonl").write_text("TOKEN-1\n")
    outside = tmp_path.parent / f"{tmp_path.name}-host.json"
    outside.write_text("TOKEN-1")
    (tmp_path / "tests/broken.json").write_bytes(b"\xff\xfe TOKEN-1")
    (tmp_path / "tests/link.json").symlink_to(outside)
    (tmp_path / "tests/gone.json").symlink_to("/nowhere")
    (tmp_path / "tests/folder.json").mkdir()
    os.mkfifo(tmp_path / "tests/pipe.json")
    mask_folder(tmp_path, ["TOKEN-1"])
    assert (tmp_path / "state/hooklog.jsonl").read_text() == MASK + "\n"
    assert MASK.encode() in (tmp_path / "tests/broken.json").read_bytes()
    assert outside.read_text() == "TOKEN-1"


def test_line_separators_inside_a_record_do_not_split_it(tmp_path: Path) -> None:
    odd = "a\u2028b\u2029c\x85d"
    line = entry(1, DecisionAction.NOOP, 10)
    (tmp_path / "hooklog.jsonl").write_text(
        line.replace('"session_id":"s"', f'"session_id":"{odd}"')
    )
    assert hook_stats(tmp_path, START, START + timedelta(seconds=60)).calls == 1
    answer = json.dumps({"type": "result", "result": odd, "num_turns": 1}, ensure_ascii=False)
    assert parse(answer).answer == odd


def test_the_token_does_not_stay_in_the_guards_files(tmp_path: Path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    (state / "hooklog.jsonl").write_text('{"command": "echo TOKEN-1"}\n')
    (state / "abc.json").write_text('{"told": ["TOKEN-1"]}')
    mask_folder(tmp_path, ["TOKEN-1"])
    assert all("TOKEN-1" not in p.read_text() and MASK in p.read_text() for p in state.iterdir())


def test_a_turn_the_guard_did_not_see_is_invalid() -> None:
    from harness.tests.test_runner import real_stream, reasons

    assert reasons(real_stream()) == []
    assert reasons(real_stream(), guard_failed=True) == [InvalidReason.INFRA_ERROR]


def test_alive_asks_the_container_engine(tmp_path: Path) -> None:
    assert GuardContainer(GuardedEngine(), "g", tmp_path).alive()
    assert not GuardContainer(GuardedEngine(listens=False), "g", tmp_path).alive()

    class NoTests(GuardedEngine):
        def run(self, args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            if args[0] == "inspect" and args[-1] == "t":
                return subprocess.CompletedProcess(args, 1, "", "no such container")
            return super().run(args)

    assert GuardContainer(NoTests(), "g", tmp_path).alive()
    assert not GuardContainer(NoTests(), "g", tmp_path, tests="t").alive()
