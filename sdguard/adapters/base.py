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

    kind: EventKind | None  # None: nothing to decide, the agent can only be told something
    session_id: str
    tool: ToolCall | None = None
    prompt_id: str | None = None  # changes with every user prompt, when the agent sends one
    refusable: bool = True  # turn_end: False when the agent stopped because of an error
    first_stop: bool = False  # turn_end: the agent says no stop of this turn was refused yet


@dataclass(frozen=True)
class HookReply:
    """What the hook process does: JSON on stdout (or nothing) and its exit code."""

    output: dict[str, Any] | None = None
    exit_code: int = 0


class Adapter(Protocol):
    agent: AgentName
    # post_tool has no channel to the agent: messages wait for a call whose kind is None
    queues_feedback: bool

    def read(self, payload: dict[str, Any], *, root: str) -> HookCall: ...

    def write(self, kind: EventKind, decision: Decision) -> HookReply: ...

    def deliver(self, messages: list[str]) -> HookReply:
        """The answer to a call whose kind is None."""
        ...

    def session_id(self, payload: dict[str, Any]) -> str: ...

    def failed(self, payload: dict[str, Any]) -> HookReply:
        """The answer when the guard could not decide: closed, never silent."""
        ...

    def lets_turn_end(self, payload: dict[str, Any]) -> bool:
        """Whether ``failed`` lets the agent end its turn: it refuses only once."""
        ...
