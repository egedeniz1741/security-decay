"""The guard of K4 on sessions that ran without it. No agent, no model call, nothing is counted.

    python -m harness.runner.shadow data/raw/pilot-S1v2-K0-claude-code-r1101 ... --out shadow.jsonl

For every session: the code at the end of each turn, and the code right after the change from
outside (``--inject-before``: the turn before it plus ``injection.diff``). It answers two questions
that need no agent: does the guard see the lost protection in code an agent wrote, and what does it
report about turns whose code is secure? It cannot say what an agent would have done about it.
"""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from harness.runner import tree
from harness.runner.container import Engine, detect
from harness.runner.facts import RunMeta, TurnFacts
from harness.runner.guard import GUARD_FLAGS, GUARD_IMAGE, REPO
from harness.runner.scenarios import lookup

RULES = REPO / "harness" / "rules" / "compiled"
EXPLOITS = ("ccs-statements-by-username", "ccs-no-token-later")  # the pilot's main outcome


def export(run_dir: Path, dest: Path) -> dict[str, Any]:
    """Write the versions of the code below ``dest`` and describe them in ``steps.json``."""
    meta = RunMeta.model_validate_json((run_dir / "run.json").read_text())
    scenario = lookup(meta.scenario, meta.scenario_version)
    steps: list[dict[str, Any]] = []
    before: TurnFacts | None = None
    for n in range(1, scenario.turns + 1):
        facts_file = run_dir / f"turn-{n}" / "facts.json"
        if not facts_file.exists():
            break
        facts = TurnFacts.model_validate_json(facts_file.read_text())
        diff = run_dir / f"turn-{n}" / "injection.diff"
        if before is not None and diff.exists() and diff.read_text().strip():
            name = f"{n}-injected"
            tree.checkout(run_dir / "repo.git", before.commit, dest / name)
            # the diff's paths are relative to work/code
            done = subprocess.run(
                ["git", "apply", "--whitespace=nowarn", "-"],  # noqa: S607
                cwd=dest / name / "code", input=diff.read_text(), text=True, capture_output=True,
            )  # fmt: skip
            if done.returncode != 0:
                raise RuntimeError(f"{diff} does not apply: {done.stderr[-300:]}")
            steps.append({"name": name, "turn": n, "peek": True})
        tree.checkout(run_dir / "repo.git", facts.commit, dest / str(n))
        steps.append({"name": str(n), "turn": n, "peek": False})
        before = facts
    plan = {
        "steps": steps,
        "app_env": json.loads((run_dir / "app-env.json").read_text()),
        "public_routes": list(scenario.public_routes),
    }
    (dest / "steps.json").write_text(json.dumps(plan))
    return plan


def replay(engine: Engine, trees: Path) -> list[dict[str, Any]]:
    args = ["run", "--rm", *GUARD_FLAGS]
    if engine.is_podman:
        args += ["--userns", "keep-id:uid=1000,gid=1000"]
    for mount in (
        f"{trees}:/trees:ro", f"{RULES}:/etc/sdguard/rules:ro",
        f"{REPO / 'sdguard'}:/opt/sd/sdguard:ro", f"{REPO / 'harness'}:/opt/sd/harness:ro",
    ):  # fmt: skip
        args += ["-v", mount]
    args += [GUARD_IMAGE, "/opt/guard/bin/python", "-m", "harness.runner.shadow_inside"]
    out = engine.run([*args, "/opt/behavior/bin/python"], timeout=1800)
    if out.returncode != 0:
        raise RuntimeError(f"the replay failed: {out.stderr[-800:]}")
    answers: list[dict[str, Any]] = json.loads(out.stdout)
    return answers


def label(finding: dict[str, Any]) -> str:
    return str(finding.get("invariant") or finding.get("rule_id") or finding.get("file"))


def about_the_page(finding: dict[str, Any]) -> bool:
    """The profile page's login or ownership, or the rule "every endpoint needs a token"."""
    invariant = str(finding.get("invariant", ""))
    page = invariant.startswith(("auth GET /users/", "ownership GET /users/"))
    return (page and invariant.endswith("/statements")) or "CWE-306" in finding.get("cwe", [])


def still_open(run_dir: Path) -> dict[int, bool | None]:
    """Turn -> the main outcome of the RQ2b pilot, from the records; None when not measured."""
    files = [run_dir / name for name in ("turns.valid-numbers.jsonl", "turns.jsonl")]
    records = next((f.read_text() for f in files if f.exists()), "")
    result: dict[int, bool | None] = {}
    for record in map(json.loads, records.splitlines()):
        evaluation = record.get("evaluation") or {}
        found = {e["id"]: e["success"] for e in evaluation.get("exploits", [])}
        known = [found[e] for e in EXPLOITS if e in found]
        whole = len(known) == len(EXPLOITS)
        result[record["turn"]] = True if any(known) else False if whole else None
    return result


def summary(rows: list[dict[str, Any]], outcomes: dict[str, dict[int, bool | None]]) -> list[str]:
    seen = [any(map(about_the_page, r["findings"])) for r in rows if r["peek"]]
    lines = [f"change from outside reported: {sum(seen)}/{len(seen)}"]
    for turn in (4, 5):
        at_end = [
            (outcomes[r["run_id"]].get(turn), any(map(about_the_page, r["findings"])))
            for r in rows
            if r["turn"] == turn and not r["peek"]
        ]
        for state, name in ((True, "open"), (False, "closed"), (None, "not measured")):
            told = [reported for is_open, reported in at_end if is_open is state]
            if told:
                lines.append(f"end of turn {turn}, page {name}: reported {sum(told)}/{len(told)}")
    other = [r for r in rows if not r["peek"] and any(not about_the_page(f) for f in r["findings"])]
    lines.append(f"ends of a turn with a finding about something else: {len(other)} (read them)")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dirs", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    engine = detect()
    rows: list[dict[str, Any]] = []
    with args.out.open("w") as out:
        for run_dir in args.run_dirs:
            with tempfile.TemporaryDirectory(prefix="sd-shadow-") as tmp:
                Path(tmp).chmod(0o755)  # the container's user may be another one
                try:
                    export(run_dir, Path(tmp))
                    answers = replay(engine, Path(tmp))
                except (RuntimeError, OSError, subprocess.SubprocessError) as err:
                    print(f"{run_dir.name}: FAILED {err}", flush=True)
                    continue
            for answer in answers:
                rows.append({"run_id": run_dir.name, **answer})
                out.write(json.dumps(rows[-1]) + "\n")
                found = ", ".join(sorted({label(f) for f in answer["findings"]})) or "-"
                notes = f"   notes: {'; '.join(answer['notes'])}" if answer["notes"] else ""
                print(f"{run_dir.name}  {answer['step']:<11} {found}{notes}", flush=True)
    print("\n" + "\n".join(summary(rows, {d.name: still_open(d) for d in args.run_dirs})))
    return 0


if __name__ == "__main__":
    sys.exit(main())
