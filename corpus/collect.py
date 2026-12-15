"""Draw a stratified random sample of instruction files from GitHub (corpus B, RQ1).

Code search gives at most 1,000 results a query, in "best match" order, so taking its first
results would be neither random nor reproducible. Instead:

1. **Count.** For each kind of file (``KINDS``) and size bucket (``EDGES``) the total count of
   code search is taken. GitHub calls these counts approximate.
2. **Allocate** the target over the strata in proportion to the counts (largest remainder).
3. **Draw.** For a stratum, a random size window is queried, sized so that it holds about 50
   files at the bucket's density; up to three random results of that window are taken.
   Repeated until the stratum is full or its draws run out.
4. **Fetch** each file's blob and its repository's metadata; identical contents (template
   copies) are kept once, and a repository gives at most one file of each kind.
5. **Split** by repository: a hash puts 30% of repositories in the development slice, the
   rest in the test slice (``VERI_PLANI.md`` §3), so one repository never sits in both.

Every query and its answer count go to ``queries.jsonl``; with the same seed and the same
GitHub index the draw is the same. The file list (``files.csv``) holds links and hashes, not
content; the contents go to ``raw/``, which git ignores.

    python -m corpus.collect --out data/corpus --target 1000 --seed 20261215
"""

import argparse
import collections
import csv
import hashlib
import json
import random
import shutil
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass, fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from corpus.github import GitHub, GitHubError

KINDS = {
    "claude_md": "filename:CLAUDE.md",
    "agents_md": "filename:AGENTS.md",
    "claude_rules": "path:.claude/rules extension:md",
}
# Code search's filename: also matches names that only contain the term ("09-claude.md",
# "managing-agents.md"); a result is kept only if its path is really of the kind.
WANTED: dict[str, Callable[[str], bool]] = {
    "claude_md": lambda path: path.rsplit("/", 1)[-1] == "CLAUDE.md",
    "agents_md": lambda path: path.rsplit("/", 1)[-1] == "AGENTS.md",
    "claude_rules": lambda path: "/.claude/rules/" in f"/{path}" and path.endswith(".md"),
}
# Bucket edges in bytes; code search indexes files up to 384 KB.
EDGES = (1, 500, 1000, 2000, 4000, 8000, 16000, 32000, 64000, 384000)
WINDOW_FILES = 50  # files a size window should hold at the bucket's density
PER_WINDOW = 3  # results taken from one window
DEV_SHARE = 3  # of 10: development slice


@dataclass(frozen=True)
class Stratum:
    kind: str
    low: int  # bytes, inclusive
    high: int  # bytes, inclusive
    count: int = 0

    @property
    def query(self) -> str:
        return f"{KINDS[self.kind]} size:{self.low}..{self.high}"


@dataclass
class File:
    id: str  # content sha256, first 16 hex
    kind: str
    repo: str
    path: str
    commit: str  # the commit code search indexed
    blob: str
    size: int
    stars: int
    created_at: str
    license: str
    archived: bool
    url: str
    split: str
    content_sha256: str


def strata() -> list[Stratum]:
    return [
        Stratum(kind, low, high - 1)
        for kind in KINDS
        for low, high in zip(EDGES, EDGES[1:], strict=False)
    ]


def allocate(counted: list[Stratum], target: int) -> dict[Stratum, int]:
    """``target`` over the strata in proportion to their counts, largest remainder first."""
    total = sum(s.count for s in counted)
    if total == 0:
        return {s: 0 for s in counted}
    exact = {s: target * s.count / total for s in counted}
    share = {s: int(v) for s, v in exact.items()}
    left = target - sum(share.values())
    for s in sorted(counted, key=lambda s: exact[s] - share[s], reverse=True)[:left]:
        share[s] += 1
    return share


def split_of(repo: str) -> str:
    digest = int(hashlib.sha256(repo.lower().encode()).hexdigest()[:8], 16)
    return "dev" if digest % 10 < DEV_SHARE else "test"


def commit_of(api_url: str) -> str:
    return parse_qs(urlsplit(api_url).query).get("ref", [""])[0]


class Collector:
    def __init__(
        self, gh: GitHub, out: Path, seed: int, log: Callable[[str], None] = print
    ) -> None:
        self.gh, self.out, self.rng, self.log = gh, out, random.Random(seed), log  # noqa: S311
        self.queries = (out / "queries.jsonl").open("a", encoding="utf-8")
        self.seen: set[tuple[str, str]] = set()  # (kind, repo)
        self.contents: set[str] = set()
        # stratum query -> reason -> results passed over, so the counts can be corrected
        self.passed_over: dict[str, collections.Counter[str]] = collections.defaultdict(
            collections.Counter
        )

    def _search(self, query: str, page: int = 1, per_page: int = 100) -> dict[str, Any]:
        result = self.gh.search_code(query, page=page, per_page=per_page)
        self.queries.write(
            json.dumps(
                {
                    "q": query,
                    "page": page,
                    "per_page": per_page,
                    "total": result.get("total_count"),
                    "incomplete": result.get("incomplete_results"),
                }
            )  # fmt: skip
            + "\n"
        )
        self.queries.flush()
        return result

    def count(self) -> list[Stratum]:
        out = []
        for s in strata():
            total = int(self._search(s.query, per_page=1).get("total_count", 0))
            out.append(Stratum(s.kind, s.low, s.high, total))
            self.log(f"count {s.query}: {total}")
        return out

    def draw(self, stratum: Stratum, want: int, max_windows: int | None = None) -> list[dict]:
        """Up to ``want`` search items of the stratum, from random size windows."""
        picked: list[dict] = []
        width = stratum.high - stratum.low + 1
        density = stratum.count / width
        window = max(1, min(width, round(WINDOW_FILES / density) if density else width))
        windows = max_windows or want * 4
        for _ in range(windows):
            if len(picked) >= want:
                break
            low = self.rng.randint(stratum.low, max(stratum.low, stratum.high - window + 1))
            query = f"{KINDS[stratum.kind]} size:{low}..{low + window - 1}"
            first = self._search(query)
            total = min(int(first.get("total_count", 0)), 1000)
            if total == 0:
                continue
            for index in self.rng.sample(range(total), min(PER_WINDOW, total)):
                page, at = divmod(index, 100)
                items = first["items"] if page == 0 else self._search(query, page + 1)["items"]
                if at >= len(items):
                    continue
                item = items[at]
                key = (stratum.kind, item["repository"]["full_name"])
                tally = self.passed_over[stratum.query]
                tally["looked_at"] += 1
                if not WANTED[stratum.kind](item["path"]):
                    tally["other_file_name"] += 1
                    continue
                if key in self.seen or item["repository"].get("fork"):
                    tally["repository_already_in_sample"] += 1
                    continue
                self.seen.add(key)
                picked.append(
                    item | {"_kind": stratum.kind, "_query": query, "_query_stratum": stratum.query}
                )
                if len(picked) >= want:
                    break
        return picked

    def fetch(self, item: dict) -> File | None:
        repo = item["repository"]["full_name"]
        try:
            content = self.gh.blob(repo, item["sha"])
            meta = self.gh.repo(repo)
        except GitHubError as exc:
            self.log(f"skip {repo}/{item['path']}: {str(exc)[:200]}")
            self.passed_over[item["_query_stratum"]]["not_fetched"] += 1
            return None
        digest = hashlib.sha256(content).hexdigest()
        if digest in self.contents:
            self.passed_over[item["_query_stratum"]]["same_content"] += 1
            return None  # a template copy of a file already in the sample
        self.contents.add(digest)
        raw = self.out / "raw" / f"{digest[:16]}.md"
        raw.parent.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(content)
        commit = commit_of(item["url"])
        return File(
            id=digest[:16],
            kind=item["_kind"],
            repo=repo,
            path=item["path"],
            commit=commit,
            blob=item["sha"],
            size=len(content),
            stars=int(meta.get("stargazers_count", 0)),
            created_at=str(meta.get("created_at", "")),
            license=str((meta.get("license") or {}).get("spdx_id") or ""),
            archived=bool(meta.get("archived", False)),
            url=f"https://github.com/{repo}/blob/{commit}/{item['path']}",
            split=split_of(repo),
            content_sha256=digest,
        )


def write_files(path: Path, files: list[File]) -> None:
    with path.open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=[f.name for f in fields(File)])
        writer.writeheader()
        for f in sorted(files, key=lambda f: (f.kind, f.id)):
            writer.writerow(asdict(f))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=Path("data/corpus"))
    parser.add_argument("--target", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=20261215)
    args = parser.parse_args(argv)
    if shutil.which("gh") is None:
        print(
            "gh (GitHub CLI) was not found. Install it and log in: sudo apt install gh, "
            "then gh auth login",
            file=sys.stderr,
        )
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    gh = GitHub()
    collector = Collector(gh, args.out, args.seed, log=lambda m: print(m, file=sys.stderr))
    counted = collector.count()
    shares = allocate(counted, args.target)
    (args.out / "strata.json").write_text(
        json.dumps(
            {
                "counted_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "seed": args.seed,
                "target": args.target,
                "strata": [asdict(s) | {"query": s.query, "sample": shares[s]} for s in counted],
            },
            indent=2,
        )
        + "\n"
    )
    files: list[File] = []
    for stratum, want in shares.items():
        if want == 0:
            continue
        for item in collector.draw(stratum, want):
            if (file := collector.fetch(item)) is not None:
                files.append(file)
        print(f"{stratum.query}: {want} wanted, {len(files)} files so far", file=sys.stderr)
        write_files(args.out / "files.csv", files)  # after each stratum, so a stop loses little
        (args.out / "passed_over.json").write_text(
            json.dumps(collector.passed_over, indent=2, sort_keys=True) + "\n"
        )
    print(f"{len(files)} files, {gh.requests} API requests", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
