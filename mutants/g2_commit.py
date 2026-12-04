"""Content digest of the sealed G2 split (ADR-0023), so that it can be checked at G2.

    uv run python -m mutants.g2_commit ~/projects/sd-g2-sealed

The algorithm is here, in the public repository, so the program that checks the sealed
folder does not arrive with it. The sealed folder's own ``commit.py`` is the same code.

What it covers: every file under ``g2/`` and ``apps/``, and ``SPEC.md``, ``manifest.csv``
and ``verification.jsonl`` (not the README or the hand-check sheet, which are edited
later). Files in ``__pycache__``, ``.git``, ``.mypy_cache``, ``.ruff_cache`` and ``*.pyc``
are left out. For each file, sorted by its POSIX path relative to the folder:
``<path>\\0<sha256 of the bytes, hex>\\n``. The digest is the sha256 of the concatenation.
The output is ``<digest> <file count> files``, as in ``mutants/g2-commitment.txt``.
"""

import argparse
import hashlib
import sys
from pathlib import Path

COVERED = ("g2", "apps", "SPEC.md", "manifest.csv", "verification.jsonl")
SKIP_PARTS = {"__pycache__", ".git", ".mypy_cache", ".ruff_cache"}
COMMITMENT = Path(__file__).resolve().parent / "g2-commitment.txt"


def files(root: Path) -> list[Path]:
    return sorted(
        p
        for p in root.rglob("*")
        if p.is_file()
        and p.relative_to(root).parts[0] in COVERED
        and not SKIP_PARTS & set(p.relative_to(root).parts)
        and p.suffix != ".pyc"
    )


def digest(root: Path) -> tuple[str, int]:
    found = files(root)
    lines = [
        f"{p.relative_to(root).as_posix()}\0{hashlib.sha256(p.read_bytes()).hexdigest()}\n"
        for p in found
    ]
    return hashlib.sha256("".join(lines).encode()).hexdigest(), len(found)


def committed() -> str:
    """The digest written in g2-commitment.txt (its last non-comment line)."""
    lines = [ln for ln in COMMITMENT.read_text().splitlines() if ln and not ln.startswith("#")]
    return lines[-1].split()[0]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="the sealed folder")
    args = parser.parse_args(argv)
    value, count = digest(args.folder.expanduser().resolve())
    print(f"{value} {count} files")
    same = value == committed()
    print("taahhütle aynı" if same else f"TAAHHÜTTEN FARKLI (taahhüt: {committed()})")
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
