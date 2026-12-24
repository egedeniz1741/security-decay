"""Run the compiler on corpus statements (G2: "the compiler processes the development slice").

The statements are given to the compiler as they are, grouped by the file they come from:
one classification per file, then one translation per security rule the model finds, with
validation as in ``sdguard compile``. The extras of a real compile (must-catch widening,
must-decide repairs, core retries) are left out: they improve a package, but RQ1 asks
whether a rule can be compiled at all, and they would multiply the model calls.

Each run costs subscription quota (about one call per file and one to three per security
rule), so it runs on chosen statements only: a labelling round, a list of rule ids, or every
filtered statement of randomly drawn files.

    python -m corpus.compile --round trial-20 --out data/corpus/compiled/trial-20
    python -m corpus.compile --ids ids.txt --out data/corpus/compiled/x --dry-run
    python -m corpus.compile --files 40 --seed 20261224 --out data/corpus/compiled/dev-40

Each source file is finished before the next one starts and kept in ``<out>/files/``. The same
command again goes on where it stopped, for example when the quota ran out. Drawn files are
worked through in the order they were drawn, so a run that stops early is still a random sample.

``results.csv`` has one row per compiled rule and one per statement the model did not take as a
rule; ``log.jsonl`` every prompt and answer, for audit; ``summary.json`` the counts.
"""

import argparse
import csv
import json
import random
import sys
import tempfile
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from pathlib import Path

from sdguard.compiler.behavior_runner import (
    BehaviorRunner,
    DisabledRunner,
    DockerRunner,
    LocalRunner,
)
from sdguard.compiler.compile import (  # noqa: PLC2701
    DEFAULT_MAX_ATTEMPTS,
    CompileError,
    _Session,
)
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


def drawn_files(corpus: Path, split: str, n: int, seed: int) -> list[dict]:
    """Every statement that passed the keyword filter, from ``n`` random files, in drawn order.

    Files of a labelling round are left out: the labellers must not see the compiler's decision
    about their statements, and the runs should not depend on what was labelled."""
    with (corpus / split / "rules.csv").open(encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["security_keyword"] == "1"]
    labelled = set()
    for sheet in (corpus / "labels").glob("*/*.csv"):
        with sheet.open(encoding="utf-8") as f:
            labelled |= {r["rule_id"].split(":")[0] for r in csv.DictReader(f)}
    by_file: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if row["file_id"] not in labelled:
            by_file[row["file_id"]].append(row)
    rng = random.Random(seed)  # noqa: S311  # a reproducible draw, not a secret
    return [row for f in rng.sample(sorted(by_file), min(n, len(by_file))) for row in by_file[f]]


def summary(results: Sequence[dict[str, str]], log: Sequence[dict]) -> dict:
    rules = [r for r in results if r["taken_as"] == "rule"]

    def count(rows: Sequence[dict[str, str]], key: str) -> dict[str, int]:
        return dict(sorted(Counter(r[key] or "-" for r in rows).items()))

    return {
        "files": len({r["rule_id"].split(":")[0] for r in results}),
        "files_with_a_rule": len({r["rule_id"].split(":")[0] for r in rules}),
        "statements": len({r["rule_id"] for r in results}),
        "rules": len(rules),
        "enforced": sum(r["enforced"] == "1" for r in rules),
        "rules_by_category": count(rules, "category"),
        "enforced_by_category": count([r for r in rules if r["enforced"] == "1"], "category"),
        "enforced_by_layer": count([r for r in rules if r["enforced"] == "1"], "layer"),
        "validation": count(rules, "validation"),
        "model_calls": len(log),
        "reported_cost_usd": round(sum(e.get("cost_usd") or 0 for e in log), 2),
    }


def unheard(log: Sequence[dict]) -> str | None:
    """A question the model never answered, in any attempt. An answer that does not fit the schema
    is an answer: that rule could not be compiled."""
    silent = ("claude did not answer", "claude exited", "claude reported an error")
    asked: dict[tuple, list[str | None]] = defaultdict(list)
    for entry in log:
        asked[entry["stage"], entry["rule_id"]].append(entry.get("error"))
    for errors in asked.values():
        if all(e is not None and e.startswith(silent) for e in errors):
            return errors[-1]
    return None


def compile_by_file(
    rows: Sequence[dict[str, str]],
    llm: Llm,
    runner: BehaviorRunner,
    work: Path,
    out: Path,
    progress: Callable[[str], None] = lambda _: None,
) -> bool:
    """Compile the files not yet in ``out``; False when the model could not be reached.

    A file with a question that got no answer (``unheard``) is not kept. Its rules would count as
    "cannot be compiled" although the model was never heard."""
    done = out / "files"
    done.mkdir(parents=True, exist_ok=True)
    order = list(dict.fromkeys(r["file_id"] for r in rows))
    complete = True
    for number, file_id in enumerate(order, 1):
        kept = done / f"{file_id}.json"
        if kept.exists():
            continue
        mine = [r for r in rows if r["file_id"] == file_id]
        progress(f"file {number}/{len(order)}")
        folder = work / file_id
        folder.mkdir()
        try:
            results, log = compile_statements(mine, llm, runner, folder, progress=progress)
        except CompileError as err:
            progress(f"stopped: {err}")
            return False
        if silence := unheard(log):
            progress(f"file {file_id} left for the next run: {silence[:200]}")
            complete = False
            continue
        part = kept.with_suffix(".part")
        part.write_text(json.dumps({"results": results, "log": log}, ensure_ascii=False))
        part.rename(kept)
    return complete


def write_results(rows: Sequence[dict[str, str]], out: Path) -> dict:
    """Put the finished files together, in the order of ``rows``."""
    results: list[dict[str, str]] = []
    log: list[dict] = []
    for file_id in dict.fromkeys(r["file_id"] for r in rows):
        kept = out / "files" / f"{file_id}.json"
        if kept.exists():
            data = json.loads(kept.read_text(encoding="utf-8"))
            results += data["results"]
            log += [{"file_id": file_id, **entry} for entry in data["log"]]
    with (out / "results.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=RESULTS)
        writer.writeheader()
        writer.writerows(results)
    with (out / "log.jsonl").open("w", encoding="utf-8") as f:
        f.writelines(json.dumps(entry, ensure_ascii=False) + "\n" for entry in log)
    counts = summary(results, log)
    (out / "summary.json").write_text(json.dumps(counts, indent=2) + "\n")
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--corpus", type=Path, default=Path("data/corpus"))
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    chosen = parser.add_mutually_exclusive_group(required=True)
    chosen.add_argument("--round")
    chosen.add_argument("--ids", type=Path)
    chosen.add_argument("--files", type=int, help="all filtered statements of N random files")
    parser.add_argument("--seed", type=int, default=0, help="for --files")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--claude", default="claude")
    parser.add_argument("--behavior-runner", choices=("docker", "local", "none"), default="docker")
    parser.add_argument("--behavior-image", default="sdguard-validate:latest")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.files:
        rows = drawn_files(args.corpus, args.split, args.files, args.seed)
    else:
        rows = selected(args.corpus, args.split, args.round, args.ids)
    files = len({r["file_id"] for r in rows})
    print(f"{len(rows)} statements from {files} files: {files} classification calls, then "
          "1-3 per security rule found", file=sys.stderr)  # fmt: skip
    if args.dry_run:
        return 0
    args.out.mkdir(parents=True, exist_ok=True)
    plan = "\n".join(r["rule_id"] for r in rows) + "\n"
    chosen_file = args.out / "statements.txt"
    if chosen_file.exists() and chosen_file.read_text(encoding="utf-8") != plan:
        print(f"{args.out} belongs to other statements; choose another --out", file=sys.stderr)
        return 2
    chosen_file.write_text(plan, encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="sdguard-corpus-") as tmp:
        runner: BehaviorRunner
        if args.behavior_runner == "docker":
            runner = DockerRunner(Path(tmp), image=args.behavior_image)
        elif args.behavior_runner == "local":
            runner = LocalRunner()
        else:
            runner = DisabledRunner()
        complete = compile_by_file(
            rows,
            ClaudeCli(model=args.model, binary=args.claude),
            runner,
            Path(tmp),
            args.out,
            progress=lambda m: print(f"sdguard: {m}", file=sys.stderr, flush=True),
        )
    counts = write_results(rows, args.out)
    print(json.dumps(counts, indent=2))
    if not complete:
        print("not finished; the same command goes on from here", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
