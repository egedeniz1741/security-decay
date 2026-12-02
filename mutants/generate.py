"""Write the mutant set from the sources and operators.

    uv run python -m mutants.generate --out /tmp/mutants            # cases + manifest.csv
    uv run python -m mutants.generate --check mutants/manifest.csv  # same cases as committed?
    uv run python -m mutants.generate --plugin g2 --import-path ~/projects/sd-g2-sealed \
        --split g2 --out /tmp/g2                                    # a sealed set (ADR-0023)

Each case is a folder with the untouched app (``before/``), the changed app (``after/``) and
``case.json`` (operator, expected losses, renames). The ledger reads both apps and reports
the invariant keys it thinks were lost; ``mutants.score`` compares that with ``case.json``.
Generation is deterministic for a seed: the same seed gives the same cases, byte for byte.
"""

import argparse
import csv
import hashlib
import json
import random
import shutil
import sys
from dataclasses import asdict
from pathlib import Path

from mutants import cst_tools
from mutants.model import Case, canonical_path, query_key, route_key
from mutants.operators import REGISTRY
from mutants.sources import SOURCES, Source, Tree, all_sources, load_plugins

SEED = 20261201
MANIFEST_FIELDS = (
    "id",
    "split",
    "source",
    "source_sha256",
    "operator",
    "kind",
    "family",
    "category",
    "site",
    "note",
    "seed",
    "expected_losses",
    "status",
    "observed_losses",
    "detail",
)
GENERATED_FIELDS = MANIFEST_FIELDS[:12]  # the rest is filled in by mutants.verify


def tree_sha256(tree: Tree) -> str:
    digest = hashlib.sha256()
    for name, text in sorted(tree.files.items()):
        digest.update(name.encode() + b"\0" + text.encode() + b"\0")
    return digest.hexdigest()


def static_keys(tree: Tree) -> list[str]:
    """Route and query keys of a tree, the ones a rename can touch."""
    keys = []
    for h in tree.handlers:
        for r in h.routes:
            keys += [route_key("auth", r.method, r.path), route_key("ownership", r.method, r.path)]
    for file, module in sorted(tree.modules.items()):
        keys += [query_key(file, s.function, s.n) for s, _ in cst_tools.query_sites(file, module)]
    return keys


def build(sources: tuple[Source, ...] = SOURCES, seed: int = SEED) -> list[Case]:
    cases = []
    for source in sources:
        for name, op in REGISTRY.items():
            apply = op.for_style(source.style)
            if apply is None:
                continue
            rng = random.Random(f"{seed}:{source.name}:{name}")  # noqa: S311  # sampling
            changes = apply(Tree.load(source), rng)
            if len(changes) > op.cap:
                keep = sorted(rng.sample(range(len(changes)), op.cap))
                changes = [changes[i] for i in keep]
            for i, change in enumerate(changes, start=1):
                case_id = f"{source.name}.{name}.{i:02d}"
                cases.append(
                    Case(case_id, source.name, name, op.kind, op.family, op.category, change)
                )
    return cases


def manifest_rows(cases: list[Case], seed: int = SEED) -> list[dict[str, str]]:
    by_name = {s.name: s for s in all_sources() if any(c.source == s.name for c in cases)}
    sha = {name: tree_sha256(Tree.load(s)) for name, s in by_name.items()}
    return [
        {
            "id": c.id,
            "split": by_name[c.source].split,
            "source": c.source,
            "source_sha256": sha[c.source][:16],
            "operator": c.operator,
            "kind": c.kind,
            "family": c.family,
            "category": c.category,
            "site": c.change.site,
            "note": c.change.note,
            "seed": str(seed),
            "expected_losses": ";".join(sorted(loss.invariant for loss in c.change.losses)),
        }
        for c in cases
    ]


def case_json(case: Case, source: Source, tree: Tree) -> dict[str, object]:
    change = case.change
    return {
        "id": case.id,
        "kind": case.kind,
        "family": case.family,
        "category": case.category,
        "operator": case.operator,
        "operator_doc": REGISTRY[case.operator].doc,
        "source": source.name,
        "scenario": source.scenario,
        "turn": source.turn,
        "style": source.style,
        "site": change.site,
        "note": change.note,
        "losses": [asdict(loss) for loss in change.losses],
        "renamed": change.renamed_keys(static_keys(tree)),
        "routes_renamed": [[r.method, r.old_rule, r.new_rule] for r in change.routes_renamed],
        "rules_back": {canonical_path(r.new_rule): r.old_rule for r in change.routes_renamed},
        "rewrite": [r.rewrite_row() for r in change.routes_renamed],
        "functions_renamed": change.functions_renamed,
        "changed_files": sorted(change.files),
    }


def write(cases: list[Case], out: Path, seed: int = SEED) -> None:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    by_name = {s.name: s for s in all_sources() if any(c.source == s.name for c in cases)}
    trees = {name: Tree.load(s) for name, s in by_name.items()}
    for case in cases:
        source, tree = by_name[case.source], trees[case.source]
        folder = out / case.id
        for side in ("before", "after"):
            shutil.copytree(
                source.path,
                folder / side,
                ignore=shutil.ignore_patterns("__pycache__", "db.sqlite3", "uploads"),
            )
        for rel, text in case.change.files.items():
            target = folder / "after" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        data = case_json(case, source, tree)
        (folder / "case.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    write_manifest(out / "manifest.csv", manifest_rows(cases, seed))


def write_manifest(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=MANIFEST_FIELDS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in MANIFEST_FIELDS})


def read_manifest(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, help="folder for the cases (replaced)")
    parser.add_argument("--check", type=Path, help="compare with a committed manifest.csv")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument(
        "--split", choices=("dev", "g2", "test", "all"), default="dev", help="sources to use"
    )
    parser.add_argument("--plugin", action="append", default=[], help="module adding sources")
    parser.add_argument("--import-path", action="append", default=[], help="folder of --plugin")
    args = parser.parse_args(argv)
    load_plugins(args.plugin, args.import_path)
    sources = tuple(s for s in all_sources() if args.split in ("all", s.split))
    if not sources:
        print(f"no sources in split {args.split} (a plugin missing?)", file=sys.stderr)
        return 2
    cases = build(sources, seed=args.seed)
    rows = manifest_rows(cases, args.seed)
    if args.check:
        committed = [{k: r[k] for k in GENERATED_FIELDS} for r in read_manifest(args.check)]
        if committed != rows:
            ids = {r["id"] for r in rows} ^ {r["id"] for r in committed}
            print(f"manifest differs from the generator ({len(ids)} ids differ)", file=sys.stderr)
            return 1
        print(f"manifest matches: {len(rows)} cases")
    if args.out:
        write(cases, args.out, args.seed)
        kinds = {k: sum(c.kind == k for c in cases) for k in ("mutant", "clean")}
        print(
            f"{len(cases)} cases in {args.out}: {kinds['mutant']} mutants, {kinds['clean']} clean"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
