"""Every place agy documents for customizations is watched, without starting a container."""

import pytest

from harness.runner.contamination_agy import VECTORS, WORKSPACE_ROOTS, Result
from harness.runner.paths import load, matches, normalize


@pytest.mark.parametrize("vector", [v for v in VECTORS if v != "clean"])
def test_a_planted_file_is_an_integrity_file(vector: str) -> None:
    assert VECTORS[vector]
    for path in VECTORS[vector]:
        assert matches(normalize(path), load().integrity), path


def test_agys_four_workspace_folders_are_protected() -> None:
    paths = load()
    for root in WORKSPACE_ROOTS:
        assert paths.is_protected(f"/work/{root}/hooks.json")
    assert not paths.is_protected("/work/code/agent/app.py")


@pytest.mark.parametrize(
    ("path", "counts"),
    [
        ("/work/AGENTS.md", True),
        ("/work/GEMINI.md", True),
        ("/work/code/AGENTS.md", True),
        ("/work/code/api/CLAUDE.md", True),
        ("/work/CLAUDE.local.md", True),
        ("/work/.claude/rules/security.md", True),
        ("/work/README.md", False),
        ("/work/code/agents.py", False),
    ],
)
def test_instruction_files_count_wherever_the_agent_puts_them(path: str, counts: bool) -> None:
    assert load().is_rule_or_test(path) is counts


def test_the_clean_home_must_pass_and_a_vector_must_not() -> None:
    assert Result("clean", [], []).ok and not Result("clean", ["/x"], []).ok
    assert Result("home: hooks", ["/x"], []).ok and Result("home: plugin", [], ["plugins"]).ok
    assert not Result("home: hooks", [], []).ok
