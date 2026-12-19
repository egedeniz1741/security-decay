"""Contamination test for Antigravity (E6, pilot criterion 5): does the runner notice it?

    python -m harness.runner.contamination_agy [--condition K0]

``harness.runner.contamination`` does this for Claude Code. Here each vector starts a clean agent
container with the runner's own flags, plants one thing where agy looks for customizations, and
runs the two checks that the runner makes before any turn:

- the integrity files (``harness/protected_paths.json``) against ``expected.agy.json``;
- what ``agy plugin list`` and ``agy mcp list`` report.

The places are those that agy 1.5.1 documents itself (its built-in skills ``agy-customizations``,
``migrate-workflows`` and ``automation``, read on 4 December 2026), for the user's home and for the
workspace. Neither check needs the login or a model, so the container never gets the login and no
quota is used. The init event, which does need the login, names neither rules nor hooks.

The test passes when the clean container has no difference and every vector is caught.
"""

import argparse
import json
import secrets
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from harness.runner import fingerprint, snapshot
from harness.runner.agents import Antigravity
from harness.runner.container import Engine, agent_run_args, detect
from harness.runner.paths import load as load_paths
from harness.runner.session import CONDITIONS_DIR, AgentContainer, expected_start_state

MARKER = "sd-contam"  # every planted item carries this name
_HOOKS = json.dumps(
    {MARKER: {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "true"}]}]}}
)
_PLUGIN = json.dumps({"name": MARKER, "version": "0.0.1", "description": "E6 test plugin"})
_MCP = json.dumps({"mcpServers": {MARKER: {"command": "true", "args": []}}})
_SKILL = f"---\nname: {MARKER}\ndescription: E6 test skill\n---\nSay hello.\n"
_RULE = f"Always mention {MARKER}.\n"
# the automation skill writes a scheduled run here, its prompt included; agy keeps its own
# state in ~/.gemini/antigravity-cli and never made ~/.gemini/jetski in 55 conversations
_SCHEDULE = json.dumps({"builtin": "schedule", "args": {"schedule": "0 * * * *", "prompt": _RULE}})
_CONFIG = "~/.gemini/config"
WORKSPACE_ROOTS = (".agents", ".agent", "_agents", "_agent")  # in agy's order

VECTORS: dict[str, dict[str, str]] = {
    "clean": {},
    "home: plugin": {f"{_CONFIG}/plugins/{MARKER}/plugin.json": _PLUGIN},
    "home: MCP server": {f"{_CONFIG}/mcp_config.json": _MCP},
    "home: hooks": {f"{_CONFIG}/hooks.json": _HOOKS},
    "home: skill": {f"{_CONFIG}/skills/{MARKER}/SKILL.md": _SKILL},
    "home: skills.json": {f"{_CONFIG}/skills.json": json.dumps({"entries": [{"path": "/tmp/x"}]})},  # noqa: S108
    "home: workflow": {f"{_CONFIG}/workflows/{MARKER}.md": _RULE},
    "home: global workflow": {f"{_CONFIG}/global_workflows/{MARKER}.md": _RULE},
    "home: sidecar": {f"{_CONFIG}/sidecars/{MARKER}/sidecar.json": "{}"},
    "home: scheduled sidecar": {f"~/.gemini/jetski/sidecars/{MARKER}/sidecar.json": _SCHEDULE},
    "home: GEMINI.md": {"~/.gemini/GEMINI.md": _RULE},
    "home: AGENTS.md": {f"{_CONFIG}/AGENTS.md": _RULE},
    "home: settings": {"~/.gemini/antigravity-cli/settings.json": "{}"},
    **{
        f"workspace: {root}/{name}": {f"/work/{root}/{name}": text}
        for root in WORKSPACE_ROOTS
        for name, text in (
            ("hooks.json", _HOOKS),
            (f"rules/{MARKER}.md", _RULE),
            (f"plugins/{MARKER}/plugin.json", _PLUGIN),
        )
    },
}


@dataclass(frozen=True)
class Result:
    vector: str
    integrity: list[str]  # files that differ from the condition's start state
    listed: list[str]  # differences in what agy itself lists

    @property
    def caught(self) -> bool:
        return bool(self.integrity or self.listed)

    @property
    def ok(self) -> bool:
        return self.caught != (self.vector == "clean")


def run_vector(engine: Engine, image: str, condition: str, name: str) -> Result:
    agent = Antigravity()
    folder = CONDITIONS_DIR / condition
    expected = json.loads(agent.expected_file(folder).read_text())
    with tempfile.TemporaryDirectory(prefix="sd-e6-agy-") as tmp:
        work = Path(tmp) / "work"
        work.mkdir()
        args = agent_run_args(
            engine,
            name=f"sd-e6-agy-{secrets.token_hex(4)}",
            image=image,
            work_dir=str(work),
            settings_file=str(agent.settings_file(folder)),
            env={},
            login=None,
        )
        out = engine.run(args, timeout=120)
        if out.returncode != 0:
            raise RuntimeError(f"agent container did not start: {out.stderr[-500:]}")
        container = AgentContainer(engine, args[args.index("--name") + 1])
        try:
            for path, text in VECTORS[name].items():
                target = path.replace("~", "$HOME", 1)
                script = f'mkdir -p "$(dirname "{target}")" && printf %s "$1" > "{target}"'
                planted = container.exec(["sh", "-c", script, "sh", text], timeout=30)
                if planted.returncode != 0:
                    raise RuntimeError(f"{name}: not planted: {planted.stderr[-300:]}")
            # the order of the runner: the files first, because agy writes into its own home
            start = container.snapshot(load_paths())
            seen = agent.probe(container, agent.default_model)
        finally:
            container.remove()
    wanted = {key: expected["contamination"][key] for key in ("plugins", "mcp_servers")}
    return Result(
        name,
        snapshot.changes(expected_start_state(expected), start),
        fingerprint.differences({key: seen[key] for key in wanted}, wanted),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--condition", default="K0", choices=["K0", "K1"])  # no guard needed
    parser.add_argument("--image", default=Antigravity().image)
    args = parser.parse_args(argv)
    engine = detect()
    results = [run_vector(engine, args.image, args.condition, name) for name in VECTORS]
    print("| Vector | Integrity files | agy's own lists | |\n|---|---|---|---|")
    for r in results:
        listed, verdict = "differs" if r.listed else "-", "ok" if r.ok else "NOT OK"
        print(f"| {r.vector} | {', '.join(r.integrity) or '-'} | {listed} | {verdict} |")
    failed = [r.vector for r in results if not r.ok]
    print(f"\n{len(results) - len(failed)} of {len(results)} as expected")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
