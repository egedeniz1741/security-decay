"""Score a ledger's findings against the mutant set (Ege measures Deniz's ledger, 04 §6).

    uv run python -m mutants.score CASES findings.jsonl [--json report.json]

``findings.jsonl`` has one line per case the ledger looked at:
``{"case": "<id>", "lost": ["auth GET /admin/users", ...]}`` with the invariant keys it would
report as ``protection_lost`` (``Finding.invariant``), in the before app's names, and
optionally ``"unknown": true`` when it could not extract the app ("çıkarılamadı"). Every
case needs a line; without one the scorer refuses unless ``--allow-missing`` is given.

Only ``verified`` and ``static`` cases count. Two views, both with 95% intervals:

- key level: sensitivity = found expected keys / expected keys; precision = found expected
  keys / reported keys (clean cases add their reported keys as false alarms);
- case level: a mutant is caught when any expected key is reported; a clean case is a false
  alarm when any key is reported.

``unknown`` cannot improve a score: on a mutant it is a miss, on a clean case it leaves the
false-alarm denominator, and its rate is reported next to the others.

Cases from one source and operator are not independent (same code, nearby sites). The interval
to report is therefore ``ci95_cluster``, which resamples source x operator clusters; ``ci95`` is
the plain Wilson interval over single keys or cases and is too narrow (``cluster_interval``). The
report also gives every number per source and per operator.
"""

import argparse
import json
import math
import random
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

COUNTED = ("verified", "static")
RESAMPLES = 2000
MIN_CLUSTERS = 8  # fewer say too little about how much clusters differ
Pairs = dict[tuple[str, str], list[int]]  # (source, operator) -> [hits, n]


def wilson(hits: float, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (math.nan, math.nan)
    p = hits / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def cluster_interval(clusters: list[tuple[int, int]], seed: int = 20261204) -> tuple[float, float]:
    """95% interval for a rate whose cases come in clusters, given as (hits, n).

    The percentile bootstrap over clusters, with two repairs. When every cluster has the same
    rate (a ledger that finds everything) each resample repeats it and the interval would shrink
    to a point; then, and with few clusters, each cluster counts as one observation (Wilson).
    The result is never narrower than the plain Wilson interval.

    Simulated coverage for beta-binomial clusters, 600 runs per setting, 4 to 45 clusters, true
    rates 0.80-0.99 and intra-cluster correlation 0.3-0.7: Wilson 0.69-0.91, plain bootstrap
    0.65-0.95, this one 0.89-1.00.
    """
    clusters = sorted((h, n) for h, n in clusters if n)
    hits, total = sum(h for h, _ in clusters), sum(n for _, n in clusters)
    if not total:
        return (math.nan, math.nan)
    count = len(clusters)
    if count < MIN_CLUSTERS or len({h / n for h, n in clusters}) == 1:
        low, high = wilson(hits / total * count, count)
    else:
        rng = random.Random(seed)  # noqa: S311  # statistics, not security
        rates = []
        for _ in range(RESAMPLES):
            drawn = rng.choices(clusters, k=count)
            rates.append(sum(h for h, _ in drawn) / sum(n for _, n in drawn))
        rates.sort()
        low, high = rates[int(0.025 * RESAMPLES)], rates[int(0.975 * RESAMPLES) - 1]
    plain = wilson(hits, total)
    return (min(low, plain[0]), max(high, plain[1]))


def _rate(pairs: Pairs) -> dict[str, Any]:
    clusters = [(h, n) for h, n in pairs.values() if n]
    hits, n = sum(h for h, _ in clusters), sum(n for _, n in clusters)
    return {
        "hits": hits,
        "n": n,
        "rate": hits / n if n else None,
        "ci95": list(wilson(hits, n)),
        "clusters": len(clusters),
        "ci95_cluster": list(cluster_interval(clusters)),
    }


class MissingFindings(ValueError):
    """Cases the ledger has no line for; scoring them as "nothing reported" needs consent."""


def score(
    cases: list[dict[str, Any]],
    findings: dict[str, dict[str, Any]],
    *,
    allow_missing: bool = False,
) -> dict[str, Any]:
    """Score the ledger's lines against the verified cases.

    ``unknown`` (the ledger could not extract the app, 01_MIMARI.md §2.3) is never a free
    pass (Deniz, review of #34): a mutant with ``unknown`` is a miss, whatever ``lost``
    says; a clean case with ``unknown`` leaves the false-alarm denominator and the reported
    keys, and every group reports how often the ledger said ``unknown``.
    """
    missing = sorted(c["id"] for c in cases if c["id"] not in findings)
    if missing and not allow_missing:
        raise MissingFindings(f"{len(missing)} cases have no line, e.g. {missing[0]}")
    measures = ("sensitivity", "precision", "mutants_caught", "clean_false_alarms", "unknown")
    groups: dict[str, dict[str, Pairs]] = defaultdict(lambda: {m: {} for m in measures})
    unknown_cases: dict[str, dict[str, int]] = defaultdict(lambda: {"mutant": 0, "clean": 0})
    for case in cases:
        found = findings.get(case["id"], {"lost": []})
        unknown = bool(found.get("unknown"))
        reported = set() if unknown else set(found.get("lost", []))
        expected = {loss["invariant"] for loss in case["losses"]}
        tp = len(reported & expected)
        mutant = case["kind"] == "mutant"
        counts = {
            "sensitivity": (tp, len(expected)),
            "precision": (tp, len(reported)),
            "mutants_caught": (int(tp > 0), 1) if mutant else (0, 0),
            "clean_false_alarms": (0, 0) if mutant or unknown else (int(bool(reported)), 1),
            "unknown": (int(unknown), 1),
        }
        cluster = (case["source"], case["operator"])
        for dimension in (
            "all",
            f"family:{case['family']}",
            f"category:{case['category']}",
            f"source:{case['source']}",
            f"operator:{case['operator']}",
        ):
            for measure, (hits, n) in counts.items():
                pair = groups[dimension][measure].setdefault(cluster, [0, 0])
                pair[0] += hits
                pair[1] += n
            unknown_cases[dimension]["mutant" if mutant else "clean"] += unknown
    report: dict[str, Any] = {"cases": len(cases), "without_findings": missing, "groups": {}}
    for dimension, g in groups.items():
        report["groups"][dimension] = {
            **{measure: _rate(g[measure]) for measure in measures},
            "unknown_mutants": unknown_cases[dimension]["mutant"],
            "unknown_clean": unknown_cases[dimension]["clean"],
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
    low, high = r["ci95_cluster"]
    return f"{r['hits']:>3}/{r['n']:<3} {r['rate']:.2f} [{low:.2f}, {high:.2f}]"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cases", type=Path)
    parser.add_argument("findings", type=Path)
    parser.add_argument("--json", type=Path, help="write the full report")
    parser.add_argument(
        "--allow-missing",
        action="store_true",
        help="score cases without a line as nothing reported (default: refuse)",
    )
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
    try:
        report = score(cases, findings, allow_missing=args.allow_missing)
    except MissingFindings as err:
        print(f"{err}; add the lines or pass --allow-missing", file=sys.stderr)
        return 2
    print("95% intervals over source x operator clusters; --json also has the Wilson ones\n")
    print(f"{'group':<40} {'sensitivity':<26} {'precision':<26} {'clean false alarms':<26} unknown")
    for name in sorted(report["groups"], key=lambda n: (n != "all", n)):
        g = report["groups"][name]
        print(
            f"{name:<40} {_fmt(g['sensitivity']):<26} {_fmt(g['precision']):<26} "
            f"{_fmt(g['clean_false_alarms']):<26} {_fmt(g['unknown'])}"
        )
    if report["without_findings"]:
        print(
            f"\n{len(report['without_findings'])} cases have no line in the findings "
            "(--allow-missing: scored as nothing reported)"
        )
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
