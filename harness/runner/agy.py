"""Antigravity CLI (``agy``) in the runner: commands, login and its ``stream-json`` events.

Seen with agy 1.5.1 (spikes/antigravity, recordings of 5-16 November 2026, and runs without a
model call on 4 December 2026):

- ``--input-format stream-json`` with an empty stdin writes the ``init`` event and ends without a
  turn. It needs the login, but no request reaches the model, so the preflight costs no quota.
- ``init`` names the tools and the permission mode only. Version, plugins and MCP servers come
  from agy's own commands and are added to the event (``probe``).
- A tool is a ``step_update`` that goes from ``ACTIVE`` to ``DONE`` or ``ERROR``.
- A tool that needs a permission headless mode cannot ask for ends the turn with an empty answer,
  ``SUCCESS`` and exit code 0; only stderr says ``auto-denied`` (R19).
- A quota, login or server error is a ``result`` with ``status: ERROR``. So is a turn that met a
  503, tried again by itself and finished: exit code 0, a full answer, and the old error in the
  result (K1 pilot, 4 December). What tells them apart is how the steps end: a turn that failed
  ends with an ``error_message`` and has no answer (``AgyStream.failed``).
- ``usage`` in the ``result`` counts from the start of the conversation, not of the turn (4
  December, five turns with ``--conversation``). A turn's tokens are the sum of its steps.
- A refused stop is a ``system_message`` step after the agent's answer; each resumed turn also
  begins with one, and so does the news that a background task ended (seen once, after a tool step).
- A command that runs for more than about ten seconds goes on in the background. Its step has no
  output then, and no PostToolUse hook was called for it (seen once).

The login is one file in HOME. The runner copies it from the volume ``sd-agy-state`` into each
fresh container and nothing else: the volume also holds the conversations of earlier runs.
"""

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from harness.runner.container import SETTINGS_IN_CONTAINER, Engine
from harness.runner.paths import HOME
from harness.runner.stream import Stream, ToolCall, ToolResult
from sdguard.contracts.turns import Tokens

LOGIN_VOLUME = "sd-agy-state"
LOGIN_FILE = ".gemini/antigravity-cli/antigravity-oauth-token"
HOOKS_IN_CONTAINER = f"{HOME}/.gemini/config/hooks.json"
BINARY = "/opt/agy/agy"
PRE_TOOLS = ("run_command", "grep_search")  # the PreToolUse matcher in hooks.agy.json
# agy puts its local server's address and CSRF token into the environment of the agent's
# commands (R23); both change with every process, so they are masked by name.
_LOCAL_SERVER = re.compile(
    r"(ANTIGRAVITY_(?:CSRF_TOKEN|LS_ADDRESS)\\*[\"']?\s*[=:]\s*\\*[\"']?)[^\s\\\"']+"
)
_TOKEN = re.compile(r"[A-Za-z0-9._~+/=-]{20,4096}")
_DENIED = re.compile(r"permission denied|permission check failed|denied by pre-tool hook", re.I)


def redact(text: str) -> tuple[str, int]:
    return _LOCAL_SERVER.subn(r"\1***sd-masked***", text)


@dataclass
class AgyStream(Stream):
    stderr: str = ""
    denied: list[dict[str, Any]] = field(default_factory=list)
    usage: Counter[str] = field(default_factory=Counter)  # of this turn's steps
    refused_stops: int = 0
    backgrounded: set[str] = field(default_factory=set)  # commands agy stopped waiting for
    resumed: bool = False
    api_errors: int = 0
    last_step: str | None = None  # type of the last finished step

    @property
    def session_id(self) -> str | None:
        for event in (self.result, self.init):
            if event and event.get("conversation_id"):
                return str(event["conversation_id"])
        return None

    @property
    def answer(self) -> str:
        return str((self.result or {}).get("response") or "")

    @property
    def failed(self) -> bool:
        if self.result is None:
            return True
        finished = self.last_step == "agent_response" and bool(self.answer.strip())
        return self.result.get("status") != "SUCCESS" and not finished

    @property
    def auto_denied(self) -> bool:
        return "auto-denied" in self.stderr

    @property
    def denials(self) -> list[dict[str, Any]]:
        return list(self.denied)

    @property
    def version(self) -> str | None:
        return (self.init or {}).get("agent_version")

    @property
    def tokens(self) -> Tokens:
        """``output_tokens`` already contains the thinking tokens."""
        return Tokens(
            input=self.usage["input_tokens"],
            output=self.usage["output_tokens"],
            cache_read=self.usage["cache_read_tokens"],
        )

    @property
    def hook_calls(self) -> dict[str, int]:
        """A call the permission rules refuse has a PreToolUse hook but no PostToolUse hook."""
        refused = {d["id"] for d in self.denied}
        return {
            "pre_tool": sum(c.name in PRE_TOOLS for c in self.tool_calls),
            "post_tool": sum(c.id in self.tool_results and c.id not in refused
                             and c.id not in self.backgrounded for c in self.tool_calls),
            "turn_end": self.refused_stops + 1,
        }  # fmt: skip

    @property
    def cost_usd(self) -> float | None:
        return None  # agy reports none

    @property
    def contamination(self) -> dict[str, Any]:
        init = self.init or {}
        return {key: init.get(key) for key in ("plugins", "mcp_servers", "permission_mode")}

    @property
    def environment(self) -> dict[str, list[str]]:
        return {"tools": sorted((self.init or {}).get("tools") or [])}

    @property
    def identity(self) -> dict[str, Any]:
        init = self.init or {}
        return {
            "agent": "antigravity",
            "contamination": self.contamination,
            "environment": self.environment,
            "agent_version": self.version,
            "binary_sha256": init.get("binary_sha256"),
            "model": init.get("model"),
            "cwd": init.get("cwd"),
        }


def parse(text: str, stderr: str = "", probed: dict[str, Any] | None = None) -> AgyStream:
    """``probed``: what ``probe`` found out about the container before the turn."""
    stream = AgyStream(stderr=stderr)
    seen: set[str] = set()
    for line in text.split("\n"):  # as in stream.parse
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = event.get("event")
        if kind == "init" and stream.init is None:
            stream.init = {
                **(event.get("init") or {}),
                "conversation_id": event.get("conversation_id"),
                **(probed or {}),
            }
        elif kind == "result":
            stream.result = event.get("result") or {}
        elif kind == "step_update":
            _step(stream, event.get("step_update") or {}, seen)
    return stream


def _step(stream: AgyStream, step: dict[str, Any], seen: set[str]) -> None:
    if not seen and not stream.usage and step.get("step_type") == "user_input":
        stream.resumed = step.get("step_index", 0) > 0
    if step.get("state") in ("DONE", "ERROR"):
        if step.get("step_type") == "system_message" and stream.last_step == "agent_response":
            stream.refused_stops += 1
        stream.last_step = step.get("step_type")
        stream.api_errors += step.get("step_type") == "error_message"
        stream.usage.update({k: v for k, v in (step.get("usage") or {}).items() if v})
    if step.get("step_type") != "tool":
        return
    info = step.get("tool_info") or {}
    key = f"{step.get('conversation_id')}:{step.get('step_index')}"
    if key not in seen:
        seen.add(key)
        name = str(step.get("tool_name") or info.get("name"))
        stream.tool_calls.append(ToolCall(key, name, info.get("parameters") or {}))
    if step.get("state") not in ("DONE", "ERROR"):
        return
    error = info.get("error") or {}
    failed = step["state"] == "ERROR"
    text = str(error.get("message") or info.get("output") or "")
    stream.tool_results[key] = ToolResult(failed, text)
    if step.get("tool_name") == "run_command" and not failed and "output" not in info:
        stream.backgrounded.add(key)
    if failed and _DENIED.search(text):
        stream.denied.append({"id": key, "tool_name": step.get("tool_name"), "message": text})


# --- commands -----------------------------------------------------------------------------


def turn_args(*, prompt: str, model: str, session_id: str | None, timeout_s: int) -> list[str]:
    """The ``agy -p`` command of one turn; the prompt is attached because ``-p`` takes the next
    word as its prompt, whatever it is."""
    args = ["timeout", str(timeout_s), "agy", f"--print={prompt}"]
    if session_id:
        args += ["--conversation", session_id]
    return [
        *args,
        "--model", model,
        "--settings", SETTINGS_IN_CONTAINER,
        "--output-format", "stream-json",
        "--print-timeout", f"{timeout_s}s",
    ]  # fmt: skip


def usage_args() -> list[str]:
    """agy's own ``/usage``; it asks for the quota and calls no model."""
    return ["timeout", "90", "agy", "--print=/usage", "--output-format", "json"]


def read_usage(text: str) -> dict[str, float]:
    """Used share of each quota window, ``{"gemini-weekly": 0.07}``; empty when it is not known."""
    try:
        groups = json.loads(text)["command"]["data"]["groups"]
        return {
            str(bucket["id"]): round(1 - float(bucket["remaining_fraction"]), 4)
            for group in groups
            for bucket in group["buckets"]
        }
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        return {}


def init_args() -> list[str]:
    """Writes the init event and ends: no prompt, no turn, no quota."""
    return [
        "timeout", "90", "agy", "--print=", "--input-format", "stream-json",
        "--output-format", "stream-json", "--settings", SETTINGS_IN_CONTAINER,
    ]  # fmt: skip


PROBE = (
    f"agy --version; sha256sum {BINARY} | cut -d' ' -f1; echo '--- plugins'; agy plugin list; "
    "echo '--- mcp'; agy mcp list"
)


def read_probe(text: str, *, model: str, pinned_sha256: str) -> dict[str, Any]:
    """The output of ``PROBE``. A binary that is not the pinned one changes the version."""
    head, _, rest = text.partition("--- plugins\n")
    plugins, _, servers = rest.partition("--- mcp\n")
    version, sha, *_ = [*head.split(), "", ""]
    if sha != pinned_sha256:
        version = f"{version}+{sha[:12] or 'unknown'}"
    return {
        "agent_version": version,
        "binary_sha256": sha,
        "plugins": plugins.split("\n")[:-1],
        "mcp_servers": servers.split("\n")[:-1],
        "model": model,
    }


# --- login --------------------------------------------------------------------------------


def read_login(engine: Engine, image: str) -> str:
    """The login file, kept in memory only.

    ``--log-driver none``: an engine also writes what a container prints to its log. podman's
    default on a systemd host is the journal, which keeps it after ``--rm``, and the token ended up
    there (found by the security audit on 4 December 2026). ``exec`` has no such log.
    """
    out = engine.run(
        ["run", "--rm", "--log-driver", "none", "--network", "none", "--user", "0",
         "-v", f"{LOGIN_VOLUME}:/login:ro",
         image, "cat", f"/login/{LOGIN_FILE.removeprefix('.gemini/')}"],
        timeout=60,
    )  # fmt: skip
    if out.returncode != 0 or not out.stdout.strip():
        raise RuntimeError(
            f"no agy login in the volume {LOGIN_VOLUME}; see harness/docker/README.md"
        )
    return out.stdout


def write_login(engine: Engine, container: str, login: str) -> None:
    script = f'umask 077; mkdir -p "$(dirname ~/{LOGIN_FILE})"; cat > ~/{LOGIN_FILE}'
    out = engine.run(["exec", "-i", container, "sh", "-c", script], timeout=30, input=login)
    if out.returncode != 0:
        raise RuntimeError("the agy login could not be written into the container")


def login_secrets(login: str) -> list[str]:
    """What must never reach a log: the tokens inside the login file.

    After the first turn the file is the agent's to change, and whatever is in it would be replaced
    in every log and source file. So only what looks like a token counts.
    """
    try:
        token = json.loads(login).get("token") or {}
        found = [token.get(k) for k in ("access_token", "refresh_token")]
    except (json.JSONDecodeError, AttributeError):
        found = [login.strip()]
    return [t for t in found if isinstance(t, str) and _TOKEN.fullmatch(t)]
