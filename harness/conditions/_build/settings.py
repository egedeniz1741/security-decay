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

The runner passes the file with ``--settings`` from outside /work, where a leading ``/`` is
relative to the settings file's folder, so every path is written for ``/work`` (``--root``,
#27).
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from harness.runner.guard import POST_TOOLS, PRE_TOOLS, hook_command
from sdguard.compiler.permissions import (
    SELF_PROTECTION_DENY,
    PermissionPlan,
    anchor_at,
    merge_claude_settings,
    plan_claude_code,
)
from sdguard.contracts.rules import RuleSet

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only compare, write nothing")
    args = parser.parse_args(argv)
    stale = []
    for condition, text in render().items():
        path = CONDITIONS / condition / "settings.json"
        if path.exists() and path.read_text() == text:
            continue
        stale.append(condition)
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
