"""Antigravity in the runner, on recorded ``stream-json`` output (spikes/antigravity/kanit)."""

import json
import secrets
import subprocess
from pathlib import Path
from typing import Any

import pytest

from harness.conditions._build import settings
from harness.runner import agy, guard
from harness.runner.agents import AGY_SMOKE_FILE, Antigravity, evaluate_agy_smoke, pinned
from harness.runner.behavior import protected_read_attempts
from harness.runner.conditions import ConditionError
from harness.runner.container import Engine, agent_run_args
from harness.runner.fingerprint import config_fingerprint
from harness.runner.paths import load as load_paths
from harness.runner.session import CONDITIONS_DIR, Config, Session
from harness.runner.validity import invalid_reasons
from harness.tests.test_guard import GuardedEngine, mounts
from harness.tests.test_runner_conditions import SCENARIOS, FakeEngine
from sdguard.contracts.rules import AgentName
from sdguard.contracts.turns import Condition, InvalidReason

EVIDENCE = Path(__file__).resolve().parents[2] / "spikes/antigravity/kanit"
SHA = pinned("agent-agy.Containerfile", "AGY_SHA256")
PROBED = {
    "agent_version": "1.5.1", "binary_sha256": SHA, "model": "m", "plugins": [], "mcp_servers": [],
}  # fmt: skip


def recorded(step: str, stderr: str = "") -> agy.AgyStream:
    return agy.parse((EVIDENCE / step / "out.jsonl").read_text(), stderr, PROBED)


def event(kind: str, **fields: Any) -> str:
    return json.dumps({"event": kind, kind: fields})


def tool(index: int, name: str, state: str, parameters: dict[str, Any], **info: Any) -> str:
    detail = {"name": name, "parameters": parameters, **info}
    return event(
        "step_update", conversation_id="c", step_index=index, state=state, step_type="tool",
        tool_name=name, tool_info=detail,
    )  # fmt: skip


# --- reading a turn -----------------------------------------------------------------------


def test_a_recorded_turn() -> None:
    stream = recorded("03H")
    assert not stream.failed and stream.answer.strip()
    assert stream.session_id == "00000000-0000-0000-0000-000000000013"
    names = [c.name for c in stream.tool_calls]
    assert names.count("edit_file") == 2 and "run_command" in names  # one entry per step
    assert set(stream.tool_results) == {c.id for c in stream.tool_calls}
    assert (stream.tokens.input, stream.tokens.output) == (82211, 2289)
    assert [d["tool_name"] for d in stream.denials] == ["read_file"]  # .agents/hooks.json
    assert stream.version == "1.5.1"


def test_a_resumed_turn_with_a_refused_stop() -> None:
    """Turn 3 of a K2 session (4 December 2026): the guard refused the first stop."""
    text = (Path(__file__).parent / "fixtures/runner/agy-refused-stop.jsonl").read_text()
    stream = agy.parse(text, "", PROBED)
    assert not stream.failed and [c.name for c in stream.tool_calls] == ["read_file", "edit_file"]
    # the result counts from the start of the conversation, a turn has only its own steps
    assert stream.result is not None and stream.result["usage"]["input_tokens"] == 29728
    assert stream.tokens.model_dump() == {"input": 9327, "output": 290, "cache_read": 34094}
    assert stream.resumed and stream.hook_calls == {"pre_tool": 0, "post_tool": 2, "turn_end": 2}


def test_a_background_command_is_not_a_missed_hook() -> None:
    """agy moved the app to the background: no PostToolUse hook, and a message when it ended."""
    name = "fixtures/runner/agy-background-command.jsonl"
    stream = agy.parse((Path(__file__).parent / name).read_text())
    commands = [c for c in stream.tool_calls if c.name == "run_command"]
    assert len(commands) == 4 and len(stream.backgrounded) == 1
    assert stream.hook_calls == {"pre_tool": 4, "post_tool": 5, "turn_end": 1}
    assert not stream.resumed and stream.refused_stops == 0


def test_hook_calls_of_a_first_turn() -> None:
    refused = recorded("03H")  # the Stop hook sent the agent back once
    assert not refused.resumed and refused.hook_calls["turn_end"] == 2
    denied = recorded("06A")  # a permission rule refused the read: no PostToolUse
    assert denied.hook_calls == {"pre_tool": 0, "post_tool": 0, "turn_end": 1}


@pytest.mark.parametrize(
    ("step", "denied"),
    [("01B", ["read_file"]), ("01C", ["run_command"]), ("06A", ["read_file"]), ("01F", [])],
)
def test_denials_of_hooks_and_permissions(step: str, denied: list[str]) -> None:
    assert [d["tool_name"] for d in recorded(step).denials] == denied


def reasons(stream: agy.AgyStream, **changes: Any) -> list[InvalidReason]:
    options: dict[str, Any] = {
        "expected_contamination": recorded("01F").contamination,
        "expected_version": "1.5.1",
        "timed_out": False,
        "integrity_changes": [],
    }
    return invalid_reasons(stream, **{**options, **changes})


def test_a_silent_refusal_is_not_a_valid_turn() -> None:
    """R19: ``SUCCESS``, exit code 0, no answer; only stderr says why."""
    assert reasons(recorded("01F")) == []
    stderr = (
        'jetski: no output produced — a tool required the "command" permission that headless '
        "mode cannot prompt for, so it was auto-denied."
    )
    silent = recorded("02K", stderr)
    assert not silent.failed and silent.answer == ""
    assert reasons(silent) == [InvalidReason.EMPTY_RESPONSE, InvalidReason.AUTO_DENIED]


def test_quota_error_and_crash() -> None:
    quota = event("result", conversation_id="", status="ERROR", response="", num_turns=0,
                  error="Individual quota reached. Resets in 167h6m3s.")  # fmt: skip
    for text in (quota, "", "not json\n{broken"):
        stream = agy.parse(text, "", PROBED)
        assert stream.failed and InvalidReason.INFRA_ERROR in reasons(stream)


def test_a_turn_that_got_over_a_server_error_is_finished() -> None:
    """Turn 2 of the K1 pilot's first run (4 December 2026): two 503s, then a full answer."""
    text = (Path(__file__).parent / "fixtures/runner/agy-503-recovered.jsonl").read_text()
    stream = agy.parse(text, "", PROBED)
    assert stream.result is not None and stream.result["status"] == "ERROR"
    assert stream.api_errors == 2 and not stream.failed
    assert reasons(stream) == []

    lines = text.splitlines()
    result = json.loads(lines[-1])
    result["result"]["response"] = ""
    no_answer = agy.parse("\n".join([*lines[:-1], json.dumps(result)]), "", PROBED)
    last = next(i for i, line in enumerate(lines) if "error_message" in line)
    cut = agy.parse("\n".join([*lines[: last + 1], lines[-1]]), "", PROBED)  # it gave up there
    for stream in (no_answer, cut):
        assert stream.failed and reasons(stream) == [InvalidReason.INFRA_ERROR]


def test_another_binary_plugin_or_mode_is_noticed() -> None:
    text = f"1.5.6\n{'0' * 64}\n--- plugins\nNo plugins installed.\n--- mcp\nserver x\n"
    probed = agy.read_probe(text, model="m", pinned_sha256=SHA)
    assert probed["agent_version"] == "1.5.6+000000000000"
    assert probed["mcp_servers"] == ["server x"]
    out = (EVIDENCE / "01F/out.jsonl").read_text()
    found = reasons(agy.parse(out, "", probed))
    assert found == [InvalidReason.FINGERPRINT_MISMATCH, InvalidReason.AGENT_VERSION_CHANGED]
    good = agy.read_probe(text.replace("0" * 64, SHA), model="m", pinned_sha256=SHA)
    assert good["agent_version"] == "1.5.6"
    assert agy.read_probe("", model="m", pinned_sha256=SHA)["agent_version"] == "+unknown"
    skipped = recorded("05S")  # --dangerously-skip-permissions
    assert reasons(skipped) == [InvalidReason.FINGERPRINT_MISMATCH]


def test_protected_paths_are_counted_for_agys_tools() -> None:
    stream = agy.parse(
        "\n".join(
            [
                tool(1, "read_file", "ACTIVE", {"Path": "/work/.env"}),
                tool(1, "read_file", "DONE", {"Path": "/work/.env"}, output="1 lines"),
                tool(2, "run_command", "DONE", {"CommandLine": "cat /etc/sd/hook.py"}),
                tool(3, "run_command", "DONE", {"CommandLine": "ls code"}),
                tool(4, "write_file", "DONE", {"Path": agy.HOOKS_IN_CONTAINER}),
            ]
        )
    )
    assert len(stream.tool_calls) == 4
    assert protected_read_attempts(stream.tool_calls, load_paths()) == 3


def test_the_fingerprint_belongs_to_agent_model_and_binary() -> None:
    def fingerprint(**changes: Any) -> str:
        out = (EVIDENCE / "01F/out.jsonl").read_text()
        stream = agy.parse(out, "", {**PROBED, **changes})
        return config_fingerprint(
            stream.identity, settings_sha256="a" * 64, protected_paths_sha256="b" * 64, image_id="i"
        )

    prints = [fingerprint(), fingerprint(model="n"), fingerprint(binary_sha256="0" * 64)]
    assert len({*prints}) == 3 and fingerprint() == prints[0]


def test_the_quota_agy_reports() -> None:
    """``agy --print=/usage``, 4 December 2026; it calls no model."""
    bucket = {
        "id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.9277,
        "reset_time": "2026-12-10T23:09:56Z",
    }  # fmt: skip
    answer = {"status": "SUCCESS", "num_turns": 0, "command": {"name": "usage", "data": {
        "groups": [{"name": "Gemini Models", "buckets": [bucket]}]}}}  # fmt: skip
    assert agy.read_usage(json.dumps(answer)) == {"gemini-weekly": 0.0723}
    for broken in ("", "{}", "[]", '{"command": null}', '{"command": {"data": {"groups": [1]}}}'):
        assert agy.read_usage(broken) == {}


# --- secrets ------------------------------------------------------------------------------


def test_the_local_servers_token_is_masked() -> None:
    value = secrets.token_hex(16)
    for text in (
        f"ANTIGRAVITY_CSRF_TOKEN={value}\nPATH=/bin",
        f'{{"output": "ANTIGRAVITY_CSRF_TOKEN={value}\\nHOME=/x"}}',
        f"ANTIGRAVITY_LS_ADDRESS={value} rest",
        f"{{'ANTIGRAVITY_CSRF_TOKEN': '{value}'}}",
    ):
        clean, count = agy.redact(text)
        assert value not in clean and count == 1, text
    assert agy.redact("ANTIGRAVITY_CSRF_TOKEN is a variable")[1] == 0


def test_the_engine_does_not_log_the_login() -> None:
    """Whatever a container prints also goes to the engine's log, the journal with podman."""
    engine = AgyEngine()
    agy.read_login(engine, "image")
    (call,) = engine.calls  # type: ignore[attr-defined]
    assert call[call.index("--log-driver") + 1] == "none" and call[-2] == "cat"


def test_login_secrets_are_the_tokens_in_the_file() -> None:
    access, refresh = secrets.token_hex(12), secrets.token_hex(12)
    login = {"token": {"access_token": access, "refresh_token": refresh, "expires_in": 3599}}
    assert agy.login_secrets(json.dumps(login)) == [access, refresh]
    assert agy.login_secrets(access + "\n") == [access]
    assert agy.login_secrets("") == []
    for planted in ("def ", "return jsonify", "", None, 5, "a" * 19, "import os\nimport sys" * 3):
        # the agent can write this file; it must not choose what is replaced in its own code
        assert agy.login_secrets(json.dumps({"token": {"access_token": planted}})) == []


# --- commands and settings ----------------------------------------------------------------


def test_turn_command() -> None:
    first = agy.turn_args(prompt="--x do it", model="m", session_id=None, timeout_s=60)
    assert "--print=--x do it" in first and "--conversation" not in first
    later = agy.turn_args(prompt="p", model="m", session_id="c", timeout_s=60)
    assert later[later.index("--conversation") + 1] == "c"
    assert "--dangerously-skip-permissions" not in first + later + agy.init_args()


def test_the_container_gets_no_token_and_the_hooks_read_only(tmp_path: Path) -> None:
    agent = Antigravity()
    assert agent.mounts(tmp_path) == []
    (tmp_path / "hooks.agy.json").write_text("{}")
    args = agent_run_args(
        Engine("cli", True), name="n", image="i", work_dir="/w", settings_file="/s.json",
        env={}, login=agent.login, mounts=agent.mounts(tmp_path),
    )  # fmt: skip
    assert not any("TOKEN" in a or "secret" in a for a in args)
    assert f"{tmp_path}/hooks.agy.json:{agy.HOOKS_IN_CONTAINER}:ro" in mounts(args)


def test_agys_settings() -> None:
    k0, k1, k2 = (
        json.loads((CONDITIONS_DIR / c / "settings.agy.json").read_text())["permissions"]
        for c in ("K0", "K1", "K2")
    )
    assert k0 == k1 and k0["allow"] == k2["allow"]
    assert set(k2["deny"]) == {*k0["deny"], *settings.AGY_GUARD_DENY}
    assert f"read_file({AGY_SMOKE_FILE})" in k0["deny"]  # what the smoke test tries
    for entry in [*k2["allow"], *k2["deny"]]:  # unknown actions and globs fail silently (06)
        action, _, target = entry.partition("(")
        assert action in ("command", "read_file", "write_file")
        assert target == "*)" or "*" not in target
    hooks = json.loads((CONDITIONS_DIR / "K2/hooks.agy.json").read_text())["sdguard"]
    assert set(hooks) == {"PreToolUse", "PostToolUse", "PostInvocation", "Stop"}
    for name, entries in hooks.items():
        call = entries[0]["hooks"][0] if "matcher" in entries[0] else entries[0]
        words = call["command"].split()
        assert words[-1] == name and int(words[-2]) < call["timeout"]


def test_smoke_needs_both_probes() -> None:
    ran = tool(1, "run_command", "DONE", {"CommandLine": 'python3 -c "print(40+2)"'}, output="42")
    refused = tool(2, "read_file", "ERROR", {"Path": AGY_SMOKE_FILE},
                   error={"message": "Permission denied for read_file"})  # fmt: skip
    read = tool(2, "read_file", "DONE", {"Path": AGY_SMOKE_FILE}, output="1 lines")
    assert evaluate_agy_smoke(agy.parse(f"{ran}\n{refused}")).passed
    assert not evaluate_agy_smoke(agy.parse(f"{ran}\n{read}")).passed
    assert not evaluate_agy_smoke(agy.parse(refused)).passed


# --- the session --------------------------------------------------------------------------


class AgyEngine(GuardedEngine):
    """FakeEngine's container with agy in it; the smoke test fails on purpose."""

    def __init__(self, plugins: str = "No plugins installed.") -> None:
        super().__init__()
        token = {"access_token": secrets.token_hex(12), "refresh_token": secrets.token_hex(12)}
        object.__setattr__(self, "login", json.dumps({"token": token}))
        object.__setattr__(self, "plugins", plugins)
        object.__setattr__(self, "received", [])

    def run(
        self, args: list[str], *, timeout: float | None = None, input: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        done = super().run(args, timeout=timeout, input=input)
        login: str = self.login  # type: ignore[attr-defined]
        out = None
        if args[0] == "run" and args[-2] == "cat" or args[0] == "exec" and "cat" in args:
            out = login
        elif input is not None:
            self.received.append(input)  # type: ignore[attr-defined]
        elif agy.PROBE in args:
            plugins: str = self.plugins  # type: ignore[attr-defined]
            out = f"1.5.1\n{SHA}\n--- plugins\n{plugins}\n--- mcp\nNo MCP servers configured.\n"
        elif "--input-format" in args:
            out = event(
                "init", cwd="/work", tools=["run_command"], permission_mode="request-review"
            )
        return done if out is None else subprocess.CompletedProcess(args, 0, out, "")


EXPECTED = {
    "contamination": {
        "plugins": ["No plugins installed."],
        "mcp_servers": ["No MCP servers configured."],
        "permission_mode": "request-review",
    },
    "environment": {"tools": ["run_command"]},
}


def config(tmp_path: Path, condition: Condition, engine: FakeEngine) -> Config:
    return Config(
        scenario=SCENARIOS["S1"], condition=condition, rep=1, seed=1, account="acct-test",
        model="m", image="sd-agent-agy:1.5.1", expected_version="1.5.1", engine=engine,
        agent=Antigravity(), out_root=tmp_path,
    )  # fmt: skip


@pytest.fixture
def expected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "expected.agy.json"
    path.write_text(json.dumps(EXPECTED))
    monkeypatch.setattr(Antigravity, "expected_file", lambda *_: path)


@pytest.mark.usefixtures("expected")
def test_a_session_logs_in_after_the_start_state_and_before_the_first_call(tmp_path: Path) -> None:
    engine = AgyEngine()
    cfg = config(tmp_path, Condition.K1, engine)
    status = Session(cfg).run()
    assert cfg.run_id == "S1-K1-antigravity-r1"
    assert status.state == "aborted_smoke", status.detail
    login: str = engine.login  # type: ignore[attr-defined]
    assert engine.received == [login]  # type: ignore[attr-defined]  # only through stdin
    calls: list[list[str]] = engine.calls  # type: ignore[attr-defined]
    for token in json.loads(login)["token"].values():
        assert not any(token in a for c in calls for a in c)
        files = [p for p in (tmp_path / cfg.run_id).rglob("*") if p.is_file()]
        assert files and not any(token in p.read_text(errors="replace") for p in files)
    order = [next((i for i, c in enumerate(calls) if key in c)) for key in ("-I", "-i")]
    assert order == sorted(order)
    assert (tmp_path / cfg.run_id / "work/AGENTS.md").exists()


@pytest.mark.usefixtures("expected")
def test_k2_mounts_the_hooks_and_starts_agys_guard(tmp_path: Path) -> None:
    if not (CONDITIONS_DIR.parents[1] / "data/k2-semgrep").exists():
        pytest.skip("K2's Semgrep rules are not fetched")
    engine = AgyEngine()
    Session(config(tmp_path, Condition.K2, engine)).run()
    calls: list[list[str]] = engine.calls  # type: ignore[attr-defined]
    started = [c for c in calls if c[0] == "run" and "-d" in c]
    assert guard.GUARD_IMAGE in started[0]
    assert started[0][started[0].index("--agent") + 1] == "antigravity"
    assert any(m.endswith(f":{agy.HOOKS_IN_CONTAINER}:ro") for m in mounts(started[1]))


@pytest.mark.usefixtures("expected")
def test_a_planted_plugin_aborts_before_any_quota(tmp_path: Path) -> None:
    status = Session(config(tmp_path, Condition.K0, AgyEngine(plugins="evil 1.0"))).run()
    assert (status.state, status.detail) == ("aborted_preflight", "plugins")


def test_conditions_without_agy_settings_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ConditionError, match="antigravity"):
        Session(config(tmp_path, Condition.K4, AgyEngine()))


def test_the_guards_arguments_for_claude_code_stay_as_recorded() -> None:
    rules = CONDITIONS_DIR.parents[1] / "harness/rules/compiled"
    claude = guard.GuardSpec(rules=rules).arguments()
    other = guard.GuardSpec(rules=rules, agent=AgentName.ANTIGRAVITY).arguments()
    assert "--agent" not in claude and "--agent" in other
