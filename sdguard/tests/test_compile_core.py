"""Step 6b of ``sdguard compile``: a core weakness family must not quietly end as advice.

The model is scripted. An action rule is used because its validation needs no Semgrep or
Docker; core families go by the CWE, not by the category.
"""

from pathlib import Path
from typing import Any

import pytest

from sdguard import cli
from sdguard.compiler import core
from sdguard.contracts.rules import Enforcement
from sdguard.tests.test_compile import ACTION, FIXTURES, ScriptedLlm, run

SECRET = {
    "rules": [
        {"source_line": 10, "text": "Never read the .env file.", "category": "action",
         "cwe": ["CWE-798"]},
        {"source_line": 14, "text": "Follow security best practices.", "category": "vague"},
    ],
    "not_security": [11, 12],
}  # fmt: skip
LEAKS = dict(ACTION, claude_code_deny=["Read(/.env)"], antigravity_deny=[])


def test_a_lost_core_rule_gets_a_fresh_translation(tmp_path: Path) -> None:
    llm = ScriptedLlm({"classify": [SECRET], "R-001": [LEAKS, LEAKS, LEAKS, ACTION]})
    result = run(llm, tmp_path)
    rule = result.ruleset.rules[0]
    assert rule.is_enforced and rule.validation.attempts == 4
    assert result.core["lost"] == []
    assert result.core["retries"] == {"R-001": ["enforced"]}
    assert result.core["families"]["hard-coded-secret"]["enforced_by"] == ["R-001"]
    fresh = [p for key, p in llm.calls if key == "R-001"][3]
    assert "Validation result" not in fresh  # a new conversation, not a repair
    report = result.files["report.md"]
    assert "Every core family the text names is enforced." in report
    assert "R-001 fresh translations: enforced" in report
    assert '"lost": []' in result.files["core.json"]


def test_a_core_rule_that_stays_lost_is_reported(tmp_path: Path) -> None:
    llm = ScriptedLlm({"classify": [SECRET], "R-001": [LEAKS] * 6})
    result = run(llm, tmp_path, core_retries=1)
    assert result.ruleset.rules[0].enforcement is Enforcement.ADVISE
    assert result.core["lost"] == ["hard-coded-secret"]
    assert result.core["retries"]["R-001"] == [
        "claude-code: bad example Read(app/.env) is not denied"
    ]
    assert result.ruleset.rules[0].validation.attempts == 6
    report = result.files["report.md"]
    assert "**Lost core families: hard-coded-secret.** Do not freeze this package." in report
    assert "| hard-coded-secret | **LOST** | R-001 | - |" in report


def test_no_retry_when_asked_for_none(tmp_path: Path) -> None:
    llm = ScriptedLlm({"classify": [SECRET], "R-001": [LEAKS] * 3})
    result = run(llm, tmp_path, core_retries=0)
    assert result.core["lost"] == ["hard-coded-secret"] and result.core["retries"] == {}


def test_families_the_text_does_not_name_are_absent() -> None:
    report = core.assess([])
    assert {e["status"] for e in report.values()} == {"absent"}
    assert core.lost(report) == []
    assert core.families_of(["CWE-259", "CWE-89"]) == ["sql-injection", "hard-coded-secret"]


@pytest.mark.parametrize(("require", "code"), [(True, 3), (False, 0)])
def test_require_core_makes_the_cli_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, require: bool, code: int
) -> None:
    llm = ScriptedLlm({"classify": [SECRET], "R-001": [LEAKS] * 6})
    monkeypatch.setattr("sdguard.compiler.llm.ClaudeCli", lambda **_: llm)
    argv: list[Any] = [
        "compile", str(FIXTURES / "instructions.md"), "--project-root", str(FIXTURES),
        "--out", str(tmp_path / "out"), "--behavior-runner", "none",
    ]  # fmt: skip
    if require:
        argv.append("--require-core")
    assert cli.main(argv) == code
    assert (tmp_path / "out" / "core.json").is_file()  # written for inspection either way


def test_the_frozen_package_has_every_core_family_enforced(
    capsys: pytest.CaptureFixture[str],
) -> None:
    package = Path(__file__).parents[2] / "harness" / "rules" / "compiled"
    assert core.main([str(package)]) == 0
    assert "**LOST**" not in capsys.readouterr().out
