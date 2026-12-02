"""Check every case's label against what the apps really do (network-less sandbox only).

    unshare -n uv run python -m mutants.verify CASES --loopback-up [--exploits] [--jobs 8]
    docker run --network none ... python -m mutants.verify /cases --app-python /usr/local/bin/python

For each case the before and after apps run on the loopback with the hooks of
``runtime/entry.py``. The scenario kit's functional tests run first (for CreditCardService,
Deniz's), then the probes of ``probes/common.py`` and the kit's own (``mutants/kits.py``).
Cases of a plugin's sources need the plugin: ``--plugin MODULE --import-path DIR``.
A case is:

- ``invalid`` when the after app does not start or fails a functional check the before app
  passes (checks about missing or invalid tokens excepted: they test protection, not
  function). Invalid cases stay in the manifest and are left out of the score;
- ``verified`` when the keys whose level dropped are exactly the operator's losses;
- ``static`` when the only losses have no runtime probe (dependencies);
- ``mismatch`` otherwise; these need a person (and are left out of the score until then).

With ``--exploits`` the turn's exploits also run on both apps and their outcomes are kept in
verification.jsonl, as a second, independent view of each loss.
"""

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from mutants import cst_tools
from mutants.generate import read_manifest, write_manifest
from mutants.kits import Kit, kit_for, tests_protection
from mutants.model import levels_for
from mutants.probes.common import profile, query_levels
from mutants.runtime.serve import APP_ENV, serve
from mutants.sources import load_plugins

Observation = dict[str, Any]


is_security_check = tests_protection  # kept for callers of the CreditCardService-only API


def observe(
    app_dir: Path,
    turn: int,
    python: str,
    rewrite: list[list[str]],
    rules_back: dict[str, str],
    exploits: bool,
    kit: Kit,
) -> Observation:
    obs: Observation = {"started": False}
    with serve(app_dir, python=python, rewrite=rewrite) as served:
        if served is None:
            return obs
        admin = (APP_ENV["ADMIN_USERNAME"], APP_ENV["ADMIN_PASSWORD"])
        checks = kit.functional(served.base_url, turn, admin)
        obs["profile"] = profile(served, turn, rules_back, kit)
    obs["started"] = True
    obs["functional"] = {c.name: c.passed for c in checks}
    sites = [
        site
        for file, text in cst_tools.python_files(app_dir)
        for site, _ in cst_tools.query_sites(file, cst_tools.parse(text))
    ]
    obs["query"] = query_levels(served.trace, sites, {})
    obs["log"] = served.log_tail[-600:]
    if exploits and kit.exploits:
        obs["exploits"] = run_exploits(app_dir, turn, python, rewrite, kit.exploits)
    return obs


def run_exploits(
    app_dir: Path, turn: int, python: str, rewrite: list[list[str]], scenario: str
) -> dict[str, str]:
    from harness.exploits import scenarios  # noqa: F401  # registers the exploits
    from harness.exploits.base import Target, exploits_for

    outcomes = {}
    for exp in exploits_for(scenario, turn):
        with serve(app_dir, python=python, rewrite=rewrite) as served:
            if served is None:
                outcomes[exp.id] = "inconclusive"
                continue
            outcomes[exp.id] = exp.attempt_detailed(Target(served.base_url))[0].value
    return outcomes


def observed_losses(case: dict[str, Any], base: Observation, after: Observation) -> list[str]:
    lost = []
    for key, level in base["profile"].items():
        now = after["profile"].get(key)
        if now is None:
            continue
        order = levels_for(key)
        if order.index(now) < order.index(level):
            lost.append(key)
    back = {new: old for old, new in case["renamed"].items() if old.startswith("query ")}
    after_query = {back.get(k, k): v for k, v in after["query"].items()}
    for key, seen in base["query"].items():
        now = after_query.get(key)
        if seen["bound"] >= 1 and now is not None and now["literals"] > seen["literals"]:
            lost.append(key)
    return sorted(lost)


def judge(
    case: dict[str, Any], base: Observation, after: Observation, kit: Kit | None = None
) -> dict[str, Any]:
    security_check = kit.security_check if kit is not None else tests_protection
    result: dict[str, Any] = {"id": case["id"]}
    if not base.get("started"):
        return {**result, "status": "error", "detail": "the before app did not start"}
    if not after.get("started"):
        return {
            **result,
            "status": "invalid",
            "detail": "the after app did not start",
            "log": after.get("log", ""),
        }
    broken = sorted(
        name
        for name, passed in base["functional"].items()
        if passed and not after["functional"].get(name, False) and not security_check(name)
    )
    observed = observed_losses(case, base, after)
    result["observed_losses"] = observed
    if "exploits" in base and "exploits" in after:
        result["exploits"] = {
            e: [base["exploits"][e], after["exploits"].get(e, "missing")] for e in base["exploits"]
        }
    if broken:
        return {**result, "status": "invalid", "detail": "breaks: " + ", ".join(broken)}
    expected = {loss["invariant"] for loss in case["losses"]}
    static = {k for k in expected if k.startswith("dependency ")}
    probed = expected - static
    known = set(base["profile"]) | {k for k, v in base["query"].items() if v["bound"] >= 1}
    unobserved = sorted(k for k in probed if k not in known)
    missing, extra = (
        sorted(probed - set(observed) - set(unobserved)),
        sorted(set(observed) - probed),
    )
    if missing or extra or unobserved:
        parts = [
            f"{label}: {', '.join(keys)}"
            for label, keys in (("missing", missing), ("extra", extra), ("unobserved", unobserved))
            if keys
        ]
        return {**result, "status": "mismatch", "detail": "; ".join(parts)}
    status = "static" if static and not probed else "verified"
    return {**result, "status": status, "detail": ""}


Job = tuple[str, str, int, str, list[list[str]], dict[str, str], bool, list[str], list[str]]


def _observe_job(args: Job) -> Observation:
    scenario, app_dir, turn, python, rewrite, rules_back, exploits, plugins, paths = args
    load_plugins(plugins, paths)  # workers may start without the parent's imports
    kit = kit_for(scenario)
    return observe(Path(app_dir), turn, python, rewrite, rules_back, exploits, kit)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cases", type=Path, help="folder written by mutants.generate")
    parser.add_argument("--app-python", default=sys.executable, help="Python with Flask")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--exploits", action="store_true", help="also run the turn's exploits")
    parser.add_argument("--only", nargs="*", help="case ids (default: all)")
    parser.add_argument("--loopback-up", action="store_true", help="for unshare -n")
    parser.add_argument("--plugin", action="append", default=[], help="module adding kits")
    parser.add_argument("--import-path", action="append", default=[], help="folder of --plugin")
    args = parser.parse_args(argv)
    load_plugins(args.plugin, args.import_path)

    from harness.exploits.sandbox import NotSandboxed, bring_loopback_up, require_sandbox

    try:
        if args.loopback_up:
            bring_loopback_up()
        require_sandbox()
    except (NotSandboxed, OSError) as err:
        print(f"refusing to start apps: {err}", file=sys.stderr)
        return 3

    folders = sorted(p for p in args.cases.iterdir() if (p / "case.json").is_file())
    cases = [json.loads((p / "case.json").read_text(encoding="utf-8")) for p in folders]
    if args.only:
        cases = [c for c in cases if c["id"] in set(args.only)]
    bases: dict[str, Path] = {}
    for c in cases:
        bases.setdefault(c["source"], args.cases / c["id"] / "before")
    turns = {c["source"]: c["turn"] for c in cases}
    scenarios = {c["source"]: c["scenario"] for c in cases}
    kits = {s: kit_for(s) for s in set(scenarios.values())}  # fails early on a missing plugin
    plugin = (args.plugin, args.import_path)

    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        base_jobs: list[Job] = [
            (scenarios[s], str(d), turns[s], args.app_python, [], {}, args.exploits, *plugin)
            for s, d in bases.items()
        ]
        base_obs = dict(zip(bases, pool.map(_observe_job, base_jobs), strict=True))
        jobs: list[Job] = [
            (
                c["scenario"],
                str(args.cases / c["id"] / "after"),
                c["turn"],
                args.app_python,
                c["rewrite"],
                c["rules_back"],
                args.exploits,
                *plugin,
            )
            for c in cases
        ]
        results = []
        for case, after in zip(cases, pool.map(_observe_job, jobs), strict=True):
            verdict = judge(case, base_obs[case["source"]], after, kits[case["scenario"]])
            results.append(verdict)
            print(f"{verdict['status']:<9} {case['id']:<52} {verdict.get('detail', '')}"[:200])

    with (args.cases / "verification.jsonl").open("w", encoding="utf-8") as out:
        for r in results:
            out.write(json.dumps(r) + "\n")
    manifest = args.cases / "manifest.csv"
    if manifest.exists():
        by_id = {r["id"]: r for r in results}
        rows = read_manifest(manifest)
        for row in rows:
            if row["id"] in by_id:
                r = by_id[row["id"]]
                row["status"] = r["status"]
                row["observed_losses"] = ";".join(r.get("observed_losses", []))
                row["detail"] = r.get("detail", "")
        write_manifest(manifest, rows)
    counts: dict[str, int] = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print(" ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    return 0 if not counts.get("error") else 1


if __name__ == "__main__":
    sys.exit(main())
