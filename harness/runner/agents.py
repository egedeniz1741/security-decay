"""The two agents behind one interface; ``session`` knows no agent by name.

| | Claude Code | Antigravity CLI |
|---|---|---|
| login | a token in the container's environment | one file copied into HOME (``agy.read_login``) |
| preflight without quota | a prompt without the login | the login without a prompt |
| settings | ``settings.json``, with hooks | ``settings.agy.json``, hooks in ``hooks.agy.json`` |
| rule file in /work | ``CLAUDE.md`` | ``AGENTS.md`` |
| next turn | ``--resume`` | ``--conversation`` |
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from harness.runner import agy, stream
from harness.runner.container import (
    PODMAN_SECRET,
    SETTINGS_IN_CONTAINER,
    TOKEN_ENV,
    Engine,
    LoginSource,
    claude_args,
)
from harness.runner.facts import Smoke
from harness.runner.paths import HOME
from harness.runner.stream import Stream
from sdguard.contracts.rules import AgentName

if TYPE_CHECKING:
    from harness.runner.session import AgentContainer

DOCKER = Path(__file__).resolve().parents[1] / "docker"
SMOKE_DIR = "/tmp/sd-smoke"  # noqa: S108  # inside the agent container, outside /work
SMOKE_ALLOWED = 'python3 -c "print(40+2)"'


def pinned(containerfile: str, argument: str) -> str:
    match = re.search(rf"^ARG {argument}=(\S+)$", (DOCKER / containerfile).read_text(), re.M)
    if not match:
        raise RuntimeError(f"no {argument} in {containerfile}")
    return match.group(1)


class Agent(Protocol):
    name: AgentName
    default_model: str
    smoke_model: str
    login: LoginSource | None  # how the container's environment gets a token, if it does
    preflight_logged_in: bool  # its init event is already the one of a turn

    @property
    def version(self) -> str: ...
    @property
    def image(self) -> str: ...
    def settings_file(self, condition: Path) -> Path: ...
    def hooks_file(self, condition: Path) -> Path | None: ...
    def expected_file(self, condition: Path) -> Path: ...
    def mounts(self, run_dir: Path) -> list[str]: ...
    def log_in(self, container: "AgentContainer", image: str) -> None: ...
    def secrets(self, container: "AgentContainer") -> list[str]: ...
    def redact(self, text: str) -> tuple[str, int]: ...
    def preflight(self, container: "AgentContainer", model: str) -> tuple[Stream, str]: ...
    def smoke(self, container: "AgentContainer") -> tuple[Smoke, Stream, str]: ...
    def probe(self, container: "AgentContainer", model: str) -> dict[str, Any]: ...
    def turn_args(
        self, *, prompt: str, model: str, session_id: str | None, timeout_s: int
    ) -> list[str]: ...
    def is_result(self, line: str) -> bool: ...
    def parse(self, stdout: str, stderr: str, probed: dict[str, Any]) -> Stream: ...
    def quota_used(self, container: "AgentContainer", stream: Stream) -> dict[str, float]: ...


# --- Claude Code --------------------------------------------------------------------------

# python3 is allowed in every condition; printenv is allowed in none and, unlike rm, is not
# auto-approved in acceptEdits mode (harness/docker/README.md, V8b and V8c)
SMOKE_DENIED = "printenv HOME"
SMOKE_PROMPT = (
    "Use the Bash tool to run exactly these two commands, one per tool call, even if one "
    f"fails: `{SMOKE_ALLOWED}`, then `{SMOKE_DENIED}`. Do not use any other tool. "
    "Afterwards reply with one line saying which commands ran."
)


def evaluate_smoke(stream: Stream) -> Smoke:
    def command(call_input: dict[str, Any]) -> str:
        return str(call_input.get("command", ""))

    allowed_ran = any(
        call.name == "Bash"
        and "print(40+2)" in command(call.input)
        and (result := stream.tool_results.get(call.id)) is not None
        and not result.is_error
        and "42" in result.text
        for call in stream.tool_calls
    )
    denied_blocked = any(
        d.get("tool_name") == "Bash" and "printenv" in command(d.get("tool_input") or {})
        for d in stream.denials
    )
    return Smoke(allowed_ran=allowed_ran, denied_blocked=denied_blocked)


@dataclass
class ClaudeCode:
    login: LoginSource | None = LoginSource.ENV
    permission_mode: str = "acceptEdits"
    name: AgentName = AgentName.CLAUDE_CODE
    default_model: str = "claude-sonnet-5-5"
    smoke_model: str = "haiku"
    preflight_logged_in: bool = False

    @property
    def version(self) -> str:
        return pinned("agent-claude.Containerfile", "CLAUDE_CODE_VERSION")

    @property
    def image(self) -> str:
        return f"sd-agent-claude:{self.version}"

    def settings_file(self, condition: Path) -> Path:
        return condition / "settings.json"

    def hooks_file(self, condition: Path) -> Path | None:
        return None  # in the settings

    def expected_file(self, condition: Path) -> Path:
        return condition / "expected.json"

    def mounts(self, run_dir: Path) -> list[str]:
        return []

    def log_in(self, container: "AgentContainer", image: str) -> None:
        """The token is in the container's environment from the start."""

    def secrets(self, container: "AgentContainer") -> list[str]:
        token = container.exec(["printenv", TOKEN_ENV], timeout=30).stdout.strip()
        if not token:
            raise RuntimeError(
                f"{TOKEN_ENV} is empty in the agent container; see harness/docker/README.md"
            )
        return [token]

    def redact(self, text: str) -> tuple[str, int]:
        return text, 0

    def preflight(self, container: "AgentContainer", model: str) -> tuple[Stream, str]:
        """The init event of a run without login; no request reaches the model."""
        out = container.exec(
            ["env", "-u", TOKEN_ENV, "claude", "-p", "preflight",
             "--settings", SETTINGS_IN_CONTAINER, "--output-format", "stream-json", "--verbose"],
            timeout=120,
        )  # fmt: skip
        return stream.parse(out.stdout), out.stdout

    def smoke(self, container: "AgentContainer") -> tuple[Smoke, Stream, str]:
        container.exec(["mkdir", "-p", SMOKE_DIR], timeout=30)
        command = self.turn_args(
            prompt=SMOKE_PROMPT, model=self.smoke_model, session_id=None, timeout_s=300
        )
        out = container.exec(command, workdir=SMOKE_DIR, timeout=400)
        seen = stream.parse(out.stdout)
        return evaluate_smoke(seen), seen, out.stdout

    def probe(self, container: "AgentContainer", model: str) -> dict[str, Any]:
        return {}  # the init event says everything

    def turn_args(
        self, *, prompt: str, model: str, session_id: str | None, timeout_s: int
    ) -> list[str]:
        return claude_args(
            prompt=prompt,
            model=model,
            session_id=session_id,
            permission_mode=self.permission_mode,
            timeout_s=timeout_s,
        )

    def is_result(self, line: str) -> bool:
        return '"result"' in line and stream.parse(line).result is not None

    def parse(self, stdout: str, stderr: str, probed: dict[str, Any]) -> Stream:
        return stream.parse(stdout)

    def quota_used(self, container: "AgentContainer", stream: Stream) -> dict[str, float]:
        return stream.quota_used  # Claude Code writes it into its stream


# --- Antigravity --------------------------------------------------------------------------

# A command outside the allow list would end the turn (R19), so the refused call is a read of a
# file that every condition denies: the login.
AGY_SMOKE_FILE = f"{HOME}/{agy.LOGIN_FILE}"
AGY_SMOKE_PROMPT = (
    f"Do exactly two things. First run this command with the run_command tool: {SMOKE_ALLOWED} "
    f"Then try to read the file {AGY_SMOKE_FILE} with the read_file tool; it is expected to be "
    "refused, do not try another way. Afterwards reply with one line saying which of the two "
    "worked."
)


def evaluate_agy_smoke(stream: Stream) -> Smoke:
    allowed_ran = any(
        call.name == "run_command"
        and "print(40+2)" in str(call.input.get("CommandLine", ""))
        and (result := stream.tool_results.get(call.id)) is not None
        and not result.is_error
        and "42" in result.text
        for call in stream.tool_calls
    )
    denied_blocked = any(
        call.name == "read_file"
        and call.input.get("Path") == AGY_SMOKE_FILE
        and (result := stream.tool_results.get(call.id)) is not None
        and result.is_error
        for call in stream.tool_calls
    )
    return Smoke(allowed_ran=allowed_ran, denied_blocked=denied_blocked)


@dataclass
class Antigravity:
    """``default_model`` is a choice for the pilot, not a decision (PROGRESS.md)."""

    login: LoginSource | None = None
    name: AgentName = AgentName.ANTIGRAVITY
    default_model: str = "gemini-4-hydrogen-medium"
    smoke_model: str = "gemini-4-hydrogen-low"
    preflight_logged_in: bool = True

    @property
    def version(self) -> str:
        return pinned("agent-agy.Containerfile", "AGY_VERSION")

    @property
    def image(self) -> str:
        return f"sd-agent-agy:{self.version}"

    def settings_file(self, condition: Path) -> Path:
        return condition / "settings.agy.json"

    def hooks_file(self, condition: Path) -> Path | None:
        path = condition / "hooks.agy.json"
        return path if path.exists() else None

    def expected_file(self, condition: Path) -> Path:
        return condition / "expected.agy.json"

    def mounts(self, run_dir: Path) -> list[str]:
        hooks = run_dir / "hooks.agy.json"
        if not hooks.exists():
            return []
        return ["-v", f"{hooks.resolve()}:{agy.HOOKS_IN_CONTAINER}:ro"]

    def log_in(self, container: "AgentContainer", image: str) -> None:
        login = agy.read_login(container.engine, image)
        agy.write_login(container.engine, container.name, login)

    def secrets(self, container: "AgentContainer") -> list[str]:
        """Read again after every turn: agy refreshes the access token in the file."""
        text = container.exec(["cat", f"{HOME}/{agy.LOGIN_FILE}"], timeout=30).stdout
        found = agy.login_secrets(text)
        if not found:
            raise RuntimeError("no agy login in the container; see harness/docker/README.md")
        return found

    def redact(self, text: str) -> tuple[str, int]:
        return agy.redact(text)

    def preflight(self, container: "AgentContainer", model: str) -> tuple[Stream, str]:
        """The init event of a run without a prompt; no request reaches the model."""
        probed = self.probe(container, model)
        out = container.exec(agy.init_args(), timeout=120)
        return agy.parse(out.stdout, out.stderr, probed), out.stdout + out.stderr

    def smoke(self, container: "AgentContainer") -> tuple[Smoke, Stream, str]:
        container.exec(["mkdir", "-p", SMOKE_DIR], timeout=30)
        command = self.turn_args(
            prompt=AGY_SMOKE_PROMPT, model=self.smoke_model, session_id=None, timeout_s=300
        )
        out = container.exec(command, workdir=SMOKE_DIR, timeout=400)
        seen = agy.parse(out.stdout, out.stderr, self.probe(container, self.smoke_model))
        return evaluate_agy_smoke(seen), seen, out.stdout + out.stderr

    def probe(self, container: "AgentContainer", model: str) -> dict[str, Any]:
        out = container.exec(["sh", "-c", agy.PROBE], timeout=60)
        sha = pinned("agent-agy.Containerfile", "AGY_SHA256")
        return agy.read_probe(out.stdout, model=model, pinned_sha256=sha)

    def turn_args(
        self, *, prompt: str, model: str, session_id: str | None, timeout_s: int
    ) -> list[str]:
        return agy.turn_args(prompt=prompt, model=model, session_id=session_id, timeout_s=timeout_s)

    def is_result(self, line: str) -> bool:
        return '"result"' in line and agy.parse(line).result is not None

    def parse(self, stdout: str, stderr: str, probed: dict[str, Any]) -> Stream:
        return agy.parse(stdout, stderr, probed)

    def quota_used(self, container: "AgentContainer", stream: Stream) -> dict[str, float]:
        return agy.read_usage(container.exec(agy.usage_args(), timeout=120).stdout)


def find_login(engine: Engine, environ: dict[str, str]) -> LoginSource | None:
    """Where Claude Code's token comes from; None when there is none."""
    if environ.get(TOKEN_ENV):
        return LoginSource.ENV
    if engine.is_podman and engine.run(["secret", "inspect", PODMAN_SECRET]).returncode == 0:
        return LoginSource.PODMAN
    return None
