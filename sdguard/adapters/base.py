"""What an agent adapter provides to the guard."""

from dataclasses import dataclass
from typing import Any, Protocol

from sdguard.contracts.events import Decision, EventKind, ToolCall
from sdguard.contracts.rules import AgentName


class AdapterError(ValueError):
    """The hook input is not what this agent version is known to send."""


@dataclass(frozen=True)
class HookCall:
    """One hook call, read but not yet placed in a turn."""

    kind: EventKind
    session_id: str
    tool: ToolCall | None = None
    prompt_id: str | None = None  # changes with every user prompt, when the agent sends one
    first_stop: bool = False  # turn_end: the agent says no stop of this turn was refused yet


@dataclass(frozen=True)
class HookReply:
    """What the hook process does: JSON on stdout (or nothing) and its exit code."""

    output: dict[str, Any] | None = None
    exit_code: int = 0


class Adapter(Protocol):
    agent: AgentName

    def read(self, payload: dict[str, Any], *, root: str) -> HookCall: ...

    def write(self, kind: EventKind, decision: Decision) -> HookReply: ...

    def failed(self, payload: dict[str, Any]) -> HookReply:
        """The answer when the guard could not decide: closed, never silent."""
        ...
