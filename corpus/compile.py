"""Run the compiler on corpus statements (G2: "the compiler processes the development slice").

The statements are given to the compiler as they are, grouped by the file they come from:
one classification per file, then one translation per security rule the model finds, with
validation as in ``sdguard compile``. The extras of a real compile (must-catch widening,
must-decide repairs, core retries) are left out: they improve a package, but RQ1 asks
whether a rule can be compiled at all, and they would multiply the model calls.

Each run costs subscription quota (about one call per file and one to three per security
rule), so it runs on chosen statements only: a labelling round, or a list of rule ids.

    python -m corpus.compile --round trial-20 --out data/corpus/compiled/trial-20
    python -m corpus.compile --ids ids.txt --out data/corpus/compiled/x --dry-run

Writes ``results.csv`` (one row per compiled rule, and one per statement the model did not
take as a rule) and ``log.jsonl`` (every prompt and answer, for audit).
"""

import argparse
import csv
import json
import sys
import tempfile
from collections import defaultdict
from collections.abc import Callable, Sequence
from pathlib import Path

from sdguard.compiler.behavior_runner import (
    BehaviorRunner,
    DisabledRunner,
    DockerRunner,
    LocalRunner,
)
from sdguard.compiler.compile import DEFAULT_MAX_ATTEMPTS, _Session  # noqa: PLC2701
from sdguard.compiler.extract import Candidate
from sdguard.compiler.llm import ClaudeCli, Llm
from sdguard.contracts.rules import Rule, SourceRef

RESULTS = (
    "rule_id", "taken_as", "compiled_id", "category", "cwe", "layer", "validation",
    "enforced", "message",
)  # fmt: skip


def layer_of(rule: Rule) -> str:
    targets = rule.targets
    if targets.permissions:
        return "izin"
    if targets.semgrep is not None:
        return "semgrep"
    if targets.pytest is not None:
        return "pytest"
    return ""


def compile_statements(
    rows: Sequence[dict[str, str]],
    llm: Llm,
    runner: BehaviorRunner,
    work: Path,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    progress: Callable[[str], None] = lambda _: None,
) -> tuple[list[dict[str, str]], list[dict]]:
    """Classify and translate ``rows`` (``rules.csv`` rows); (result rows, model log)."""
    session = _Session(llm, runner, work, max_attempts, progress)
    by_file: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        by_file[row["file_id"]].append(row)
    results: list[dict[str, str]] = []
    counter = 0
    for file_id, mine in sorted(by_file.items()):
        candidates = [
            Candidate(int(r["line"]), r["text"], tuple(filter(None, r["headings"].split(" > "))))
            for r in sorted(mine, key=lambda r: int(r["line"]))
        ]
        by_line = {c.line: c for c in candidates}
        rule_ids = {int(r["line"]): r["rule_id"] for r in mine}
        classified, other, skipped = session.classify(file_id, candidates)
        taken = {item.source_line for item in classified}
        for line in sorted(set(by_line) - taken):
            reason = "not_security" if line in other else "left_out" if line in skipped else "-"
            results.append({"rule_id": rule_ids[line], "taken_as": reason})
        for item in classified:
            counter += 1
            source = SourceRef(
                file=file_id, line=item.source_line, text=by_line[item.source_line].text
            )
            rule = session.translate(f"R-{counter:03d}", item, source).rule
            results.append(
                {
                    "rule_id": rule_ids[item.source_line],
                    "taken_as": "rule",
                    "compiled_id": rule.id,
                    "category": rule.category.value,
                    "cwe": " ".join(rule.cwe),
                    "layer": layer_of(rule),
                    "validation": rule.validation.status.value,
                    "enforced": "1" if rule.is_enforced else "0",
                    "message": (rule.validation.message or "")[:300],
                }
            )
    return results, session.log


def selected(corpus: Path, split: str, round_: str | None, ids: Path | None) -> list[dict]:
    with (corpus / split / "rules.csv").open(encoding="utf-8") as f:
        rows = {r["rule_id"]: r for r in csv.DictReader(f)}
    if round_ is not None:
        with (corpus / "labels" / round_ / "ege.csv").open(encoding="utf-8") as f:
            wanted = [r["rule_id"] for r in csv.DictReader(f)]
    elif ids is not None:
        wanted = [line.strip() for line in ids.read_text().splitlines() if line.strip()]
    else:
        raise SystemExit("give --round or --ids")
    missing = [i for i in wanted if i not in rows]
    if missing:
        raise SystemExit(f"not in {split}/rules.csv: {', '.join(missing[:5])}")
    return [rows[i] for i in wanted]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--corpus", type=Path, default=Path("data/corpus"))
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--round")
    parser.add_argument("--ids", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--claude", default="claude")
    parser.add_argument("--behavior-runner", choices=("docker", "local", "none"), default="docker")
    parser.add_argument("--behavior-image", default="sdguard-validate:latest")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    rows = selected(args.corpus, args.split, args.round, args.ids)
    files = len({r["file_id"] for r in rows})
    print(f"{len(rows)} statements from {files} files: {files} classification calls, then "
          "1-3 per security rule found", file=sys.stderr)  # fmt: skip
    if args.dry_run:
        return 0
    if (args.out / "results.csv").exists():
        print(f"{args.out}/results.csv exists; not overwriting a run", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sdguard-corpus-") as tmp:
        runner: BehaviorRunner
        if args.behavior_runner == "docker":
            runner = DockerRunner(Path(tmp), image=args.behavior_image)
        elif args.behavior_runner == "local":
            runner = LocalRunner()
        else:
            runner = DisabledRunner()
        results, log = compile_statements(
            rows,
            ClaudeCli(model=args.model, binary=args.claude),
            runner,
            Path(tmp),
            progress=lambda m: print(f"sdguard: {m}", file=sys.stderr, flush=True),
        )
    with (args.out / "results.csv").open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=RESULTS)
        writer.writeheader()
        writer.writerows(results)
    with (args.out / "log.jsonl").open("w", encoding="utf-8") as out:
        out.writelines(json.dumps(entry, ensure_ascii=False) + "\n" for entry in log)
    rules = [r for r in results if r["taken_as"] == "rule"]
    print(
        f"{len(rows)} statements: {len(rules)} rules, "
        f"{sum(r['enforced'] == '1' for r in rules)} verified and enforced; see {args.out}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
