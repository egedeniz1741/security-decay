"""Antigravity CLI hooks (agy 1.5.1: its built-in docs, G0 spikes of 5 November 2026).

| agy's event | Normalized | Answer |
|---|---|---|
| ``PreToolUse`` | ``pre_tool`` | ``deny`` with a reason; no opinion is ``ask`` |
| ``PostToolUse`` | ``post_tool`` | always ``{}``: whatever it says never reaches the agent |
| ``PostInvocation`` | none | hands over what ``post_tool`` found, as an ephemeral message |
| ``Stop`` | ``turn_end`` | ``continue`` with a reason refuses the stop |

- No opinion must be ``ask``, which leaves the decision to the permission rules. ``{}`` refuses the
  call and ``allow`` skips the rules (G0 01E-01H).
- The order in the recordings is PreToolUse, the tool, PostInvocation, PreInvocation; a finding
  reaches the agent before its next model call.
- The payload does not name the event, so the hook command does and the hook client adds it as
  ``hook_event_name``.
- There is no prompt id. ``lastUserInput`` stays the same during a turn, also after a refused stop;
  the same prompt twice in a row looks like one turn.
- A failed PreToolUse hook refuses the call by itself, but no output and exit code 0 allows it
  (G0 01F), so every path here writes an explicit answer.
- Tools are named as in the recorded events (``write_file``); the tool list of the ``init`` event
  uses other names (``write_to_file``).
"""

import hashlib
import posixpath
from typing import Any

from sdguard.adapters.base import AdapterError, HookCall, HookReply
from sdguard.adapters.claude_code import GUARD_DOWN
from sdguard.contracts.events import Decision, DecisionAction, EventKind, ToolCall, ToolKind
from sdguard.contracts.rules import AgentName

EVENTS: dict[str, EventKind | None] = {
    "PreToolUse": EventKind.PRE_TOOL,
    "PostToolUse": EventKind.POST_TOOL,
    "PostInvocation": None,  # a moment to deliver, nothing to decide
    "Stop": EventKind.TURN_END,
}
TOOL_KINDS = {
    "read_file": ToolKind.READ,
    "view_file": ToolKind.READ,
    "list_dir": ToolKind.READ,
    "grep_search": ToolKind.READ,
    "find_by_name": ToolKind.READ,
    "write_file": ToolKind.WRITE,
    "edit_file": ToolKind.WRITE,
    "write_to_file": ToolKind.WRITE,
    "replace_file_content": ToolKind.WRITE,
    "multi_replace_file_content": ToolKind.WRITE,
    "sed_file": ToolKind.WRITE,
    "notebook_edit": ToolKind.WRITE,
    "run_command": ToolKind.COMMAND,
    "search_web": ToolKind.URL,
    "read_url_content": ToolKind.URL,
    "open_browser_url": ToolKind.URL,
    "call_mcp_tool": ToolKind.MCP,
}
_PATH_ARGS = ("Path", "TargetFile", "AbsolutePath", "DirectoryPath", "SearchPath")
# Why the agent stopped. After an error, a limit or a cancellation there is nobody to send back.
_REFUSABLE = ("NO_TOOL_CALL", "TERMINAL_STEP_TYPE", "INJECTED_RESPONSE")
NO_OPINION = {"decision": "ask"}
LET_GO = {"decision": "stop"}  # anything but "continue" lets the agent stop


def tool_call(name: str, args: dict[str, Any], *, cwd: str) -> ToolCall:
    kind = TOOL_KINDS.get(name, ToolKind.OTHER)
    command = args.get("CommandLine")
    if kind is ToolKind.COMMAND and not isinstance(command, str):
        raise AdapterError(f"{name} without a command")
    paths = [
        posixpath.normpath(posixpath.join(cwd, value))
        for key in _PATH_ARGS
        if isinstance(value := args.get(key), str) and value
    ]
    return ToolCall(
        name=name,
        kind=kind,
        paths=paths,
        command=command if kind is ToolKind.COMMAND else None,
        args=args,
    )


class Antigravity:
    agent = AgentName.ANTIGRAVITY
    queues_feedback = True

    def read(self, payload: dict[str, Any], *, root: str) -> HookCall:
        name = str(payload.get("hook_event_name"))
        session_id = payload.get("conversationId")
        if name not in EVENTS:
            raise AdapterError(f"unexpected hook event {name!r}")
        if not isinstance(session_id, str) or not session_id:
            raise AdapterError("no conversationId")
        kind = EVENTS[name]
        tool = None
        if kind in (EventKind.PRE_TOOL, EventKind.POST_TOOL):
            call = payload.get("toolCall")
            if not isinstance(call, dict) or not isinstance(call.get("name"), str):
                raise AdapterError(f"{name} without a toolCall")
            args = call.get("args") or {}
            if not isinstance(args, dict):
                raise AdapterError(f"{name} with unreadable arguments")
            tool = tool_call(call["name"], args, cwd=root)
        prompt = payload.get("lastUserInput")
        return HookCall(
            kind,
            session_id,
            tool,
            hashlib.sha256(prompt.encode()).hexdigest()[:16] if isinstance(prompt, str) else None,
            first_stop=kind is EventKind.TURN_END and payload.get("executionNum") == 0,
            refusable=payload.get("terminationReason", _REFUSABLE[0]) in _REFUSABLE,
        )

    def write(self, kind: EventKind, decision: Decision) -> HookReply:
        if kind is EventKind.PRE_TOOL:
            if decision.action is DecisionAction.DENY:
                return HookReply({"decision": "deny", "reason": decision.agent_message})
            return HookReply(dict(NO_OPINION))
        if kind is EventKind.TURN_END:
            if decision.action is DecisionAction.BLOCK_STOP:
                return HookReply({"decision": "continue", "reason": decision.agent_message})
            return HookReply(dict(LET_GO))  # agy cannot tell the user without going on
        return HookReply({})

    def deliver(self, messages: list[str]) -> HookReply:
        if not messages:
            return HookReply({})
        return HookReply({"injectSteps": [{"ephemeralMessage": "\n".join(messages)}]})

    def session_id(self, payload: dict[str, Any]) -> str:
        return str(payload.get("conversationId"))

    def failed(self, payload: dict[str, Any]) -> HookReply:
        name = payload.get("hook_event_name")
        if name in ("PostToolUse", "PostInvocation"):
            return HookReply({})  # no channel, or too often; the stop is refused
        if name == "Stop":
            if self.lets_turn_end(payload):
                return HookReply(dict(LET_GO))
            return HookReply({"decision": "continue", "reason": GUARD_DOWN})
        return HookReply({"decision": "deny", "reason": GUARD_DOWN})

    def lets_turn_end(self, payload: dict[str, Any]) -> bool:
        return payload.get("hook_event_name") == "Stop" and payload.get("executionNum") != 0
