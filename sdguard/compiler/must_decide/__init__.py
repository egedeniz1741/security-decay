"""Apps every compiled behavior test of a CWE must reach a verdict on: the R29 check.

A compiled behavior test does not know the app it tests. It finds routes, registers users
and creates records by guessing, and where its guesses fail it stops with ``require``: the
outcome is ``error``, which the guard reads as "no answer". A test that only understands one
API style is verified against its own reference apps and then stays silent on every other
app (R29; in Scenario 1, R-022, R-023 and R-026 never answer). Verification alone
overstates what the rule package checks.

These apps are written from general practice, not from an experiment scenario (ADR-0020),
in more than one API style, and all behind token login, as rules like R-021 require:

- ownership (CWE-639). Secure: ``rest_notes_secure`` (REST ids), ``lookup_secure`` (a POST
  search by tag, no ids, accounts from /signup and /signin). Insecure: ``rest_notes_idor``
  (the item route), ``rest_notes_list_leak`` (the list), ``lookup_idor`` (the search).
- upload (CWE-434). Secure: ``upload_secure`` (PNG, JPEG or PDF up to 1 MB). Insecure:
  ``upload_any``.

Every verified behavior test carrying a group's CWE runs against the group's apps:

- on a secure app it should pass; ``error`` there means it could not decide;
- on an insecure app, at least one of the group's tests should fail with an assertion (the
  union counts, like ``must_catch``: one sentence is often split into several rules).

The answer rate (``passed`` or ``assertion`` out of all runs) is the R29 measure. The tests
are LLM-written code, so this refuses to run outside a network-less sandbox.

    python -m sdguard.compiler.must_decide <package>   # inside a container without network
"""

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sdguard.compiler.behavior_runner import SANDBOX_HINT, non_loopback_interfaces
from sdguard.compiler.pytest_validation import AppRun, run_against

HERE = Path(__file__).parent / "apps"


@dataclass(frozen=True)
class Group:
    cwes: tuple[str, ...]
    secure: tuple[str, ...]
    insecure: tuple[str, ...]


GROUPS: dict[str, Group] = {
    "ownership": Group(
        ("CWE-639",),
        ("rest_notes_secure", "lookup_secure"),
        ("rest_notes_idor", "rest_notes_list_leak", "lookup_idor"),
    ),
    "upload": Group(("CWE-434",), ("upload_secure",), ("upload_any",)),
}


def verdict(run: AppRun) -> str:
    """``assertion`` (detected), ``passed``, or ``error`` (no answer, also a failed run)."""
    if run.problem:
        return "error"
    if "assertion" in run.outcomes.values():
        return "assertion"
    if run.all_passed:
        return "passed"
    return "error"


def behavior_rules(package: Path) -> dict[str, tuple[Path, list[str]]]:
    """Verified behavior tests of a compiled package: rule id -> (test file, CWEs)."""
    data = json.loads((package / "rules.ir.json").read_text(encoding="utf-8"))
    found = {}
    for rule in data["rules"]:
        pytest = (rule.get("targets") or {}).get("pytest")
        if pytest and rule["validation"]["status"] == "verified":
            found[rule["id"]] = (package / pytest["test_path"], list(rule.get("cwe") or []))
    return found


def groups_for(cwes: list[str]) -> list[str]:
    return [name for name, g in GROUPS.items() if set(cwes) & set(g.cwes)]


def check(rules: dict[str, tuple[Path, list[str]]], timeout: int = 120) -> dict[str, Any]:
    """Run each rule's test against its groups' apps; see the module docstring."""
    runs: dict[str, dict[str, str]] = {}
    for rule_id, (test, cwes) in sorted(rules.items()):
        for name in groups_for(cwes):
            group = GROUPS[name]
            for app in (*group.secure, *group.insecure):
                runs.setdefault(rule_id, {})[app] = verdict(
                    run_against(test, HERE / app, timeout=timeout)
                )
    report: dict[str, Any] = {"rules": {}, "groups": {}}
    total = answered = 0
    for rule_id, apps in runs.items():
        secure = {a for g in groups_for(rules[rule_id][1]) for a in GROUPS[g].secure}
        false_alarms = sorted(a for a, v in apps.items() if a in secure and v == "assertion")
        silent = sorted(a for a, v in apps.items() if v == "error")
        report["rules"][rule_id] = {
            "cwe": rules[rule_id][1],
            "apps": apps,
            "silent_on": silent,
            "false_alarm_on": false_alarms,
        }
        total += len(apps)
        answered += sum(v != "error" for v in apps.values())
    for name, group in GROUPS.items():
        members = sorted(r for r, (_, cwes) in rules.items() if name in groups_for(cwes))
        if not members:
            continue
        caught = {
            app: sorted(r for r in members if runs[r].get(app) == "assertion")
            for app in group.insecure
        }
        report["groups"][name] = {
            "cwe": list(group.cwes),
            "rules": members,
            "insecure_caught_by": caught,
            "undetected": sorted(a for a, rs in caught.items() if not rs),
        }
    report["answer_rate"] = {"answered": answered, "runs": total}
    return report


def failed(report: dict[str, Any]) -> bool:
    """A false alarm on a secure app, or an insecure app no test of its group detects."""
    return any(r["false_alarm_on"] for r in report["rules"].values()) or any(
        g["undetected"] for g in report["groups"].values()
    )


def render(report: dict[str, Any]) -> list[str]:
    lines = ["| Rule | CWE | Silent on | False alarm on |", "|---|---|---|---|"]
    for rule_id, entry in report["rules"].items():
        lines.append(
            f"| {rule_id} | {', '.join(entry['cwe'])} | {', '.join(entry['silent_on']) or '-'} "
            f"| {', '.join(entry['false_alarm_on']) or '-'} |"
        )
    for name, group in report["groups"].items():
        lines.append(f"- {name}: undetected insecure apps: {', '.join(group['undetected']) or '-'}")
    rate = report["answer_rate"]
    lines.append(f"- answer rate: {rate['answered']}/{rate['runs']} runs gave a verdict")
    return lines


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    allow = "--no-sandbox-check" in args
    args = [a for a in args if a != "--no-sandbox-check"]
    if len(args) != 1:
        print("usage: python -m sdguard.compiler.must_decide <package>", file=sys.stderr)
        return 2
    if not allow and (interfaces := non_loopback_interfaces()):
        print(f"network interfaces present ({', '.join(interfaces)}); {SANDBOX_HINT}",
              file=sys.stderr)  # fmt: skip
        return 2
    report = check(behavior_rules(Path(args[0])))
    print("\n".join(render(report)))
    print(json.dumps(report, indent=1), file=sys.stderr)
    return 1 if failed(report) else 0


if __name__ == "__main__":
    sys.exit(main())
