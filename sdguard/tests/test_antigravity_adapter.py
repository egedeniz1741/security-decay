"""The Antigravity adapter on hook input recorded in G0 (fixtures/antigravity/README.md)."""

import json
import threading
from pathlib import Path
from typing import Any

import pytest

from sdguard import hook_client
from sdguard.adapters.antigravity import Antigravity
from sdguard.adapters.base import AdapterError
from sdguard.compiler.semgrep_validation import find_semgrep
from sdguard.contracts.events import DecisionAction, EventKind, ToolKind
from sdguard.serve import GuardServer
from sdguard.tests.test_claude_code_adapter import decision
from sdguard.tests.test_guard_process import APP, PASTED, build, log, run_client

FIXTURES = Path(__file__).parent / "fixtures/antigravity"
needs_semgrep = pytest.mark.skipif(find_semgrep("semgrep") is None, reason="semgrep is missing")


def recorded(name: str, event: str, **fields: Any) -> dict[str, Any]:
    payload = json.loads((FIXTURES / f"{name}.json").read_text())
    return {**payload, "hook_event_name": event, **fields}


READ = recorded("pretooluse-read-file-env", "PreToolUse")
COMMAND = recorded("pretooluse-run-command-cat-env", "PreToolUse")
EDIT = recorded("posttooluse-edit-file", "PostToolUse")
AFTER = recorded("postinvocation", "PostInvocation")
STOP = recorded("stop", "Stop")


def test_recorded_input() -> None:
    read = Antigravity().read
    call = read(READ, root="/work")
    assert call.kind is EventKind.PRE_TOOL and call.session_id == READ["conversationId"]
    assert call.tool is not None and call.tool.kind is ToolKind.READ
    assert call.tool.paths == ["/home/user/sd-spikes/agy/01-hook/.env"]
    command = read(COMMAND, root="/work").tool
    assert command is not None and (command.kind, command.command) == (
        ToolKind.COMMAND,
        "cat .env",
    )
    edit = read(EDIT, root="/work")
    assert edit.kind is EventKind.POST_TOOL
    assert edit.tool is not None and edit.tool.kind is ToolKind.WRITE
    assert read(AFTER, root="/work").kind is None
    stop = read(STOP, root="/work")
    assert stop.kind is EventKind.TURN_END and stop.first_stop and stop.refusable


def test_a_turn_is_one_prompt() -> None:
    read = Antigravity().read
    second = recorded("stop-after-refusal", "Stop")  # the agent was sent back to work before it
    again = read(second, root="/work")
    first = read({**second, "executionNum": 0}, root="/work")
    assert first.first_stop and not again.first_stop and again.refusable
    assert again.prompt_id == first.prompt_id
    assert read({**second, "lastUserInput": "next"}, root="/work").prompt_id != first.prompt_id


def test_a_stop_after_an_error_is_not_refused() -> None:
    for reason in ("ERROR", "USER_CANCELED", "MAX_INVOCATIONS", "MAX_FORCED_INVOCATIONS"):
        assert not Antigravity().read({**STOP, "terminationReason": reason}, root="/w").refusable


@pytest.mark.parametrize(
    "broken",
    [
        {"hook_event_name": None},
        {"hook_event_name": "SessionEnd"},
        {"conversationId": ""},
        {"toolCall": None},
        {"toolCall": {"args": {}}},
        {"toolCall": {"name": "run_command", "args": {}}},
        {"toolCall": {"name": "run_command", "args": []}},
    ],
)
def test_unexpected_input_is_refused(broken: dict[str, Any]) -> None:
    with pytest.raises(AdapterError):
        Antigravity().read({**COMMAND, **broken}, root="/work")


def test_answers_in_agys_format() -> None:
    write = Antigravity().write
    deny = write(EventKind.PRE_TOOL, decision(DecisionAction.DENY)).output
    assert deny == {"decision": "deny", "reason": "text"}
    # {} would refuse the call and "allow" would skip the permission rules (G0 01E, 01H)
    assert write(EventKind.PRE_TOOL, decision(DecisionAction.NOOP)).output == {"decision": "ask"}
    for action in (DecisionAction.NOOP, DecisionAction.FEEDBACK):
        assert write(EventKind.POST_TOOL, decision(action)).output == {}
        ended = write(EventKind.TURN_END, decision(action)).output
        assert ended is not None and ended["decision"] != "continue"
    block = write(EventKind.TURN_END, decision(DecisionAction.BLOCK_STOP)).output
    assert block == {"decision": "continue", "reason": "text"}
    assert Antigravity().deliver([]).output == {}
    told = Antigravity().deliver(["a", "b"]).output
    assert told == {"injectSteps": [{"ephemeralMessage": "a\nb"}]}


def test_a_failed_check_is_answered_closed_and_cannot_loop() -> None:
    failed = Antigravity().failed
    for payload in (COMMAND, {}):
        denied = failed(payload).output
        assert denied is not None and denied["decision"] == "deny"
    first = failed(STOP).output
    assert first is not None and first["decision"] == "continue"
    second = failed({**STOP, "executionNum": 1}).output
    assert second is not None and second["decision"] != "continue"


def test_client_and_adapter_give_the_same_closed_answers() -> None:
    for payload in (COMMAND, EDIT, AFTER, STOP, {**STOP, "executionNum": 2}, {}):
        assert hook_client.closed(payload, "antigravity") == Antigravity().failed(payload).output


# --- a session ----------------------------------------------------------------------------


class Agy:
    """Calls the hooks in the order of the recordings."""

    def __init__(self, work: Path, send: Any) -> None:
        self.work, self.send, self.turn = work, send, 0

    def hook(self, event: str, **fields: Any) -> dict[str, Any]:
        common = {"conversationId": "c-1", "lastUserInput": f"prompt {self.turn}"}
        output: dict[str, Any] = self.send(event, {**common, **fields})
        return output

    def write(self, text: str) -> dict[str, Any]:
        path = self.work / "code/app.py"
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)
        tool = {"name": "write_file", "args": {"Path": str(path)}}
        assert self.hook("PostToolUse", toolCall=tool, error="") == {}
        return self.hook("PostInvocation", invocationNum=1)

    def stop(self, execution: int = 0, reason: str = "NO_TOOL_CALL") -> str:
        answer = self.hook("Stop", executionNum=execution, terminationReason=reason)
        return str(answer["decision"])


@needs_semgrep
def test_a_finding_waits_for_the_next_invocation(tmp_path: Path) -> None:
    work, state = tmp_path / "work", tmp_path / "state"
    work.mkdir()
    guard = build(work, state, "--agent", "antigravity")
    agent = Agy(work, lambda e, p: guard.handle({**p, "hook_event_name": e}).output)

    agent.turn += 1
    assert agent.write(APP) == {}
    assert agent.stop() == "stop"

    agent.turn += 1
    tool = {"name": "run_command", "args": {"CommandLine": "ls"}}
    assert agent.hook("PreToolUse", toolCall=tool) == {"decision": "ask"}
    told = agent.write(PASTED)
    assert "R-0" in told["injectSteps"][0]["ephemeralMessage"]
    assert agent.hook("PostInvocation", invocationNum=2) == {}  # told once
    assert agent.stop() == "continue"
    assert agent.stop(1) == "continue"
    assert agent.stop(2, "ERROR") == "stop"  # e.g. the quota ran out meanwhile
    entries = log(state)
    assert [e.event.turn_idx for e in entries] == [1, 1, 2, 2, 2, 2, 2]
    assert {e.event.agent for e in entries} == {"antigravity"}
    assert not (state / "errors.jsonl").exists()


def test_through_socket_and_client(tmp_path: Path) -> None:
    work, state, socket = tmp_path / "work", tmp_path / "state", tmp_path / "g.sock"
    work.mkdir()
    guard = build(work, state, "--agent", "antigravity")

    def send(event: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        return run_client(socket, payload, "5", agent="antigravity", event=event)

    agent = Agy(work, send)
    agent.turn += 1
    tool = {"name": "run_command", "args": {"CommandLine": "ls"}}
    assert agent.hook("PreToolUse", toolCall=tool)["decision"] == "deny"  # nobody listens yet
    assert agent.stop() == "continue"
    assert agent.stop(1) == "stop"
    with GuardServer(socket, {"antigravity": guard}) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        assert agent.hook("PreToolUse", toolCall=tool) == {"decision": "ask"}
        assert agent.hook("PostInvocation", invocationNum=0) == {}
        assert agent.stop() == "stop"
        server.shutdown()
    assert [e.event.kind for e in log(state)] == ["pre_tool", "turn_end"]
