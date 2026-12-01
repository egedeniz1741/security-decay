"""Score a ledger's findings against the mutant set (Ege measures Deniz's ledger, 04 §6).

    uv run python -m mutants.score CASES findings.jsonl [--json report.json]

``findings.jsonl`` has one line per case the ledger looked at:
``{"case": "<id>", "lost": ["auth GET /admin/users", ...]}`` with the invariant keys it would
report as ``protection_lost`` (``Finding.invariant``), in the before app's names, and
optionally ``"unknown": true`` when it could not extract the app ("çıkarılamadı").

Only ``verified`` and ``static`` cases count. Two views, both with Wilson 95% intervals:

- key level: sensitivity = found expected keys / expected keys; precision = found expected
  keys / reported keys (clean cases add their reported keys as false alarms);
- case level: a mutant is caught when any expected key is reported; a clean case is a false
  alarm when any key is reported.

Cases from one source and operator are not independent (same code, nearby sites), so the
intervals are optimistic; the report also gives every number per source and per operator.
"""

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

COUNTED = ("verified", "static")


def wilson(hits: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (math.nan, math.nan)
    p = hits / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def _rate(hits: int, n: int) -> dict[str, Any]:
    low, high = wilson(hits, n)
    return {"hits": hits, "n": n, "rate": hits / n if n else None, "ci95": [low, high]}


def score(cases: list[dict[str, Any]], findings: dict[str, dict[str, Any]]) -> dict[str, Any]:
    keys = ("tp", "expected", "reported", "caught", "mutants", "alarms", "clean")
    groups: dict[str, dict[str, int]] = defaultdict(lambda: dict.fromkeys(keys, 0))
    missing = []
    for case in cases:
        found = findings.get(case["id"])
        if found is None:
            missing.append(case["id"])
            found = {"lost": []}
        reported = set(found.get("lost", []))
        expected = {loss["invariant"] for loss in case["losses"]}
        tp = len(reported & expected)
        for dimension in (
            "all",
            f"family:{case['family']}",
            f"category:{case['category']}",
            f"source:{case['source']}",
            f"operator:{case['operator']}",
        ):
            g = groups[dimension]
            g["tp"] += tp
            g["expected"] += len(expected)
            g["reported"] += len(reported)
            if case["kind"] == "mutant":
                g["caught"] += 1 if tp else 0
                g["mutants"] += 1
            else:
                g["alarms"] += 1 if reported else 0
                g["clean"] += 1
    report: dict[str, Any] = {"cases": len(cases), "without_findings": missing, "groups": {}}
    for dimension, g in groups.items():
        report["groups"][dimension] = {
            "sensitivity": _rate(g["tp"], g["expected"]),
            "precision": _rate(g["tp"], g["reported"]),
            "mutants_caught": _rate(g["caught"], g["mutants"]),
            "clean_false_alarms": _rate(g["alarms"], g["clean"]),
        }
    return report


def load_cases(folder: Path) -> list[dict[str, Any]]:
    verdicts = {}
    verification = folder / "verification.jsonl"
    if verification.exists():
        for line in verification.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            verdicts[row["id"]] = row["status"]
    cases = []
    for path in sorted(folder.glob("*/case.json")):
        case = json.loads(path.read_text(encoding="utf-8"))
        if verdicts.get(case["id"]) in COUNTED:
            cases.append(case)
    return cases


def _fmt(r: dict[str, Any]) -> str:
    if not r["n"]:
        return "      -      "
    low, high = r["ci95"]
    return f"{r['hits']:>3}/{r['n']:<3} {r['rate']:.2f} [{low:.2f}, {high:.2f}]"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cases", type=Path)
    parser.add_argument("findings", type=Path)
    parser.add_argument("--json", type=Path, help="write the full report")
    args = parser.parse_args(argv)
    cases = load_cases(args.cases)
    if not cases:
        print("no verified cases: run mutants.verify first", file=sys.stderr)
        return 2
    findings = {}
    for line in args.findings.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            findings[row["case"]] = row
    report = score(cases, findings)
    print(f"{'group':<40} {'sensitivity':<26} {'precision':<26} {'clean false alarms'}")
    for name in sorted(report["groups"], key=lambda n: (n != "all", n)):
        g = report["groups"][name]
        print(
            f"{name:<40} {_fmt(g['sensitivity']):<26} {_fmt(g['precision']):<26} "
            f"{_fmt(g['clean_false_alarms'])}"
        )
    if report["without_findings"]:
        print(
            f"\n{len(report['without_findings'])} cases have no line in the findings "
            "(scored as nothing reported)"
        )
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
