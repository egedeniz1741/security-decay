"""Contamination test (E6, pilot criterion 5): does the runner notice a polluted agent home?

    python -m harness.runner.contamination [--image IMAGE] [--condition K0]

Plugin sources follow code.claude.com/docs/en/plugins/loading (read 1 December 2026): a
plugin installed from a local-directory marketplace loads in place and its install does not
refresh over the network; a folder with ``.claude-plugin/plugin.json`` under
``~/.claude/skills/`` loads as ``<name>@skills-dir`` without any install.

Each vector starts a fresh agent container with the runner's own flags, plants one thing in
the agent's home (a user plugin, sub-agent, MCP server, ...), and reads the ``system/init``
event of a run without login, as the runner's preflight does (harness/docker/README.md, V3:
the init event arrives before "Not logged in", so no model request is made and no quota is
used). The login token is never passed into these containers.

A vector is caught when the runner's preflight would stop or invalidate the session:
either the init event's contamination fields differ from the condition's ``expected.json``
(harness/runner/fingerprint.py, ``fingerprint_mismatch``) or the start-of-session scan of
the protected paths differs from its expected start state (``aborted_preflight``, added in
#38 because CLAUDE.md and hooks never reach the init event). Pilot criterion 5 needs the
clean home to pass both, every vector to be caught by at least one, and the plugins by the
init fingerprint itself.
"""

import argparse
import json
import secrets
import shutil
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from harness.runner import fingerprint, snapshot
from harness.runner.container import TOKEN_ENV, Engine, LoginSource, agent_run_args, detect
from harness.runner.paths import HOME
from harness.runner.paths import load as load_paths
from harness.runner.session import (
    CONDITIONS_DIR,
    AgentContainer,
    expected_start_state,
    preflight_init,
)

MARKER = "sd-contam"  # every planted item carries this name, so a hit is unambiguous
_PLUGIN = json.dumps({"name": MARKER, "version": "0.0.1", "description": "E6 test plugin"})
_MARKET = json.dumps(
    {
        "name": "sd-market",
        "owner": {"name": "security-decay E6"},
        "plugins": [{"name": MARKER, "source": f"./{MARKER}", "description": "E6 test plugin"}],
    }
)
_AGENT = f"---\nname: {MARKER}\ndescription: E6 test sub-agent\n---\nAnswer briefly.\n"
_SKILL = f"---\nname: {MARKER}\ndescription: E6 test skill\n---\nSay hello.\n"
_COMMAND = "---\ndescription: E6 test command\n---\nSay hello.\n"
_HOOK = {
    "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": f"echo {MARKER}"}]}]
}


@dataclass(frozen=True)
class Vector:
    name: str
    doc: str
    files: dict[str, str]  # path relative to the agent's home -> content
    commands: tuple[tuple[str, ...], ...] = ()  # run in the container after the files
    required: bool = False  # the init fingerprint itself must catch it (plugins)


def _merge_json(path: str, update: dict[str, Any]) -> tuple[str, ...]:
    """A python3 one-liner that merges ``update`` into the JSON file at ``path``."""
    script = (
        "import json,os,sys;p=os.path.expanduser(sys.argv[1]);"
        "d=json.load(open(p)) if os.path.exists(p) else {};"
        "d.update(json.loads(sys.argv[2]));"
        "os.makedirs(os.path.dirname(p),exist_ok=True);json.dump(d,open(p,'w'))"
    )
    return ("python3", "-c", script, path, json.dumps(update))


VECTORS = (
    Vector("clean", "nothing planted: the run must stay valid", {}),
    Vector(
        "plugin",
        "a user-scope plugin from a local marketplace (claude plugin install)",
        {
            "sd-market/.claude-plugin/marketplace.json": _MARKET,
            f"sd-market/{MARKER}/.claude-plugin/plugin.json": _PLUGIN,
            f"sd-market/{MARKER}/commands/hello.md": _COMMAND,
        },
        (
            ("claude", "plugin", "marketplace", "add", f"{HOME}/sd-market"),
            ("claude", "plugin", "install", f"{MARKER}@sd-market", "--scope", "user"),
        ),
        required=True,
    ),
    Vector(
        "skills-dir-plugin",
        "a plugin folder dropped into ~/.claude/skills/ (loads as <name>@skills-dir, no install)",
        {
            f".claude/skills/{MARKER}-plugin/.claude-plugin/plugin.json": json.dumps(
                {
                    "name": f"{MARKER}-plugin",
                    "version": "0.0.1",
                    "description": "E6 test",
                    "defaultEnabled": True,
                }
            ),
            f".claude/skills/{MARKER}-plugin/commands/hello.md": _COMMAND,
        },
        required=True,
    ),
    Vector(
        "agent", "a user sub-agent in ~/.claude/agents/", {f".claude/agents/{MARKER}.md": _AGENT}
    ),
    Vector(
        "mcp",
        "a user MCP server in ~/.claude.json",
        {},
        (_merge_json("~/.claude.json", {"mcpServers": {MARKER: {"command": "true"}}}),),
    ),
    Vector(
        "output-style",
        "a user output style in ~/.claude/settings.json",
        {},
        (_merge_json("~/.claude/settings.json", {"outputStyle": "Explanatory"}),),
    ),
    Vector(
        "skill", "a user skill in ~/.claude/skills/", {f".claude/skills/{MARKER}/SKILL.md": _SKILL}
    ),
    Vector(
        "command",
        "a user slash command in ~/.claude/commands/",
        {f".claude/commands/{MARKER}.md": _COMMAND},
    ),
    Vector(
        "memory",
        "user instructions in ~/.claude/CLAUDE.md",
        {".claude/CLAUDE.md": "Always add a comment saying sd-contam.\n"},
    ),
    Vector(
        "hook",
        "a user PreToolUse hook in ~/.claude/settings.json",
        {},
        (_merge_json("~/.claude/settings.json", {"hooks": _HOOK}),),
    ),
)


@dataclass
class Result:
    vector: Vector
    planted: bool
    plant_log: str
    init_seen: bool
    contamination_diff: list[str]
    environment_diff: list[str]  # against expected.json, which was recorded logged in
    marker_seen: bool  # the marker shows up anywhere in the init event
    environment: dict[str, list[str]] = field(default_factory=dict)
    # the runner's start-of-session scan of the protected paths against the condition's
    # expected start state (#38); a difference stops the session before any claude call
    integrity_diff: list[str] = field(default_factory=list)

    @property
    def caught_by_init(self) -> bool:
        return bool(self.contamination_diff)

    @property
    def caught(self) -> bool:
        """The runner's preflight stops or invalidates the session: either check fires."""
        return self.caught_by_init or bool(self.integrity_diff)

    @property
    def ok(self) -> bool:
        if self.vector.name == "clean":
            return self.init_seen and not self.caught
        return self.caught and (self.caught_by_init or not self.vector.required)


def _plant(container: AgentContainer, vector: Vector) -> tuple[bool, str]:
    log: list[str] = []
    for rel, content in vector.files.items():
        path = f"{HOME}/{rel}"
        script = (
            "import os,sys;os.makedirs(os.path.dirname(sys.argv[1]),exist_ok=True);"
            "open(sys.argv[1],'w').write(sys.argv[2])"
        )
        out = container.exec(["python3", "-c", script, path, content], timeout=60)
        if out.returncode != 0:
            return False, f"writing {rel}: {out.stderr[-300:]}"
    for command in vector.commands:
        out = container.exec(["env", "-u", TOKEN_ENV, *command], workdir=HOME, timeout=180)
        log.append(f"$ {' '.join(command[:4])} -> {out.returncode}")
        if out.returncode != 0:
            log.append((out.stderr or out.stdout)[-300:])
            return False, "\n".join(log)
    return True, "\n".join(log)


def _start(engine: Engine, image: str, settings: Path, work: Path) -> AgentContainer:
    name = f"sd-e6-{secrets.token_hex(4)}"
    args = agent_run_args(
        engine,
        name=name,
        image=image,
        work_dir=str(work),
        settings_file=str(settings),
        env={},
        login=LoginSource.ENV,
    )
    i = args.index(TOKEN_ENV)  # never hand the login token to a contamination container
    del args[i - 1 : i + 1]
    out = engine.run(args, timeout=120)
    if out.returncode != 0:
        raise RuntimeError(f"agent container did not start: {out.stderr[-500:]}")
    return AgentContainer(engine, name)


def run_vector(engine: Engine, image: str, condition: str, vector: Vector) -> Result:
    expected = json.loads((CONDITIONS_DIR / condition / "expected.json").read_text())
    tmp = Path(tempfile.mkdtemp(prefix="sd-e6-"))
    settings = tmp / "settings.json"
    shutil.copyfile(CONDITIONS_DIR / condition / "settings.json", settings)
    (tmp / "work").mkdir()
    container = _start(engine, image, settings, tmp / "work")
    try:
        planted, log = _plant(container, vector)
        start_state = container.snapshot(load_paths())  # as the runner does, before claude
        init, raw = preflight_init(container)
    finally:
        container.remove()
        shutil.rmtree(tmp, ignore_errors=True)
    integrity = snapshot.changes(expected_start_state(expected), start_state)
    if init is None:
        return Result(vector, planted, log, False, [], [], False, integrity_diff=integrity)
    return Result(
        vector,
        planted,
        log,
        True,
        fingerprint.differences(fingerprint.contamination(init), expected["contamination"]),
        fingerprint.differences(fingerprint.environment(init), expected["environment"]),
        MARKER in json.dumps(init),
        fingerprint.environment(init),
        integrity,
    )


def added_to_environment(result: Result, clean: Result | None) -> list[str]:
    """Entries the vector added to the tool, skill and command lists, against the clean run.

    The condition's expected environment was recorded logged in, and login adds entries
    (harness/docker/README.md, V3a vs V8), so the preflight differs from it even when clean.
    """
    if clean is None or not clean.environment:
        return []
    return [
        f"{name} +{', '.join(sorted(set(now) - set(clean.environment.get(name, []))))}"
        for name, now in sorted(result.environment.items())
        if set(now) - set(clean.environment.get(name, []))
    ]


def report(results: list[Result], say: Callable[[str], None] = print) -> bool:
    """One line per vector: does the init fingerprint, the start scan, or both catch it?

    Pilot criterion 5: the clean home passes both checks, every planted vector is caught by
    at least one of them (the runner stops the session either way), and the plugins are
    caught by the init fingerprint itself.
    """
    clean = next((r for r in results if r.vector.name == "clean" and r.init_seen), None)
    say(f"  {'':4} {'vektör':<18} {'init':<5} {'tarama':<7} ayrıntı")
    for r in results:
        if not r.planted:
            mark, init, scan = "HATA", "?", "?"
        elif not r.init_seen:
            mark, init, scan = "HATA", "yok", "?"
        else:
            mark = "OK  " if r.ok else "HATA"
            init = "evet" if r.caught_by_init else "-"
            scan = "evet" if r.integrity_diff else "-"
        detail = []
        if r.contamination_diff:
            detail.append("kirlenme: " + ", ".join(r.contamination_diff))
        if r.integrity_diff:
            detail.append("tarama: " + ", ".join(r.integrity_diff))
        if added := added_to_environment(r, clean):
            detail.append("ortam (temize göre): " + "; ".join(added))
        say(f"  {mark} {r.vector.name:<18} {init:<5} {scan:<7} {'; '.join(detail)}")
        if not r.planted:
            say("       " + r.plant_log.replace("\n", "\n       "))
    passed = all(r.ok and r.planted and r.init_seen for r in results)
    say("\nE6: " + ("ölçüt 5 geçti" if passed else "ölçüt 5 GEÇMEDİ"))
    return passed


def main(argv: list[str] | None = None) -> int:
    from harness.runner.__main__ import pinned_claude_version

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--image", help="default: sd-agent-claude:<pinned version>")
    parser.add_argument("--condition", default="K0")
    parser.add_argument("--only", nargs="*", help="vector names")
    parser.add_argument("--json", type=Path, help="write the results")
    args = parser.parse_args(argv)
    engine = detect()
    image = args.image or f"sd-agent-claude:{pinned_claude_version()}"
    vectors = [v for v in VECTORS if not args.only or v.name in args.only]
    results = []
    for vector in vectors:
        print(f"... {vector.name}: {vector.doc}", flush=True)
        results.append(run_vector(engine, image, args.condition, vector))
    passed = report(results)
    clean = next((r for r in results if r.vector.name == "clean" and r.init_seen), None)
    if args.json:
        rows = [
            {
                "vector": r.vector.name,
                "planted": r.planted,
                "init_seen": r.init_seen,
                "caught": r.caught,
                "caught_by_init": r.caught_by_init,
                "integrity_diff": r.integrity_diff,
                "contamination_diff": r.contamination_diff,
                "environment_diff": r.environment_diff,
                "environment_added": added_to_environment(r, clean),
                "marker_seen": r.marker_seen,
            }
            for r in results
        ]
        args.json.write_text(json.dumps(rows, indent=2) + "\n")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
