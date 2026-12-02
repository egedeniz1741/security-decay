"""Build the permission settings of K1–K4 from K0 and the compiled rule package.

    python -m harness.conditions._build.settings          # write
    python -m harness.conditions._build.settings --check  # fail if a file is out of date

K0's allow list is the base of every condition (harness/runner/README.md, 9). On top of it:

| Condition | deny entries |
|---|---|
| K1 | none: written rules only, no tool (02_DENEY_ALTYAPISI.md §4, "K0 ve K1'de yoktur") |
| K2 | sdguard's self-protection: the condition has hooks whose files must not be touched |
| K3, K4 | self-protection and the compiled rules' deny entries (harness/rules/compiled) |

The runner passes the file with ``--settings`` from outside /work, where a leading ``/`` is
relative to the settings file's folder, so every path is written for ``/work`` (``--root``,
#27). Hooks of K2–K4 are added with the adapter (D4); the runner refuses hooks until then.
"""

import argparse
import json
import sys
from pathlib import Path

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
