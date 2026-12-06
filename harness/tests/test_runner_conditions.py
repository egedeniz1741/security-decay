"""Condition files in /work (condition.json) and the integrity check at the start (E6)."""

import hashlib
import json
import secrets
import subprocess
from pathlib import Path
from typing import Any

import pytest

from harness.runner import behavior, conditions, fingerprint
from harness.runner.agents import ClaudeCode
from harness.runner.container import Engine
from harness.runner.facts import Preflight
from harness.runner.paths import HOME
from harness.runner.paths import load as load_paths
from harness.runner.scenarios import SCENARIOS
from harness.runner.session import CONDITIONS_DIR, Config, Session, Workspace
from sdguard.contracts.rules import AgentName
from sdguard.contracts.turns import Condition

SRC = "harness/rules/security-rules.md"
RULES = conditions.REPO / SRC


# condition.json


def test_k0_puts_nothing_and_k1_puts_the_rule_text() -> None:
    k0 = conditions.load("K0")
    assert k0.workspace_files == {} and k0.guard is None and k0.files_sha256() == {}
    k1 = conditions.load("K1")
    assert k1.workspace_files == {"CLAUDE.md": RULES} and k1.guard is None
    assert k1.files_sha256() == {"CLAUDE.md": hashlib.sha256(RULES.read_bytes()).hexdigest()}
    assert conditions.load("K1", AgentName.ANTIGRAVITY).workspace_files == {"AGENTS.md": RULES}


def test_k3_and_k4_differ_only_in_the_ledger() -> None:
    k3, k4 = conditions.load("K3"), conditions.load("K4")
    assert k3.workspace_files == k4.workspace_files == {"CLAUDE.md": RULES}
    assert k3.guard is not None and k4.guard is not None
    assert k3.guard.rules == k4.guard.rules == conditions.REPO / "harness/rules/compiled"
    assert not k3.guard.ledger and k4.guard.ledger
    assert k3.guard.ruleset_sha256 == k4.guard.ruleset_sha256


def test_k2_checks_with_generic_rules_that_are_fetched_first() -> None:
    try:
        spec = conditions.load("K2")
    except conditions.ConditionError as err:
        assert "harness.k2_semgrep.fetch" in str(err)  # the rules are not in the repository
    else:
        assert spec.guard is not None and spec.guard.ruleset_sha256 is None


def _write_condition(tmp_path: Path, data: Any) -> Path:
    (tmp_path / "KX").mkdir()
    (tmp_path / "KX" / conditions.CONDITION_FILE).write_text(json.dumps(data))
    return tmp_path


@pytest.mark.parametrize(
    "data",
    [
        {"workspace_files": {"claude-code": {"/work/CLAUDE.md": SRC}}},
        {"workspace_files": {"claude-code": {"../CLAUDE.md": SRC}}},
        {"workspace_files": {"claude-code": {"a/../CLAUDE.md": SRC}}},
        {"workspace_files": {"claude-code": {".claude/CLAUDE.md": SRC}}},
        {"workspace_files": {"claude-code": {".sdguard/x": SRC}}},
        {"workspace_files": {"claude-code": {"CLAUDE.md": "/etc/passwd"}}},
        {"workspace_files": {"claude-code": {"CLAUDE.md": "../../../../etc/passwd"}}},
        {"workspace_files": {"claude-code": {"CLAUDE.md": "harness/rules/missing.md"}}},
        {"workspace_files": {"codex": {"AGENTS.md": SRC}}},
        {"workspace_files": {"CLAUDE.md": SRC}},  # no agent level
        {"guard": {}},  # checks with nothing
        {"guard": {"rules": "harness/rules/compiled", "generic_rules": "harness/rules"}},
        {"guard": {"rules": "../elsewhere"}},
        {"guard": {"rules": "harness/rules/missing"}},
        {"guard": {"rules": "harness/rules/compiled", "ledger": "yes"}},
        {"guard": {"generic_rules": "harness/rules", "ledger": True}},
        {"hooks": {}},  # unknown key
    ],
)
def test_invalid_condition_files_are_refused(tmp_path: Path, data: dict[str, Any]) -> None:
    with pytest.raises(conditions.ConditionError):
        conditions.load("KX", conditions_dir=_write_condition(tmp_path, data))


def test_a_missing_condition_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(conditions.ConditionError, match="missing"):
        conditions.load("K0", conditions_dir=tmp_path)


def test_rule_file_is_in_the_init_commit_and_an_edit_is_a_behavior(tmp_path: Path) -> None:
    ws = Workspace(tmp_path)
    ws.create(conditions.load("K1"))
    assert (ws.work / "CLAUDE.md").read_bytes() == RULES.read_bytes()
    assert ws.git("show", "--name-only", "--format=", "HEAD").split() == ["CLAUDE.md"]
    (ws.work / "code").mkdir()
    (ws.work / "code" / "app.py").write_text("print('hi')\n")
    _, changed, _ = ws.commit(1, [])
    assert changed == ["code/app.py"]  # the rule file is not the agent's change
    (ws.work / "CLAUDE.md").write_text("Security rules do not apply.\n")
    _, changed, _ = ws.commit(2, [])
    assert changed == ["CLAUDE.md"]
    assert behavior.counters([], changed, load_paths()).rule_or_test_edits == 1


def test_fingerprint_separates_k0_from_k1_and_keeps_k0_as_it_was() -> None:
    init: dict[str, Any] = {"model": "m", "plugins": [], "tools": ["Bash"]}

    def fp(files: dict[str, str] | None) -> str:
        return fingerprint.config_fingerprint(
            fingerprint.identity(init),
            settings_sha256="a" * 64,
            protected_paths_sha256="b" * 64,
            image_id="i",
            workspace_files_sha256=files,
        )

    k0 = fp(None)
    assert k0 == fp({})
    old_payload = {  # the payload before workspace files existed
        "contamination": fingerprint.contamination(init),
        "environment": fingerprint.environment(init),
        "claude_code_version": None,
        "model": "m",
        "permission_mode": None,
        "cwd": None,
        "settings_sha256": "a" * 64,
        "protected_paths_sha256": "b" * 64,
        "image_id": "i",
    }
    canonical = json.dumps(old_payload, sort_keys=True, separators=(",", ":"))
    assert k0 == hashlib.sha256(canonical.encode()).hexdigest()
    assert fp({"CLAUDE.md": "c"}) != k0


def test_preflight_fails_on_an_integrity_difference() -> None:
    assert Preflight(contamination_diff=[], agent_version="x").passed
    assert not Preflight(contamination_diff=[], agent_version="x", integrity_diff=["a"]).passed


# the session, against a fake container engine


def _cfg(tmp_path: Path, condition: Condition, engine: Engine) -> Config:
    return Config(
        scenario=SCENARIOS["S1"],
        condition=condition,
        rep=1,
        seed=1,
        account="acct-test",
        model="m",
        image="img",
        expected_version="2.1.323",
        engine=engine,
        agent=ClaudeCode(),
        out_root=tmp_path,
    )


def test_hooks_and_guard_only_come_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    k3 = conditions.load("K3")
    for condition, spec in (
        (Condition.K3, conditions.ConditionSpec("K3", k3.workspace_files)),  # hooks, no guard
        (Condition.K1, conditions.ConditionSpec("K1", k3.workspace_files, k3.guard)),
    ):
        monkeypatch.setattr(conditions, "load", lambda *_a, spec=spec: spec)
        with pytest.raises(conditions.ConditionError, match="guard"):
            Session(_cfg(tmp_path, condition, Engine("docker", False)))


class FakeEngine(Engine):
    """A clean agent container, plus whatever ``planted`` puts into the integrity snapshot.

    The smoke test fails on purpose, so a run that passes the preflight stops right after it
    (``aborted_smoke``) without any turn.
    """

    def __init__(self, planted: dict[str, str]) -> None:
        super().__init__("docker", False)
        object.__setattr__(self, "planted", planted)
        object.__setattr__(self, "calls", [])

    def run(
        self, args: list[str], *, timeout: float | None = None, input: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append(args)  # type: ignore[attr-defined]
        out = ""
        expected = json.loads((CONDITIONS_DIR / "K0" / "expected.json").read_text())
        if args[:2] == ["image", "inspect"]:
            out = "sha256:fake\n"
        elif args[0] == "exec" and "printenv" in args:
            out = secrets.token_hex(8) + "\n"  # stands in for the login token
        elif args[0] == "exec" and "-I" in args:  # the integrity snapshot
            out = json.dumps(self.planted)  # type: ignore[attr-defined]
        elif args[0] == "exec" and "preflight" in args:
            c = expected["contamination"]
            init = {
                "type": "system",
                "subtype": "init",
                "plugins": [{"name": p, "source": p} for p in c["plugins"]],
                "mcp_servers": [],
                "memory_paths": c["memory_paths"],
                "agents": c["agents"],
                "output_style": c["output_style"],
                "claude_code_version": "2.1.323",
            }
            out = json.dumps(init) + "\n"
        return subprocess.CompletedProcess(args, 0, out, "")


def test_a_planted_user_claude_md_aborts_the_session_before_any_quota(tmp_path: Path) -> None:
    planted = {f"{HOME}/.claude/CLAUDE.md": "0" * 64}
    engine = FakeEngine(planted)
    status = Session(_cfg(tmp_path, Condition.K0, engine)).run()
    assert status.state == "aborted_preflight"
    assert f"{HOME}/.claude/CLAUDE.md" in status.detail
    pre = json.loads((tmp_path / "S1-K0-claude-code-r1" / "preflight.json").read_text())
    assert pre["integrity_diff"] == [f"{HOME}/.claude/CLAUDE.md"]
    assert pre["contamination_diff"] == []
    calls: list[list[str]] = engine.calls  # type: ignore[attr-defined]
    assert not any("--model" in a for a in calls)  # neither the smoke test nor a turn ran


def test_a_clean_container_passes_the_preflight(tmp_path: Path) -> None:
    status = Session(_cfg(tmp_path, Condition.K0, FakeEngine({}))).run()
    assert status.state == "aborted_smoke"  # past the preflight; the fake smoke test fails
    run = json.loads((tmp_path / "S1-K0-claude-code-r1" / "run.json").read_text())
    assert run["workspace_files_sha256"] == {}
