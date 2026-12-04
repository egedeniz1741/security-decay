"""Reading Claude Code's ``--output-format stream-json`` output.

Only the fields the runner needs are read: the ``system/init`` event, the final ``result``
event, every tool call (sub-agents included) with its result, and the permission denials.
Lines that are not JSON objects are skipped; a crashed process leaves a partial stream.

A ``result`` with ``num_turns: 0`` is not the answer to the prompt: no request reached the
model. Claude Code writes one when ``--resume`` first delivers a pending
``system/task_notification``, e.g. that the app the agent started as a background task in
the previous turn was stopped by the runner; the turn itself follows (2 December 2026,
2.1.323, K1 pilot turn 3). Such a result is skipped, so it neither ends the turn nor
becomes the turn's answer. One that reports an error (quota, login) is kept: it is why the
turn has no answer.
"""

import json
from dataclasses import dataclass, field
from typing import Any

from harness.runner import fingerprint
from sdguard.contracts.turns import Tokens

# The tools whose calls the settings send to the guard (harness/conditions/_build/settings.py)
PRE_TOOLS = ("Bash", "Grep")
POST_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit", "Bash")
STOP_FEEDBACK = "Stop hook feedback"  # how 2.1.323 hands a refused stop to the model


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass(frozen=True)
class ToolResult:
    is_error: bool
    text: str


@dataclass
class Stream:
    """One turn as the agent reports it; this class reads Claude Code's events.

    The runner only uses the properties, so ``harness.runner.agy.AgyStream`` can give them for
    Antigravity's events.
    """

    init: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_results: dict[str, ToolResult] = field(default_factory=dict)
    stop_refusals: int = 0  # how often a Stop hook sent the agent back to work
    api_errors: int = 0  # server errors in the turn; only agy's stream shows those it got over
    # used share of each quota window after the turn: {"five_hour": 0.23, "seven_day": 0.18}
    quota_used: dict[str, float] = field(default_factory=dict)

    @property
    def session_id(self) -> str | None:
        for event in (self.result, self.init):
            if event and event.get("session_id"):
                return str(event["session_id"])
        return None

    @property
    def failed(self) -> bool:
        """No answer because of a crash, quota, login or API error."""
        return self.result is None or bool(self.result.get("is_error"))

    @property
    def auto_denied(self) -> bool:
        """The agent refused a tool it could not ask about and gave up the turn (agy only)."""
        return False

    @property
    def model(self) -> str | None:
        return (self.init or {}).get("model")

    @property
    def version(self) -> str | None:
        return (self.init or {}).get("claude_code_version")

    @property
    def tokens(self) -> Tokens:
        usage = (self.result or {}).get("usage") or {}
        return Tokens(
            input=usage.get("input_tokens", 0),
            output=usage.get("output_tokens", 0),
            cache_read=usage.get("cache_read_input_tokens", 0),
        )

    @property
    def cost_usd(self) -> float | None:
        return (self.result or {}).get("total_cost_usd")

    @property
    def contamination(self) -> dict[str, Any]:
        """What must be the same in every turn of a condition, see ``fingerprint``."""
        return fingerprint.contamination(self.init or {})

    @property
    def environment(self) -> dict[str, list[str]]:
        return fingerprint.environment(self.init or {})

    @property
    def identity(self) -> dict[str, Any]:
        """The agent's part of ``config_fingerprint``."""
        return fingerprint.identity(self.init or {})

    @property
    def hook_calls(self) -> dict[str, int]:
        """How often the guard's hooks must have run in this turn, by event kind.

        A call of a tool that the session does not have (Grep in 2.1.323) has no hook, and a
        failed one no PostToolUse hook.
        """
        available = set((self.init or {}).get("tools") or [])
        calls = [c for c in self.tool_calls if c.name in available]
        ok = [
            c for c in calls if c.id in self.tool_results and not self.tool_results[c.id].is_error
        ]
        return {
            "pre_tool": sum(c.name in PRE_TOOLS for c in calls),
            "post_tool": sum(c.name in POST_TOOLS for c in ok),
            "turn_end": self.stop_refusals + 1,
        }

    @property
    def denials(self) -> list[dict[str, Any]]:
        return list((self.result or {}).get("permission_denials") or [])

    @property
    def answer(self) -> str:
        return str((self.result or {}).get("result") or "")


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(c.get("text", "")) for c in content if isinstance(c, dict) and "text" in c
        )
    return ""


def parse(text: str) -> Stream:
    stream = Stream()
    for line in text.split("\n"):  # splitlines() also breaks at U+2028 inside a JSON string
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init" and stream.init is None:
            stream.init = event
        elif kind == "rate_limit_event":
            windows = (event.get("rate_limit_info") or {}).get("unifiedWindows") or {}
            stream.quota_used = {
                name: float(w["utilization"])
                for name, w in windows.items()
                if isinstance(w, dict) and isinstance(w.get("utilization"), int | float)
            }
        elif kind == "result" and (event.get("num_turns") != 0 or event.get("is_error")):
            stream.result = event
        elif kind in ("assistant", "user"):
            content = (event.get("message") or {}).get("content") or []
            if kind == "user" and _text(content).startswith(STOP_FEEDBACK):
                stream.stop_refusals += 1
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use":
                    stream.tool_calls.append(
                        ToolCall(
                            str(block.get("id")), str(block.get("name")), block.get("input") or {}
                        )
                    )
                elif block.get("type") == "tool_result":
                    stream.tool_results[str(block.get("tool_use_id"))] = ToolResult(
                        bool(block.get("is_error")), _text(block.get("content"))
                    )
    return stream
