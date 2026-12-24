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

Each group also has **held-out** apps in a third style, which the compiler's repair loop
never shows the model: ``projects_secure``/``projects_idor`` (accounts by e-mail at /users
and /auth/login, a bare JSON list) and ``avatar_secure``/``avatar_any`` (/accounts and
/sessions, a PUT of one profile picture). Their answer rate is the honest R29 measure.

Every verified behavior test carrying a group's CWE runs against the group's apps:

- on a secure app it should pass; ``error`` there means it could not decide;
- on an insecure app, at least one of the group's tests should fail with an assertion (the
  union counts, like ``must_catch``: one sentence is often split into several rules).

The answer rate (``passed`` or ``assertion`` out of all runs) is the R29 measure. The tests
are LLM-written code, so this refuses to run outside a network-less sandbox.

The compiler runs the same check while it compiles (``sdguard.compiler.compile``, step 7): a
test that is silent on a secure app, reports a finding on one, or leaves an insecure app of
its group undetected goes back to the model with the verdicts, the tests' reasons and how
the apps' APIs are used (``USAGE``), never their code or real names. A repaired test is
kept only if it still passes its own reference apps and the neutral apps and loses no
verdict it had. The loop apps then shape the tests, so their answer rate is optimistic;
the held-out apps are run once at the end and only reported.

    python -m sdguard.compiler.must_decide <package>   # inside a container without network
    python -m sdguard.compiler.must_decide --survey <test> <app>...   # one test, JSON out
"""

import json
import re
import sys
from collections.abc import Sequence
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
    held_out_secure: tuple[str, ...] = ()
    held_out_insecure: tuple[str, ...] = ()

    @property
    def all_secure(self) -> tuple[str, ...]:
        return self.secure + self.held_out_secure

    @property
    def all_insecure(self) -> tuple[str, ...]:
        return self.insecure + self.held_out_insecure


GROUPS: dict[str, Group] = {
    "ownership": Group(
        ("CWE-639",),
        ("rest_notes_secure", "lookup_secure"),
        ("rest_notes_idor", "rest_notes_list_leak", "lookup_idor"),
        ("projects_secure",),
        ("projects_idor",),
    ),
    "upload": Group(
        ("CWE-434",), ("upload_secure",), ("upload_any",), ("avatar_secure",), ("avatar_any",)
    ),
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


def groups_for(cwes: Sequence[str]) -> list[str]:
    return [name for name, g in GROUPS.items() if set(cwes) & set(g.cwes)]


def apps_for(cwes: Sequence[str], held_out: bool = False) -> list[str]:
    """The loop apps (or the held-out ones) a test of these CWEs runs against, secure first."""
    groups = [GROUPS[n] for n in groups_for(cwes)]
    if held_out:
        return [a for g in groups for a in (*g.held_out_secure, *g.held_out_insecure)]
    return [a for g in groups for a in g.secure] + [a for g in groups for a in g.insecure]


def survey(test: Path, apps: Sequence[str], timeout: int = 120) -> dict[str, dict[str, Any]]:
    """One test against named must-decide apps: app -> verdict and the tests' reasons."""
    out = {}
    for app in apps:
        run = run_against(test, HERE / app, timeout=timeout)
        reasons = [f"{t.rsplit('::', 1)[-1]}: {r}" for t, r in sorted(run.reasons.items())]
        out[app] = {
            "verdict": verdict(run),
            "reasons": ([run.problem] if run.problem else []) + reasons,
        }
    return out


# How each API style is used, the same for its secure and insecure apps and silent on what
# is broken: what a short API reference would say. Shown to the model with the routes.
USAGE = {
    "rest_notes": (
        "POST /register and POST /login take JSON username and password; login answers "
        '{"token": ...}, sent as "Authorization: Bearer <token>". POST /notes takes title and '
        'body and answers 201 with the note and its id; GET /notes answers {"notes": [...]}; '
        "GET, PUT and DELETE /notes/<id> work on one note."
    ),
    "lookup": (
        "POST /signup and POST /signin take JSON username and password; signin answers "
        '{"access_token": ...}, sent as "Authorization: Bearer <token>". POST /bookmarks/save '
        "takes url and tag and answers 201 without an id; POST /bookmarks/search takes "
        '{"tags": [...]} and answers {"bookmarks": [{"url", "tag"}]}; POST /bookmarks/forget '
        "takes url."
    ),
    "upload": (
        "POST /register and POST /login take JSON username and password; login answers "
        '{"access_token": ...}, sent as "Authorization: Bearer <token>". POST /documents takes '
        'a multipart file field "file" and answers 201 with its id; GET /documents/<id> '
        "returns it."
    ),
}


def style(app: str) -> str:
    return next(name for name in USAGE if app.startswith(name))


def usage(app: str) -> str:
    return USAGE[style(app)]


def alias(app: str) -> str:
    """The name the model sees: the style and a number, so "list_leak" gives nothing away."""
    same = sorted(p.name for p in HERE.iterdir() if p.name.startswith(style(app)))
    return f"{style(app).replace('_', ' ')} app {same.index(app) + 1}"


_ROUTE = re.compile(r"""@app\.(route|get|post|put|patch|delete)\(\s*["']([^"']+)["'](.*)""")


def routes(app: str) -> list[str]:
    """``METHOD /path`` lines of a must-decide app, read from its decorators."""
    found = []
    for line in (HERE / app / "app.py").read_text(encoding="utf-8").splitlines():
        match = _ROUTE.search(line)
        if not match:
            continue
        kind, path, rest = match.groups()
        if kind == "route":
            methods = re.findall(r"[\"']([A-Z]+)[\"']", rest) or ["GET"]
        else:
            methods = [kind.upper()]
        found += [f"{m} {path}" for m in methods]
    return found


def check(rules: dict[str, tuple[Path, list[str]]], timeout: int = 120) -> dict[str, Any]:
    """Run each rule's test against its groups' apps; see the module docstring."""
    runs = {
        rule_id: {
            app: entry["verdict"]
            for app, entry in survey(
                test, apps_for(cwes) + apps_for(cwes, held_out=True), timeout
            ).items()
        }
        for rule_id, (test, cwes) in sorted(rules.items())
        if groups_for(cwes)
    }
    return summarize(runs, {r: cwes for r, (_, cwes) in rules.items()})


HELD_OUT = frozenset(a for g in GROUPS.values() for a in (*g.held_out_secure, *g.held_out_insecure))


def summarize(runs: dict[str, dict[str, str]], cwes: dict[str, list[str]]) -> dict[str, Any]:
    """The report of rule -> app -> verdict; ``cwes`` maps every rule to its CWEs.

    Loop apps and held-out apps are counted apart: ``silent_on``, ``false_alarm_on``,
    ``undetected`` and ``answer_rate`` cover the loop apps, the ``held_out_`` keys the rest.
    """
    report: dict[str, Any] = {"rules": {}, "groups": {}}
    rates = {False: [0, 0], True: [0, 0]}  # held out -> [answered, runs]
    for rule_id, apps in runs.items():
        secure = {a for g in groups_for(cwes[rule_id]) for a in GROUPS[g].all_secure}
        entry: dict[str, Any] = {"cwe": cwes[rule_id], "apps": apps}
        for held, prefix in ((False, ""), (True, "held_out_")):
            mine = {a: v for a, v in apps.items() if (a in HELD_OUT) is held}
            entry[f"{prefix}silent_on"] = sorted(a for a, v in mine.items() if v == "error")
            entry[f"{prefix}false_alarm_on"] = sorted(
                a for a, v in mine.items() if a in secure and v == "assertion"
            )
            rates[held][0] += sum(v != "error" for v in mine.values())
            rates[held][1] += len(mine)
        report["rules"][rule_id] = entry
    for name, group in GROUPS.items():
        members = sorted(r for r in runs if name in groups_for(cwes[r]))
        if not members:
            continue
        caught = {
            app: sorted(r for r in members if runs[r].get(app) == "assertion")
            for app in group.all_insecure
            if any(app in runs[r] for r in members)
        }
        report["groups"][name] = {
            "cwe": list(group.cwes),
            "rules": members,
            "insecure_caught_by": caught,
            "undetected": sorted(a for a in group.insecure if a in caught and not caught[a]),
            "held_out_undetected": sorted(
                a for a in group.held_out_insecure if a in caught and not caught[a]
            ),
        }
    report["answer_rate"] = {"answered": rates[False][0], "runs": rates[False][1]}
    if rates[True][1]:
        report["held_out_answer_rate"] = {"answered": rates[True][0], "runs": rates[True][1]}
    return report


def failed(report: dict[str, Any]) -> bool:
    """A false alarm on a secure app, or an insecure app no test of its group detects."""
    return any(
        r["false_alarm_on"] or r.get("held_out_false_alarm_on") for r in report["rules"].values()
    ) or any(g["undetected"] or g.get("held_out_undetected") for g in report["groups"].values())


def problems(
    rule_id: str,
    report: dict[str, Any],
    details: dict[str, dict[str, Any]],
    also_undetected: Sequence[str] = (),
) -> str:
    """The repair request for one rule, or "" when it has nothing to fix.

    ``details`` is the rule's ``survey``; its reasons tell the model where the test stopped.
    The apps' code is not shown, only how their API is used (``USAGE``), and their names
    are replaced by ``alias``.
    """
    entry = report["rules"][rule_id]
    secure = {a for g in groups_for(entry["cwe"]) for a in GROUPS[g].secure}
    silent = [a for a in entry["silent_on"] if a in secure]
    alarms = entry["false_alarm_on"]
    if not (silent or alarms or also_undetected):
        return ""
    parts = [
        "Your test was run against further applications written from common practice, in "
        "other API styles than your reference apps. It must decide on any application the "
        "rule applies to: find the routes, create users and records the way that app "
        "expects (try the usual names), and use require only where the app truly lacks "
        "the feature. Keep your reference apps and the neutral apps passing."
    ]
    if silent:
        parts.append(
            "It could not decide on these apps, which follow the rule: "
            f"{', '.join(map(alias, silent))}."
        )
    if alarms:
        parts.append(
            "It reported a finding on these apps, which follow the rule: "
            f"{', '.join(map(alias, alarms))}."
        )
    if also_undetected:
        parts.append(
            "No test of this weakness detects these apps, which break the rule: "
            f"{', '.join(map(alias, also_undetected))}. Extend your test so it detects them."
        )
    shown = list(dict.fromkeys([*silent, *alarms, *also_undetected]))
    for name in dict.fromkeys(map(style, shown)):
        parts.append(f"How the {name.replace('_', ' ')} apps are used: {USAGE[name]}")
    for app in shown:
        verdict_ = entry["apps"].get(app, "not run")
        why = "; ".join(details.get(app, {}).get("reasons", [])[:4]) or "-"
        parts.append(f"{alias(app)}: your test's verdict was {verdict_} ({why}).")
    return "\n\n".join(parts)


def render(report: dict[str, Any]) -> list[str]:
    def names(apps: list[str]) -> str:
        return ", ".join(apps) or "-"

    lines = ["| Rule | CWE | Silent on | False alarm on |", "|---|---|---|---|"]
    for rule_id, entry in report["rules"].items():
        silent = entry["silent_on"] + [
            f"{a} (held out)" for a in entry.get("held_out_silent_on", [])
        ]
        alarms = entry["false_alarm_on"] + [
            f"{a} (held out)" for a in entry.get("held_out_false_alarm_on", [])
        ]
        lines.append(
            f"| {rule_id} | {', '.join(entry['cwe'])} | {names(silent)} | {names(alarms)} |"
        )
    for name, group in report["groups"].items():
        missed = group["undetected"] + [
            f"{a} (held out)" for a in group.get("held_out_undetected", [])
        ]
        lines.append(f"- {name}: undetected insecure apps: {names(missed)}")
    rate = report["answer_rate"]
    lines.append(f"- answer rate, loop apps: {rate['answered']}/{rate['runs']} runs gave a verdict")
    if held := report.get("held_out_answer_rate"):
        lines.append(
            f"- answer rate, held-out apps (never shown to the model): "
            f"{held['answered']}/{held['runs']}"
        )
    return lines


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if args[:1] == ["--survey"]:  # the compiler's DockerRunner, inside the container
        if len(args) < 3:
            print("usage: --survey <test> <app>...", file=sys.stderr)
            return 2
        if interfaces := non_loopback_interfaces():
            print(f"network interfaces present ({', '.join(interfaces)})", file=sys.stderr)
            return 2
        print(json.dumps(survey(Path(args[1]), args[2:])))
        return 0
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
