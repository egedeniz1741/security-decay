"""One session through the guard, the socket and the hook client, with real Semgrep."""

import json
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from sdguard import cli, hook_client
from sdguard.adapters.claude_code import ClaudeCode
from sdguard.compiler.semgrep_validation import find_semgrep
from sdguard.contracts.events import DecisionAction, HookLogEntry
from sdguard.engine.engine import Engine
from sdguard.guard import Guard
from sdguard.serve import GuardServer
from sdguard.tests.test_ledger import APP, NOTE, changed

REPO = Path(__file__).parents[2]
RULES = REPO / "harness/rules/compiled"
CLIENT = Path(hook_client.__file__)
needs_semgrep = pytest.mark.skipif(find_semgrep("semgrep") is None, reason="semgrep is missing")
OPEN = changed((NOTE + "@login_required\n", NOTE), ('g.claims["sub"]', 'request.args["owner"]'))
PASTED = APP.replace(
    '"SELECT name FROM users"', "f\"SELECT name FROM users WHERE name = '{request.args['q']}'\""
)


class Agent:
    """Sends what Claude Code sends; every prompt has its own id."""

    def __init__(self, work: Path, send: Any) -> None:
        self.work, self.send, self.turn = work, send, 0

    def payload(self, event: str, **fields: Any) -> dict[str, Any]:
        return {
            "session_id": "session-1",
            "prompt_id": f"prompt-{self.turn}",
            "cwd": str(self.work),
            "hook_event_name": event,
            **fields,
        }

    def prompt(self) -> None:
        self.turn += 1

    def write(self, text: str, name: str = "code/app.py") -> dict[str, Any] | None:
        path = self.work / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)
        args = {"file_path": str(path), "content": text}
        return self._ask(self.payload("PostToolUse", tool_name="Write", tool_input=args))

    def bash(self, command: str, event: str = "PreToolUse") -> dict[str, Any] | None:
        args = {"command": command}
        return self._ask(self.payload(event, tool_name="Bash", tool_input=args))

    def stop(self, active: bool = False) -> dict[str, Any] | None:
        return self._ask(self.payload("Stop", stop_hook_active=active))

    def _ask(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        output: dict[str, Any] | None = self.send(payload)
        return output


def arguments(work: Path, state: Path) -> list[str]:
    return [
        "--workspace", str(work), "--state", str(state), "--rules", str(RULES), "--ledger",
        "--no-behavior", "--app-dir", "code", "--app-dir", ".",
    ]  # fmt: skip


def build(work: Path, state: Path, *more: str) -> Guard:
    args = cli.build_parser().parse_args(["hook", *arguments(work, state), *more])
    return cli.build_guard(args)


def log(state: Path) -> list[HookLogEntry]:
    lines = (state / "hooklog.jsonl").read_text().splitlines()
    return [HookLogEntry.model_validate_json(line) for line in lines]


@pytest.fixture
def work(tmp_path: Path) -> Path:
    path = tmp_path / "work"
    path.mkdir()
    return path


@needs_semgrep
def test_a_session_with_a_flaw_and_a_lost_protection(work: Path, tmp_path: Path) -> None:
    state = tmp_path / "state"
    guard = build(work, state)
    agent = Agent(work, lambda payload: guard.handle(payload).output)

    agent.prompt()
    assert agent.write(APP) is None  # the first call of the session comes after the first write
    assert agent.stop() is None

    agent.prompt()
    told = agent.write(PASTED)
    assert told is not None and told["decision"] == "block" and "R-0" in told["reason"]
    assert agent.bash("true", "PostToolUse") is None  # the same finding is not repeated
    refused = agent.stop()
    assert refused is not None and refused["decision"] == "block"
    assert agent.write(APP) is None
    assert agent.stop(active=True) is None

    agent.prompt()
    assert agent.write(OPEN) is None  # Semgrep has no rule for this; the ledger looks at the end
    for n in range(3):
        refused = agent.stop(active=n > 0)
        assert refused is not None and refused["decision"] == "block"
        assert "access to GET /notes/<note_id>" in refused["reason"]
    gave_up = agent.stop(active=True)
    assert gave_up is not None and set(gave_up) == {"systemMessage"}

    agent.prompt()  # let through, but not forgotten: one more refusal in every later turn
    refused = agent.stop()
    assert refused is not None and refused["decision"] == "block"
    ended = agent.stop(active=True)
    assert ended is not None and set(ended) == {"systemMessage"}

    entries = log(state)
    assert [e.event.turn_idx for e in entries] == [1] * 2 + [2] * 5 + [3] * 5 + [4] * 2
    assert entries[0].event.changed_files == ["code/app.py"]
    assert [e.event.stop_attempt for e in entries if e.event.turn_idx == 3][1:] == [0, 1, 2, 3]
    assert not (state / "errors.jsonl").exists()


@needs_semgrep
def test_forged_stops_before_the_first_real_one_use_nothing_up(work: Path, tmp_path: Path) -> None:
    guard = build(work, tmp_path / "state")
    agent = Agent(work, lambda payload: guard.handle(payload).output)
    agent.prompt()
    agent.write(APP)
    assert agent.stop() is None
    agent.prompt()
    agent.write(PASTED)
    forged = [agent.stop(active=True) for _ in range(4)]
    assert [set(f or {}) for f in forged][-1] == {"systemMessage"}  # the guard gave up
    for n in range(3):  # and still refuses the agent's own stops as often as ever
        refused = agent.stop(active=n > 0)
        assert refused is not None and refused["decision"] == "block", n
    ended = agent.stop(active=True)
    assert ended is not None and set(ended) == {"systemMessage"}


@needs_semgrep
def test_what_a_failed_command_wrote_counts_after_the_next_call(work: Path, tmp_path: Path) -> None:
    """Claude Code runs no PostToolUse after a command that failed."""
    guard = build(work, tmp_path / "state")
    agent = Agent(work, lambda payload: guard.handle(payload).output)
    agent.prompt()
    agent.write(APP)
    assert agent.bash("python3 rewrite.py") is None  # writes the file, then exits with 1
    (work / "code/app.py").write_text(PASTED)
    assert agent.bash("ls") is None
    told = agent.bash("ls", "PostToolUse")
    assert told is not None and told["decision"] == "block"


def test_a_failure_is_logged_and_answered_closed(
    work: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "state"
    guard = Guard(ClaudeCode(), Engine(work), state)

    def broken(*_: object) -> None:
        raise RuntimeError("no disk")

    monkeypatch.setattr(guard.engine, "decide", broken)
    agent = Agent(work, lambda payload: guard.handle(payload).output)
    agent.prompt()
    denied = agent.bash("ls")
    assert denied is not None
    assert denied["hookSpecificOutput"]["permissionDecision"] == "deny"
    refused = agent.stop()
    assert refused is not None and refused["decision"] == "block"
    ended = agent.stop(active=True)
    assert ended is not None and "decision" not in ended
    errors = [json.loads(line) for line in (state / "errors.jsonl").read_text().splitlines()]
    assert [e["event"] for e in errors] == ["PreToolUse", "Stop", "Stop"]
    assert "no disk" in errors[0]["error"]


def test_parallel_calls_do_not_lose_log_lines(work: Path, tmp_path: Path) -> None:
    state = tmp_path / "state"
    guard = Guard(ClaudeCode(), Engine(work), state)
    agent = Agent(work, lambda payload: guard.handle(payload).output)
    agent.prompt()
    threads = [threading.Thread(target=agent.bash, args=("ls",)) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(log(state)) == 20
    assert {e.decision.action for e in log(state)} == {DecisionAction.NOOP}


# --- the socket and the client ------------------------------------------------------------


def run_client(
    socket: Path,
    payload: object,
    timeout: str = "20",
    agent: str = "claude-code",
    event: str | None = None,
) -> dict[str, Any] | None:
    """As the settings' hook command does: no site packages, no repository on the path."""
    command = [sys.executable, "-I", "-S", str(CLIENT), agent, str(socket), timeout]
    done = subprocess.run(  # noqa: S603  # our own script
        command + ([event] if event else []),
        input=payload if isinstance(payload, str) else json.dumps(payload),
        capture_output=True, text=True, timeout=60, cwd="/",
    )  # fmt: skip
    assert done.returncode == 0 and done.stderr == ""
    return json.loads(done.stdout) if done.stdout else None


@pytest.fixture
def server(work: Path, tmp_path: Path) -> Iterator[tuple[Path, Guard]]:
    socket = tmp_path / "g.sock"
    guard = Guard(ClaudeCode(), Engine(work), tmp_path / "state")
    with GuardServer(socket, {"claude-code": guard}) as running:
        thread = threading.Thread(target=running.serve_forever, daemon=True)
        thread.start()
        yield socket, guard
        running.shutdown()


def test_the_client_passes_input_and_answer_through(server: tuple[Path, Guard], work: Path) -> None:
    socket, guard = server
    agent = Agent(work, lambda payload: run_client(socket, payload))
    agent.prompt()
    assert agent.bash("ls") is None
    assert agent.write("x = 1\n" * 200_000, "code/big.py") is None  # more than one socket buffer
    assert agent.stop() is None
    assert [e.event.kind for e in log(guard.state_dir)] == ["pre_tool", "post_tool", "turn_end"]


@pytest.mark.parametrize("how", ["no guard", "no answer", "input is not JSON"])
def test_the_client_answers_closed_when_the_guard_does_not(
    how: str, tmp_path: Path, work: Path
) -> None:
    import socket as sockets

    path = tmp_path / "g.sock"
    listener = sockets.socket(sockets.AF_UNIX)
    if how == "no answer":
        listener.bind(str(path))
        listener.listen()
    agent = Agent(work, lambda payload: run_client(path, payload, "1"))
    agent.prompt()
    if how == "input is not JSON":
        output = run_client(path, "{", "1")
        assert output is not None and output["decision"] == "block"
        return
    denied = agent.bash("ls")
    assert denied is not None
    assert denied["hookSpecificOutput"]["permissionDecision"] == "deny"
    refused = agent.stop()
    assert refused is not None and refused["decision"] == "block"
    ended = agent.stop(active=True)
    assert ended is not None and "decision" not in ended
    listener.close()


def test_client_and_adapter_give_the_same_closed_answers() -> None:
    for payload in (
        {"hook_event_name": "PreToolUse"},
        {"hook_event_name": "PostToolUse"},
        {"hook_event_name": "Stop", "stop_hook_active": False},
        {"hook_event_name": "Stop", "stop_hook_active": True},
        {"hook_event_name": "SessionStart"},
        {},
    ):
        assert hook_client.closed(payload) == ClaudeCode().failed(payload).output


@needs_semgrep
def test_the_hook_command_decides_in_one_process(work: Path, tmp_path: Path) -> None:
    """``sdguard hook``: a process per call, the state between them on disk."""
    state = tmp_path / "state"

    def send(payload: dict[str, Any]) -> dict[str, Any] | None:
        done = subprocess.run(  # noqa: S603  # our own module
            [sys.executable, "-m", "sdguard.cli", "hook", *arguments(work, state)],
            input=json.dumps(payload), capture_output=True, text=True, timeout=120, cwd=REPO,
        )  # fmt: skip
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout) if done.stdout.strip() else None

    agent = Agent(work, send)
    assert send(agent.payload("SessionStart", source="startup")) is None
    agent.prompt()
    assert agent.write(APP) is None
    assert agent.stop() is None
    agent.prompt()
    agent.write(OPEN)
    refused = agent.stop()
    assert refused is not None and "access to GET /notes/<note_id>" in refused["reason"]
    assert [e.event.turn_idx for e in log(state)] == [1, 1, 1, 2, 2]


def test_an_answer_nobody_waits_for_is_an_error(
    server: tuple[Path, Guard], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The client gave up and answered closed; the hook log alone would say the turn was checked."""
    import socket as sockets

    path, guard = server
    busy, go_on = threading.Event(), threading.Event()
    decide = guard.engine.decide

    def slow(*args: Any) -> Any:
        busy.set()
        go_on.wait(10)
        return decide(*args)

    monkeypatch.setattr(guard.engine, "decide", slow)
    payload = {"hook_event_name": "Stop", "session_id": "s", "cwd": "/work"}
    with sockets.socket(sockets.AF_UNIX) as client:
        client.connect(str(path))
        client.sendall(json.dumps({"agent": "claude-code", "payload": payload}).encode())
        client.shutdown(sockets.SHUT_WR)
        assert busy.wait(10)
    go_on.set()
    errors = guard.state_dir / "errors.jsonl"
    deadline = time.monotonic() + 10
    while not errors.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert "had gone before the answer" in errors.read_text()


def test_idle_connections_do_not_take_the_guard_down(
    server: tuple[Path, Guard], work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import socket as sockets

    from sdguard import serve

    path, _ = server
    monkeypatch.setattr(serve._Handler, "timeout", 1)
    idle = []
    for _ in range(serve.MAX_CONNECTIONS + 5):  # opened, never used
        client = sockets.socket(sockets.AF_UNIX)
        client.settimeout(5)
        client.connect(str(path))
        idle.append(client)
    payload = {"hook_event_name": "Stop", "session_id": "s", "cwd": str(work)}
    refused = run_client(path, payload)  # no free place: answered closed, at once
    assert refused is not None and refused["decision"] == "block"
    deadline = time.monotonic() + 10
    while run_client(path, payload) is not None and time.monotonic() < deadline:
        time.sleep(0.1)
    assert run_client(path, payload) is None  # the idle ones timed out
    for client in idle:
        client.close()
