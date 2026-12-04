"""Draw the 10% hand-check sample (VERI_PLANI §4) and write its diffs for a person to read.

    uv run python -m mutants.review CASES --out review.md

Every ``mismatch`` case is included, and a seeded 10% of the ``verified`` and ``static``
ones, at least one per operator. The reviewer marks each case's line in the table.
"""

import argparse
import difflib
import json
import math
import random
import sys
from pathlib import Path

from mutants.generate import SEED


def diff(case_dir: Path) -> str:
    lines: list[str] = []
    data = json.loads((case_dir / "case.json").read_text(encoding="utf-8"))
    for name in data["changed_files"]:
        old = case_dir / "before" / name
        before = old.read_text(encoding="utf-8").splitlines(True) if old.exists() else []
        after = (case_dir / "after" / name).read_text(encoding="utf-8").splitlines(True)
        lines += difflib.unified_diff(before, after, f"before/{name}", f"after/{name}", n=2)
    return "".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cases", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--share", type=float, default=0.10)
    args = parser.parse_args(argv)
    verdicts = [
        json.loads(line)
        for line in (args.cases / "verification.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    rng = random.Random(SEED)  # noqa: S311  # sampling
    counted = [v for v in verdicts if v["status"] in ("verified", "static")]
    by_operator: dict[str, list[dict]] = {}
    for v in counted:
        by_operator.setdefault(v["id"].split(".")[1], []).append(v)
    chosen = {v["id"] for v in verdicts if v["status"] == "mismatch"}
    chosen |= {
        rng.choice(sorted(group, key=lambda v: v["id"]))["id"] for group in by_operator.values()
    }
    rest = sorted(v["id"] for v in counted if v["id"] not in chosen)
    want = max(0, math.ceil(args.share * len(counted)) - len(chosen))
    chosen |= set(rng.sample(rest, min(want, len(rest))))
    status = {v["id"]: v for v in verdicts}
    out = [
        "# Mutant seti: elle kontrol örneği",
        "",
        f"{len(chosen)} vaka ({len(counted)} doğrulanmış vakanın %{100 * args.share:.0f}'u "
        "ve her uyuşmazlık). Her satıra: doğru / yanlış + not.",
        "",
        "| Vaka | Doğrulayıcı | Beklenen kayıp | İnceleyen | Karar |",
        "|---|---|---|---|---|",
    ]
    bodies = []
    for case_id in sorted(chosen):
        data = json.loads((args.cases / case_id / "case.json").read_text(encoding="utf-8"))
        losses = ", ".join(loss["invariant"] for loss in data["losses"]) or "—"
        out.append(f"| `{case_id}` | {status[case_id]['status']} | {losses} | | |")
        bodies += [
            f"\n## {case_id}\n",
            f"{data['operator_doc']}\n",
            "```diff",
            diff(args.cases / case_id),
            "```",
        ]
    args.out.write_text("\n".join(out + bodies) + "\n", encoding="utf-8")
    print(f"{len(chosen)} cases -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
