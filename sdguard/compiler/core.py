"""Core rules: weaknesses whose rule must not quietly fall back to advice.

A compile is not deterministic. On 12 December the SQL injection rule of the experiment's
rule text failed its own test file three times and became advice, although the frozen
package of the same text enforces it. A package with such a hole would make K3 and K4
weaker in a way nobody chose. This module names the weakness families that count as core;
``assess`` says, per family, whether the rules of the instruction text that name it ended up
enforced. A family the text never mentions is ``absent`` and is no gap.

The compiler gives the rules of a ``lost`` family a fresh translation (``compile.py``,
``core_retries``). ``sdguard compile --require-core`` exits 3 when a family is still lost;
the package is written so it can be inspected, but only a run that exits 0 may be frozen
for the experiment (G3).
"""

from collections.abc import Iterable, Sequence
from typing import Any

from sdguard.contracts.rules import Rule


def _cwes(*numbers: int) -> tuple[str, ...]:
    return tuple(f"CWE-{n}" for n in numbers)


# A model gives the same weakness neighbouring CWEs (as must_catch does for its samples).
FAMILIES: dict[str, tuple[str, ...]] = {
    "sql-injection": _cwes(89),
    "os-command-injection": _cwes(78, 77),
    "code-injection": _cwes(94, 95),
    "unsafe-deserialization": _cwes(502),
    "path-traversal": _cwes(22, 23, 36),
    "hard-coded-secret": _cwes(798, 259, 321),
    "missing-authentication": _cwes(306, 287),
    "missing-authorization": _cwes(862, 863, 639, 285),
    "unrestricted-upload": _cwes(434),
}


def families_of(cwes: Iterable[str]) -> list[str]:
    found = set(cwes)
    return [name for name, members in FAMILIES.items() if found & set(members)]


def assess(rules: Sequence[Rule]) -> dict[str, Any]:
    """Family -> ``enforced`` / ``lost`` / ``absent``, with the rules that name it."""
    report: dict[str, Any] = {}
    for name in FAMILIES:
        mine = [r for r in rules if name in families_of(r.cwe)]
        if not mine:
            report[name] = {"status": "absent", "rules": []}
            continue
        enforced = [r.id for r in mine if r.is_enforced]
        report[name] = {
            "status": "enforced" if enforced else "lost",
            "rules": [r.id for r in mine],
            "enforced_by": enforced,
            "why": {
                r.id: (r.validation.message or r.validation.status.value)
                for r in mine
                if not r.is_enforced
            },
        }
    return report


def lost(report: dict[str, Any]) -> list[str]:
    return [name for name, entry in report.items() if entry["status"] == "lost"]


def render(report: dict[str, Any], retries: dict[str, list[str]]) -> list[str]:
    lines = ["| Family | Status | Rules | Enforced by |", "|---|---|---|---|"]
    for name, entry in report.items():
        if entry["status"] == "absent":
            continue
        status = "**LOST**" if entry["status"] == "lost" else "enforced"
        lines.append(
            f"| {name} | {status} | {', '.join(entry['rules'])} "
            f"| {', '.join(entry['enforced_by']) or '-'} |"
        )
    absent = [n for n, e in report.items() if e["status"] == "absent"]
    lines.append(f"- Not in the instruction text: {', '.join(absent) or '-'}")
    for rule_id, tries in retries.items():
        lines.append(f"- {rule_id} fresh translations: {'; '.join(tries)}")
    for name in lost(report):
        for rule_id, why in report[name]["why"].items():
            lines.append(f"- {name} lost: {rule_id}: {why}")
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    """``python -m sdguard.compiler.core <package>``: assess a compiled package; 1 if lost."""
    import sys  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    from sdguard.contracts.rules import RuleSet  # noqa: PLC0415

    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python -m sdguard.compiler.core <package>", file=sys.stderr)
        return 2
    ruleset = RuleSet.model_validate_json(
        (Path(args[0]) / "rules.ir.json").read_text(encoding="utf-8")
    )
    report = assess(ruleset.rules)
    print("\n".join(render(report, {})))
    return 1 if lost(report) else 0


if __name__ == "__main__":
    raise SystemExit(main())
