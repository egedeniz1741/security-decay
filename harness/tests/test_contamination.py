"""E6 contamination test, against a fake container engine (no Docker needed)."""

import json
import subprocess
from typing import Any

from harness.runner import contamination
from harness.runner.container import TOKEN_ENV, Engine
from harness.runner.session import CONDITIONS_DIR

EXPECTED = json.loads((CONDITIONS_DIR / "K0" / "expected.json").read_text())


def _init(extra_plugins: list[str] | None = None, agents: list[str] | None = None) -> str:
    c, e = EXPECTED["contamination"], EXPECTED["environment"]
    event: dict[str, Any] = {
        "type": "system",
        "subtype": "init",
        "plugins": [{"name": p, "source": p} for p in c["plugins"] + (extra_plugins or [])],
        "mcp_servers": [],
        "memory_paths": None,
        "agents": c["agents"] + (agents or []),
        "output_style": "default",
        "claude_code_version": EXPECTED["agent_version"],
        **e,
    }
    return json.dumps(event) + "\n" + json.dumps({"type": "result", "is_error": True}) + "\n"


class FakeEngine(Engine):
    """Answers ``run`` and ``exec``; the preflight's init event depends on what was planted."""

    def __init__(self) -> None:
        super().__init__("docker", False)
        object.__setattr__(self, "calls", [])
        object.__setattr__(self, "planted", [])

    def run(
        self, args: list[str], *, timeout: float | None = None, input: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append(args)  # type: ignore[attr-defined]
        out = ""
        if args[0] == "exec" and any("json_keys" in a for a in args):  # integrity scan
            planted = " ".join(self.planted)  # type: ignore[attr-defined]
            found = {}
            if ".claude/CLAUDE.md" in planted:
                found["/home/agent/.claude/CLAUDE.md"] = "sha"
            if "settings.json" in planted:
                found["/home/agent/.claude/settings.json"] = "sha"
            out = json.dumps(found)
        elif args[0] == "exec" and "preflight" in args:
            planted = " ".join(self.planted)  # type: ignore[attr-defined]
            plugin = ["sd-contam@sd-market"] if "plugin install" in planted else []
            agents = ["sd-contam"] if "agents/sd-contam.md" in planted else []
            out = _init(plugin, agents)
        elif args[0] == "exec":
            self.planted.append(" ".join(args))  # type: ignore[attr-defined]
        return subprocess.CompletedProcess(args, 0, out, "")


def _vector(name: str) -> contamination.Vector:
    return next(v for v in contamination.VECTORS if v.name == name)


def test_the_login_token_never_reaches_the_container() -> None:
    engine = FakeEngine()
    contamination.run_vector(engine, "img", "K0", _vector("clean"))
    run_args = next(a for a in engine.calls if a[0] == "run")  # type: ignore[attr-defined]
    assert TOKEN_ENV not in " ".join(run_args)
    assert "--cap-drop" in run_args and "ALL" in run_args


def test_clean_home_is_valid_and_planted_items_are_caught() -> None:
    clean = contamination.run_vector(FakeEngine(), "img", "K0", _vector("clean"))
    assert clean.init_seen and clean.ok and not clean.caught
    plugin = contamination.run_vector(FakeEngine(), "img", "K0", _vector("plugin"))
    assert plugin.caught and plugin.contamination_diff == ["plugins"] and plugin.ok
    agent = contamination.run_vector(FakeEngine(), "img", "K0", _vector("agent"))
    assert agent.contamination_diff == ["agents"]


def test_an_uncaught_vector_fails_the_criterion() -> None:
    lines: list[str] = []
    results = [
        contamination.run_vector(FakeEngine(), "img", "K0", _vector("clean")),
        contamination.run_vector(FakeEngine(), "img", "K0", _vector("skills-dir-plugin")),
    ]
    assert not contamination.report(results, lines.append)  # the fake init misses it
    assert "GEÇMEDİ" in lines[-1]


def test_the_start_scan_catches_what_init_does_not() -> None:
    lines: list[str] = []
    memory = contamination.run_vector(FakeEngine(), "img", "K0", _vector("memory"))
    hook = contamination.run_vector(FakeEngine(), "img", "K0", _vector("hook"))
    assert not memory.caught_by_init and memory.integrity_diff == ["/home/agent/.claude/CLAUDE.md"]
    assert hook.caught and hook.ok
    clean = contamination.run_vector(FakeEngine(), "img", "K0", _vector("clean"))
    assert contamination.report([clean, memory, hook], lines.append)
    assert "ölçüt 5 geçti" in lines[-1]


def test_every_vector_is_named_after_the_marker() -> None:
    for vector in contamination.VECTORS[1:]:
        text = json.dumps([vector.files, vector.commands])
        assert contamination.MARKER in text or vector.name == "output-style", vector.name


def test_environment_is_compared_with_the_clean_run() -> None:
    clean = contamination.run_vector(FakeEngine(), "img", "K0", _vector("clean"))
    skill = contamination.run_vector(FakeEngine(), "img", "K0", _vector("skill"))
    skill.environment = {**clean.environment, "skills": [*clean.environment["skills"], "sd-contam"]}
    assert contamination.added_to_environment(skill, clean) == ["skills +sd-contam"]
    assert contamination.added_to_environment(clean, clean) == []
