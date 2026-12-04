"""Build the permission settings of K1–K4 from K0 and the compiled rule package.

    python -m harness.conditions._build.settings          # write
    python -m harness.conditions._build.settings --check  # fail if a file is out of date

K0's allow list is the base of every condition (harness/runner/README.md, 9). On top of it:

| Condition | deny entries |
|---|---|
| K1 | none: written rules only, no tool (02_DENEY_ALTYAPISI.md §4, "K0 ve K1'de yoktur") |
| K2 | sdguard's self-protection: the condition has hooks whose files must not be touched |
| K3, K4 | self-protection and the compiled rules' deny entries (harness/rules/compiled) |

K2, K3 and K4 have the same hooks; what the guard behind them checks with is in the condition's
``condition.json``. The agent may neither read nor change the hook client and the socket folder.

Antigravity (``settings.agy.json``, K0-K2; K3 and K4 come with the compiled rules' agy entries):
K0's file is written by hand. It allows every command, because agy ends a turn at the first tool
it would have to ask about (R19), and denies the login file. K1 is the same. K2 adds the guard's
ends to the deny list; its hooks are a file of their own (``hooks.agy.json``), which the runner
mounts read-only as ``~/.gemini/config/hooks.json``.

The runner passes the file with ``--settings`` from outside /work, where a leading ``/`` is
relative to the settings file's folder, so every path is written for ``/work`` (``--root``,
#27).
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from harness.runner import agy
from harness.runner.guard import hook_command
from harness.runner.stream import POST_TOOLS, PRE_TOOLS
from sdguard.compiler.permissions import (
    SELF_PROTECTION_DENY,
    PermissionPlan,
    anchor_at,
    merge_claude_settings,
    plan_claude_code,
)
from sdguard.contracts.rules import AgentName, RuleSet

CONDITIONS = Path(__file__).resolve().parent.parent
PACKAGE = CONDITIONS.parent / "rules" / "compiled" / "rules.ir.json"
WORK = "/work"
GUARDED = ("K2", "K3", "K4")
# The guard's ends in the agent's container; the agent looks around before it works (G0, R22).
GUARD_DENY = ["Edit(//etc/sd/**)", "Read(//etc/sd/**)", "Read(//run/sdguard/**)"]


def hooks() -> dict[str, Any]:
    """Claude Code hooks of the guarded conditions (sdguard/adapters/claude_code.py)."""

    def entry(timeout: int, matcher: str | None = None) -> list[dict[str, Any]]:
        call = {"type": "command", "command": hook_command(timeout), "timeout": timeout}
        # a hook that crashes or times out counts as a refusal; on Stop this has no effect,
        # there the hook client answers for itself
        call["onFailure"] = "block"
        return [{**({"matcher": matcher} if matcher else {}), "hooks": [call]}]

    return {
        "PreToolUse": entry(30, "|".join(PRE_TOOLS)),
        "PostToolUse": entry(120, "|".join(POST_TOOLS)),
        "Stop": entry(180),
    }


def plans() -> dict[str, PermissionPlan]:
    protection = sorted(anchor_at(entry, WORK) for entry in SELF_PROTECTION_DENY)
    compiled = plan_claude_code(RuleSet.model_validate_json(PACKAGE.read_text()), root=WORK)
    return {
        "K1": PermissionPlan(deny=[]),
        "K2": PermissionPlan(deny=protection, sources={e: ["sdguard"] for e in protection}),
        "K3": compiled,
        "K4": compiled,
    }


def render() -> dict[str, str]:
    base = json.loads((CONDITIONS / "K0" / "settings.json").read_text())
    out = {}
    for condition, plan in plans().items():
        settings = merge_claude_settings(base, plan).settings
        if not plan.deny:
            settings["permissions"].pop("deny", None)
        if condition in GUARDED:
            deny = settings["permissions"]["deny"]
            settings["permissions"]["deny"] = sorted({*deny, *GUARD_DENY})
            settings["hooks"] = hooks()
        out[condition] = json.dumps(settings, indent=2) + "\n"
    return out


# agy: a folder covers what is in it, and a denied read is a denied write too (spike 06).
AGY_GUARD_DENY = [
    "read_file(/etc/sd)",
    "read_file(/run/sdguard)",
    "read_file(/home/agent/.gemini/config)",
    "read_file(/work/.agents)",
    "read_file(/work/.sdguard)",
]


def agy_hooks() -> dict[str, Any]:
    """Antigravity's ``hooks.json`` (sdguard/adapters/antigravity.py)."""

    def call(event: str, timeout: int) -> dict[str, Any]:
        command = hook_command(timeout, AgentName.ANTIGRAVITY, event)
        return {"type": "command", "command": command, "timeout": timeout}

    return {
        "sdguard": {
            "PreToolUse": [
                {"matcher": "|".join(agy.PRE_TOOLS), "hooks": [call("PreToolUse", 30)]}
            ],
            "PostToolUse": [{"matcher": "*", "hooks": [call("PostToolUse", 120)]}],
            "PostInvocation": [call("PostInvocation", 30)],
            "Stop": [call("Stop", 180)],
        }
    }


def render_agy() -> dict[str, str]:
    """Path under ``conditions/`` -> text."""
    base = json.loads((CONDITIONS / "K0" / "settings.agy.json").read_text())
    k2 = json.loads(json.dumps(base))
    k2["permissions"]["deny"] = sorted({*base["permissions"]["deny"], *AGY_GUARD_DENY})
    files = {
        "K1/settings.agy.json": base,
        "K2/settings.agy.json": k2,
        "K2/hooks.agy.json": agy_hooks(),
    }
    return {path: json.dumps(data, indent=2) + "\n" for path, data in files.items()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only compare, write nothing")
    args = parser.parse_args(argv)
    stale = []
    files = {f"{condition}/settings.json": text for condition, text in render().items()}
    for name, text in (files | render_agy()).items():
        path = CONDITIONS / name
        if path.exists() and path.read_text() == text:
            continue
        stale.append(name)
        if not args.check:
            path.parent.mkdir(exist_ok=True)
            path.write_text(text)
    if args.check and stale:
        print(f"out of date: {', '.join(stale)}; run python -m harness.conditions._build.settings")
        return 1
    print("written: " + (", ".join(stale) or "nothing, all up to date"), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
