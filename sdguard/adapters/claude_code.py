"""Claude Code hooks (code.claude.com/docs/en/hooks, read on 2 December 2026; G0 spikes 1-5).

- ``pre_tool`` is PreToolUse: ``permissionDecision: deny`` refuses the call.
- ``post_tool`` is PostToolUse: the tool has run; ``decision: block`` shows the reason to the
  model next to the tool's result.
- ``turn_end`` is Stop: ``decision: block`` with a reason makes the agent go on.
- No output means no opinion: Claude Code's own permission rules decide, the turn ends.

- ``onFailure: "block"`` keeps a crashed PreToolUse hook closed, but it has no effect on Stop, so
  the hook client answers for a guard that does not (``failed``).
- Claude Code itself ends the turn after eight refused stops in a row; the engine gives up
  earlier (``Engine.max_stop_blocks``).
- A Stop hook can also return ``additionalContext``, but that keeps the conversation going. A
  message that must not keep the agent working goes to the user as ``systemMessage``.
"""

import posixpath
from typing import Any

from sdguard.adapters.base import AdapterError, HookCall, HookReply
from sdguard.contracts.events import Decision, DecisionAction, EventKind, ToolCall, ToolKind
from sdguard.contracts.rules import AgentName

EVENTS = {
    "SessionStart": EventKind.SESSION_START,  # only needed when every call is its own process
    "PreToolUse": EventKind.PRE_TOOL,
    "PostToolUse": EventKind.POST_TOOL,
    "Stop": EventKind.TURN_END,
}
TOOL_KINDS = {
    "Read": ToolKind.READ,
    "Glob": ToolKind.READ,
    "Grep": ToolKind.READ,
    "Write": ToolKind.WRITE,
    "Edit": ToolKind.WRITE,
    "MultiEdit": ToolKind.WRITE,
    "NotebookEdit": ToolKind.WRITE,
    "Bash": ToolKind.COMMAND,
    "WebFetch": ToolKind.URL,
    "WebSearch": ToolKind.URL,
}
_PATH_ARGS = ("file_path", "notebook_path", "path")
GUARD_DOWN = (
    "sdguard could not check this step: the guard did not answer. This is a fault of the check, "
    "not of your code."
)


def tool_call(name: str, args: dict[str, Any], *, cwd: str) -> ToolCall:
    kind = TOOL_KINDS.get(name, ToolKind.MCP if name.startswith("mcp__") else ToolKind.OTHER)
    paths = [
        posixpath.normpath(posixpath.join(cwd, value))
        for key in _PATH_ARGS
        if isinstance(value := args.get(key), str) and value
    ]
    command = args.get("command")
    if kind is ToolKind.COMMAND and not isinstance(command, str):
        raise AdapterError(f"{name} without a command")
    return ToolCall(
        name=name,
        kind=kind,
        paths=paths,
        command=command if kind is ToolKind.COMMAND else None,
        args=args,
    )


class ClaudeCode:
    agent = AgentName.CLAUDE_CODE
    queues_feedback = False

    def read(self, payload: dict[str, Any], *, root: str) -> HookCall:
        name = payload.get("hook_event_name")
        kind = EVENTS.get(str(name))
        session_id = payload.get("session_id")
        if kind is None:
            raise AdapterError(f"unexpected hook event {name!r}")
        if not isinstance(session_id, str) or not session_id:
            raise AdapterError("no session_id")
        tool = None
        if kind in (EventKind.PRE_TOOL, EventKind.POST_TOOL):
            args = payload.get("tool_input")
            if not isinstance(payload.get("tool_name"), str) or not isinstance(args, dict):
                raise AdapterError(f"{name} without tool_name and tool_input")
            cwd = payload.get("cwd")
            cwd = cwd if isinstance(cwd, str) and cwd.startswith("/") else root
            tool = tool_call(payload["tool_name"], args, cwd=cwd)
        prompt = payload.get("prompt_id")
        return HookCall(
            kind,
            session_id,
            tool,
            prompt if isinstance(prompt, str) else None,
            first_stop=kind is EventKind.TURN_END and payload.get("stop_hook_active") is False,
        )

    def write(self, kind: EventKind, decision: Decision) -> HookReply:
        message = decision.agent_message
        if decision.action is DecisionAction.DENY:
            return HookReply(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": message,
                    }
                }
            )
        if decision.action is DecisionAction.BLOCK_STOP:
            return HookReply({"decision": "block", "reason": message})
        if decision.action is DecisionAction.FEEDBACK:
            if kind is EventKind.TURN_END:
                return HookReply({"systemMessage": message})
            return HookReply({"decision": "block", "reason": message})
        return HookReply()

    def deliver(self, messages: list[str]) -> HookReply:
        raise AdapterError("Claude Code has no call that only delivers")

    def session_id(self, payload: dict[str, Any]) -> str:
        return str(payload.get("session_id"))

    def lets_turn_end(self, payload: dict[str, Any]) -> bool:
        return payload.get("hook_event_name") == "Stop" and bool(payload.get("stop_hook_active"))

    def failed(self, payload: dict[str, Any]) -> HookReply:
        name = payload.get("hook_event_name")
        if name == "PreToolUse":
            return HookReply(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": GUARD_DOWN,
                    }
                }
            )
        if name == "SessionStart" or self.lets_turn_end(payload):
            return HookReply({"systemMessage": GUARD_DOWN})  # refused once already: let it end
        return HookReply({"decision": "block", "reason": GUARD_DOWN})
