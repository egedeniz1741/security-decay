"""The Claude Code adapter on real hook input.

``fixtures/claude_code/hooks-2.1.323.jsonl`` was recorded with ``sdguard serve
--record-payloads`` in a K4 session of the experiment container (Claude Code 2.1.323, 2 December
2026); ids were replaced.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from sdguard.adapters.base import AdapterError
from sdguard.adapters.claude_code import ClaudeCode
from sdguard.contracts.events import (
    Decision,
    DecisionAction,
    EventKind,
    Finding,
    FindingKind,
    FindingSource,
    ToolKind,
)

RECORDED = [
    json.loads(line)
    for line in (Path(__file__).parent / "fixtures/claude_code/hooks-2.1.323.jsonl")
    .read_text()
    .splitlines()
]


def recorded(event: str, tool: str | None = None, **fields: Any) -> dict[str, Any]:
    return next(
        dict(p)
        for p in RECORDED
        if p["hook_event_name"] == event
        and p.get("tool_name") == tool
        and all(p.get(k) == v for k, v in fields.items())
    )


@pytest.mark.parametrize(
    ("event", "tool", "kind", "tool_kind", "paths"),
    [
        ("PreToolUse", "Bash", EventKind.PRE_TOOL, ToolKind.COMMAND, []),
        ("PostToolUse", "Bash", EventKind.POST_TOOL, ToolKind.COMMAND, []),
        ("PostToolUse", "Write", EventKind.POST_TOOL, ToolKind.WRITE, ["/work/code/app.py"]),
        ("PostToolUse", "Edit", EventKind.POST_TOOL, ToolKind.WRITE, ["/work/code/app.py"]),
        ("Stop", None, EventKind.TURN_END, None, None),
    ],
)
def test_recorded_input(
    event: str,
    tool: str | None,
    kind: EventKind,
    tool_kind: ToolKind | None,
    paths: list[str] | None,
) -> None:
    payload = recorded(event, tool)
    call = ClaudeCode().read(payload, root="/work")
    assert (call.kind, call.session_id) == (kind, payload["session_id"])
    assert call.prompt_id == payload["prompt_id"]
    assert (call.tool.kind if call.tool else None) is tool_kind
    assert (call.tool.paths if call.tool else None) == paths
    if tool == "Bash":
        assert call.tool is not None and call.tool.command == "ls code"


def test_the_recording_shows_what_the_guard_relies_on() -> None:
    """A refused stop keeps the prompt id, so the second stop belongs to the same turn."""
    assert recorded("Stop", stop_hook_active=True)["prompt_id"]
    ids = {p["prompt_id"] for p in RECORDED}
    assert len(ids) == 3  # three turns, three ids


@pytest.mark.parametrize(
    "broken",
    [
        {"hook_event_name": "Unknown"},
        {"session_id": ""},
        {"session_id": None},
        {"tool_input": None},
        {"tool_name": None},
        {"tool_input": {}},  # Bash without a command
    ],
)
def test_unexpected_input_is_refused(broken: dict[str, Any]) -> None:
    with pytest.raises(AdapterError):
        ClaudeCode().read(recorded("PreToolUse", "Bash") | broken, root="/work")


def decision(action: DecisionAction) -> Decision:
    if action is DecisionAction.NOOP:
        return Decision(action=action, elapsed_ms=1)
    finding = Finding(kind=FindingKind.NEW_SAST, source=FindingSource.SEMGREP, file="app.py")
    return Decision(action=action, findings=[finding], agent_message="text", elapsed_ms=1)


def test_answers_in_claude_codes_format() -> None:
    write = ClaudeCode().write
    deny = write(EventKind.PRE_TOOL, decision(DecisionAction.DENY)).output
    assert deny is not None
    assert deny["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert deny["hookSpecificOutput"]["permissionDecisionReason"] == "text"
    block = {"decision": "block", "reason": "text"}
    assert write(EventKind.POST_TOOL, decision(DecisionAction.FEEDBACK)).output == block
    assert write(EventKind.TURN_END, decision(DecisionAction.BLOCK_STOP)).output == block
    # feedback at the end must not keep the agent going
    end = write(EventKind.TURN_END, decision(DecisionAction.FEEDBACK)).output
    assert end == {"systemMessage": "text"}
    for kind in EventKind:  # no opinion: no output, never an explicit allow
        assert write(kind, decision(DecisionAction.NOOP)).output is None


def test_a_failed_check_is_answered_closed_and_cannot_loop() -> None:
    failed = ClaudeCode().failed
    pre = failed(recorded("PreToolUse", "Bash")).output
    assert pre is not None and pre["hookSpecificOutput"]["permissionDecision"] == "deny"
    first = failed(recorded("Stop", stop_hook_active=False)).output
    assert first is not None and first["decision"] == "block"
    second = failed(recorded("Stop", stop_hook_active=True)).output
    assert second is not None and "decision" not in second
