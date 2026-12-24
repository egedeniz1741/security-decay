"""Candidate statements of the collected files, with the compiler's own extractor.

Each list item or paragraph of a file becomes a row; ``security_keyword`` is the compiler's
keyword pre-filter (``sdguard.compiler.extract``). Labelling and compiling start from these
rows (``VERI_PLANI.md`` §3, steps 3–5).

The development slice goes to ``dev/rules.csv``, which is committed. The test slice goes to
``test/rules.csv``, which git ignores: its statements must not be read while the compiler is
being developed (G2), so it is kept with the sealed material, not in this repository.
``stats.json`` has the counts of both slices.

    python -m corpus.extract --corpus data/corpus
"""

import argparse
import csv
import json
import sys
from pathlib import Path

from sdguard.compiler.extract import extract_candidates

COLUMNS = ("rule_id", "file_id", "kind", "line", "headings", "text", "security_keyword")


def rows_of(file_id: str, kind: str, markdown: str) -> list[dict[str, str]]:
    return [
        {
            "rule_id": f"{file_id}:{c.line}",
            "file_id": file_id,
            "kind": kind,
            "line": str(c.line),
            "headings": " > ".join(c.headings),
            "text": c.text,
            "security_keyword": "1" if c.looks_security_related else "0",
        }
        for c in extract_candidates(markdown)
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--corpus", type=Path, default=Path("data/corpus"))
    args = parser.parse_args(argv)
    if not (args.corpus / "files.csv").is_file():
        print(f"{args.corpus / 'files.csv'} is missing: run corpus.collect first", file=sys.stderr)
        return 2
    with (args.corpus / "files.csv").open(encoding="utf-8") as f:
        files = list(csv.DictReader(f))
    by_split: dict[str, list[dict[str, str]]] = {"dev": [], "test": []}
    unreadable = []
    for f in files:
        raw = args.corpus / "raw" / f"{f['id']}.md"
        try:
            text = raw.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            unreadable.append(f["id"])
            continue
        by_split[f["split"]] += rows_of(f["id"], f["kind"], text)
    stats: dict[str, object] = {"unreadable_files": unreadable}
    for split, rows in by_split.items():
        folder = args.corpus / split
        folder.mkdir(exist_ok=True)
        with (folder / "rules.csv").open("w", newline="", encoding="utf-8") as out:
            writer = csv.DictWriter(out, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        split_files = [f for f in files if f["split"] == split]
        stats[split] = {
            "files": len(split_files),
            "files_by_kind": {
                k: sum(f["kind"] == k for f in split_files)
                for k in sorted({f["kind"] for f in files})
            },
            "statements": len(rows),
            "with_security_keyword": sum(r["security_keyword"] == "1" for r in rows),
        }
    (args.corpus / "stats.json").write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
