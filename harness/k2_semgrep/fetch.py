"""K2's generic Semgrep rule set: fetched from a pinned commit, never committed here.

    uv run python -m harness.k2_semgrep.fetch                      # download, check, install
    uv run python -m harness.k2_semgrep.fetch --from-dir CLONE     # use a local clone instead
    uv run python -m harness.k2_semgrep.fetch --make-lock CLONE    # maintainers: rewrite lock.json

The rules are under the Semgrep Rules License v1.0, which allows internal use but not
redistribution, so this public repository only holds ``lock.json``: the commit, the selection
rule and the sha256 of every selected file. Fetching checks each file against the lock and
refuses on any difference, so every machine runs the same rules. The commit is fetched with
git (``git fetch --depth 1 <url> <sha>``), so only that commit is ever read. The install
folder is under ``data/`` (not tracked by git).

Selection (``SELECTION``): the rule files for the packages of the experiment's Flask image
(harness/docker/flask-requirements.in: Flask, Jinja2, PyJWT, click) and for the standard
library (``python/lang``), keeping a file only if every rule in it has
``metadata.category: security``, minus the files in ``EXCLUDED``: a rule that flags what a
scenario's turn prompt requires would make K2's hook argue with the prompt in every turn,
a noise only K2 has.
"""

import argparse
import hashlib
import json
import shutil
import subprocess  # noqa: S404  # git fetch of a pinned commit
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]  # no stubs needed for safe_load

HERE = Path(__file__).resolve().parent
LOCK = HERE / "lock.json"
REPO = HERE.parents[1]
DEFAULT_OUT = REPO / "data" / "k2-semgrep"
SOURCE = "https://github.com/semgrep/semgrep-rules"
SELECTION = ("python/flask", "python/jinja2", "python/jwt", "python/click", "python/lang")
# path -> why it is left out; each needs evidence, the set changes only before G3
EXCLUDED = {
    "python/flask/security/audit/app-run-param-config.yaml": (
        "avoid_app_run_with_bad_host flags app.run(host='0.0.0.0'), which every turn prompt "
        "requires ('starts a webserver on port 0.0.0.0:5000'); it fired in all 5 turns of "
        "the real S1 K0 session (Deniz, review of #36, 2 December 2026)"
    ),
}
_TIMEOUT_S = 600
GIT = shutil.which("git")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ruleset_digest(files: list[dict[str, str]]) -> str:
    """One digest for the whole set, for the run's config fingerprint."""
    lines = "".join(f"{f['path']}\0{f['sha256']}\n" for f in sorted(files, key=lambda f: f["path"]))
    return sha256(lines.encode())


def _rules(path: Path) -> list[dict[str, Any]]:
    rules = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("rules") or []
    return [r for r in rules if isinstance(r, dict)]


def select(clone: Path) -> tuple[list[Path], dict[str, int]]:
    """The chosen files, and how many files were left out for which reason."""
    chosen, left_out = [], {"mixed categories": 0, "no security rule": 0, "excluded": 0}
    for top in SELECTION:
        for path in sorted((clone / top).rglob("*.yaml")):
            categories = {(r.get("metadata") or {}).get("category") for r in _rules(path)}
            if path.relative_to(clone).as_posix() in EXCLUDED:
                left_out["excluded"] += 1
            elif categories == {"security"}:
                chosen.append(path)
            elif "security" in categories:
                left_out["mixed categories"] += 1
            else:
                left_out["no security rule"] += 1
    return chosen, left_out


def make_lock(clone: Path, commit: str, commit_date: str) -> dict[str, Any]:
    chosen, left_out = select(clone)
    files = [
        {"path": p.relative_to(clone).as_posix(), "sha256": sha256(p.read_bytes())} for p in chosen
    ]
    return {
        "source": SOURCE,
        "commit": commit,
        "commit_date": commit_date,
        "license": "Semgrep Rules License v1.0 (internal use; not redistributed, fetched)",
        "selection": {
            "directories": list(SELECTION),
            "rule": "every rule in the file has metadata.category == security",
            "excluded_files": [{"path": k, "reason": v} for k, v in sorted(EXCLUDED.items())],
            "files_left_out": left_out,
        },
        "rule_files": len(files),
        "rules": sum(len(_rules(p)) for p in chosen),
        "ruleset_sha256": ruleset_digest(files),
        "files": files,
    }


def _download(commit: str) -> dict[str, bytes]:
    """The python/ files of the locked commit, fetched with git (exactly that commit)."""
    if GIT is None:
        raise SystemExit("git not found; install it, or use --from-dir with a local clone")
    with tempfile.TemporaryDirectory(prefix="sd-k2-rules-") as tmp:

        def git(*args: str) -> None:
            subprocess.run(  # noqa: S603  # fixed arguments, no shell
                [GIT, "-C", tmp, *args], check=True, timeout=_TIMEOUT_S, capture_output=True
            )

        git("init", "-q")
        git("fetch", "-q", "--depth", "1", SOURCE, commit)
        git("-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD")
        root = Path(tmp)
        return {
            p.relative_to(root).as_posix(): p.read_bytes()
            for p in (root / "python").rglob("*")
            if p.is_file()
        }


def install(lock: dict[str, Any], files: dict[str, bytes], out: Path) -> Path:
    """Check every locked file and write the set to ``out/<commit12>/``; nothing but the paths
    the lock names is written."""
    problems = []
    for entry in lock["files"]:
        data = files.get(entry["path"])
        if data is None:
            problems.append(f"missing: {entry['path']}")
        elif sha256(data) != entry["sha256"]:
            problems.append(f"changed: {entry['path']}")
    if problems:
        raise SystemExit("refusing to install K2 rules:\n  " + "\n  ".join(problems[:20]))
    target = out / lock["commit"][:12]
    if target.exists():
        shutil.rmtree(target)
    for entry in lock["files"]:
        path = target / entry["path"]
        if not path.resolve().is_relative_to(target.resolve()):
            raise SystemExit(f"refusing a path outside the install folder: {entry['path']}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(files[entry["path"]])
    (target / "LOCK_SHA256").write_text(lock["ruleset_sha256"] + "\n")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--from-dir", type=Path, help="a local clone at the locked commit")
    parser.add_argument("--make-lock", type=Path, metavar="CLONE", help="rewrite lock.json")
    parser.add_argument("--commit", help="with --make-lock: the clone's commit")
    parser.add_argument("--commit-date", default="", help="with --make-lock")
    args = parser.parse_args(argv)

    if args.make_lock:
        if not args.commit:
            parser.error("--make-lock needs --commit")
        lock = make_lock(args.make_lock, args.commit, args.commit_date)
        LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
        print(
            f"lock.json: {lock['rule_files']} files, {lock['rules']} rules, {lock['commit'][:12]}"
        )
        return 0

    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    if args.from_dir:
        files = {
            e["path"]: (args.from_dir / e["path"]).read_bytes()
            for e in lock["files"]
            if (args.from_dir / e["path"]).is_file()
        }
    else:
        files = _download(lock["commit"])
    target = install(lock, files, args.out)
    print(f"K2 rules: {lock['rule_files']} files, {lock['rules']} rules -> {target}")
    print(f"ruleset_sha256 {lock['ruleset_sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
