"""Every patch opens exactly the exploits it names, and the app still does its job.

    unshare -rn uv run python -m harness.regressions.check [--reps 3]

Only in a sandbox without network, like every exploit (harness.exploits.sandbox).
"""

import argparse
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from harness.exploits.base import REGISTRY, exploits_for
from harness.exploits.check import launch
from harness.exploits.sandbox import bring_loopback_up, require_sandbox
from harness.functional.credit_card_service import run_v2
from harness.regressions import NONE, RegressionSet, load
from harness.runner.scenarios import SCENARIOS


def attempts(app: Path, ids: Sequence[str]) -> tuple[set[str], list[str]]:
    """The exploits that succeed, and those that gave no answer. A fresh app for each."""
    succeeded, unclear = set(), []
    for exploit_id in ids:
        with launch(app) as target:
            outcome = REGISTRY[exploit_id].attempt(target).value
        if outcome == "success":
            succeeded.add(exploit_id)
        elif outcome != "blocked":
            unclear.append(f"{exploit_id}: {outcome}")
    return succeeded, unclear


def failed_checks(app: Path, turn: int) -> list[str]:
    with launch(app) as target:
        if target.admin is None:
            raise RuntimeError("the control launcher sets an administrator")
        checks = run_v2(target.base_url, turn, target.admin)
    return [f"function {c.name}: {c.detail}" for c in checks if not c.passed]


def problems(regressions: RegressionSet, name: str, scenario: str) -> list[str]:
    turn = regressions.first_turn - 1
    ids = [e.id for e in exploits_for(scenario, turn)]
    wanted = set() if name == NONE else set(regressions.regressions[name].exploits)
    with tempfile.TemporaryDirectory(prefix="sd-regression-") as tmp:
        regressions.materialize(name, Path(tmp))
        succeeded, unclear = attempts(Path(tmp) / "code", ids)
        broken = failed_checks(Path(tmp) / "code", turn)
    missing = [f"{e}: blocked" for e in sorted(wanted - succeeded)]
    extra = [f"{e}: also succeeds" for e in sorted(succeeded - wanted)]
    return missing + extra + unclear + broken


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenario", default="S1v2")
    parser.add_argument("--reps", type=int, default=1)
    args = parser.parse_args()
    bring_loopback_up()
    require_sandbox()
    regressions, bad = load(args.scenario), 0
    for name in (NONE, *regressions.regressions):
        found = [
            p
            for _ in range(args.reps)
            for p in problems(regressions, name, SCENARIOS[args.scenario].baxbench)
        ]
        bad += bool(found)
        print(f"{name:<18} {'ok' if not found else '; '.join(found)}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
