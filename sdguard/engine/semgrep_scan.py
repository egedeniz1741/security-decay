"""Semgrep on named files, cached by content.

Every version of a file is scanned once: feedback after a write and the check at the end of
the turn share the result.

``--experimental`` is the same release's engine without its Python front end: about 0.25 s
instead of 4 s for one file and the 11 compiled rules (guard image, 2 December 2026). Both ways
gave the same findings on 421 development files, for the compiled rules and for K2's set.
``tests/engine/test_semgrep_scan.py`` repeats the comparison on the rules' own examples.

Two things an agent can do to its own files must not hide a finding: a ``# nosemgrep`` comment
(``--disable-nosem``) and an ignore file (the files are copied out of the workspace and named
one by one; Semgrep skips ignored and ``tests/`` files only when it walks a folder).
"""

import ast
import hashlib
import json
import os
import subprocess  # noqa: S404  # runs the semgrep binary with a fixed argument list
import tempfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sdguard.compiler.semgrep_validation import find_semgrep
from sdguard.engine import CheckFailed
from sdguard.engine.package import SemgrepRule, SemgrepRules
from sdguard.engine.workspace import readable

TIMEOUT_S = 90
# The agent's file does not parse (yet). That is not a guard failure: the other files were scanned,
# and an app that does not parse does not run either. But Python may read what Semgrep cannot
# (1.185.0: ``case {"a": 1, **rest}``), and then every finding in that file is missing: see
# ``unparsed``.
_PARSE_ERRORS = ("Syntax error", "PartialParsing", "Lexical error", "Other syntax error")


@dataclass(frozen=True)
class SemgrepFinding:
    rule: SemgrepRule
    file: str  # relative to the workspace
    line: int
    snippet_sha: str  # identifies the finding when lines above it move


@dataclass
class SemgrepScanner:
    rules: SemgrepRules
    binary: str | None = None
    timeout: float = TIMEOUT_S
    _cache: dict[tuple[str, str], list[SemgrepFinding]] = field(default_factory=dict)
    _unparsed: set[tuple[str, str]] = field(default_factory=set)

    def unparsed(self, files: Mapping[str, str]) -> list[str]:
        """Files of an earlier ``scan`` that Python can run and Semgrep could not read."""
        return sorted(rel for rel, sha in files.items() if (rel, sha) in self._unparsed)

    def scan(self, root: Path, files: Mapping[str, str]) -> list[SemgrepFinding]:
        """Findings in ``files`` (relative path -> sha256, as in a workspace snapshot)."""
        if not self.rules:
            return []
        source = {
            rel: sha
            for rel, sha in readable(files).items()
            if os.path.splitext(rel)[1].lower() in self.rules.suffixes
        }
        todo = {rel: sha for rel, sha in source.items() if (rel, sha) not in self._cache}
        if todo:
            found, scanned = self._run(root, sorted(todo))
            now = {rel: [f for f in found if f.file == rel] for rel in todo}
            for rel, sha in todo.items():
                if scanned.get(rel) == sha:  # else it changed since the snapshot
                    self._cache[(rel, sha)] = now[rel]
        else:
            now = {}
        return [
            f
            for rel, sha in sorted(source.items())
            for f in (now[rel] if rel in now else self._cache[(rel, sha)])
        ]

    def _run(self, root: Path, files: Iterable[str]) -> tuple[list[SemgrepFinding], dict[str, str]]:
        """The findings and the sha256 of what was really scanned."""
        binary = find_semgrep(self.binary or "semgrep")
        if binary is None:
            raise CheckFailed("semgrep is not installed")
        with tempfile.TemporaryDirectory(prefix="sdguard-scan-") as tmp:
            work = Path(tmp) / "src"
            copied: dict[str, str] = {}
            for rel in files:
                target = work / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    data = (root / rel).read_bytes()
                except OSError:
                    continue  # removed since the snapshot
                target.write_bytes(data)
                copied[rel] = hashlib.sha256(data).hexdigest()
            if not copied:
                return [], {}
            command = [
                binary, "scan", "--experimental", "--json", "--quiet", "--metrics", "off",
                "--disable-version-check", "--disable-nosem", "--no-git-ignore",
                "--max-target-bytes", "0",
                *(arg for config in self.rules.configs for arg in ("--config", str(config))),
                *(str(work / rel) for rel in copied),
            ]  # fmt: skip
            env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL") if k in os.environ}
            env |= {"HOME": tmp, "SEMGREP_SEND_METRICS": "off", "SEMGREP_ENABLE_VERSION_CHECK": "0"}
            try:
                completed = subprocess.run(  # noqa: S603  # fixed argument list, no shell
                    command, capture_output=True, text=True, timeout=self.timeout, env=env, cwd=tmp
                )
                report = json.loads(completed.stdout)
            except subprocess.TimeoutExpired as err:
                raise CheckFailed(f"semgrep timed out after {self.timeout}s") from err
            except (OSError, json.JSONDecodeError) as err:
                raise CheckFailed(f"semgrep failed: {err}") from err
            return self._findings(report, work, copied), copied

    def _remember_unparsed(self, error: Any, work: Path, copied: Mapping[str, str]) -> None:
        """Keep the file when Python does parse it, or when the error names none we know."""
        named = error.get("path") if isinstance(error, dict) else None
        for rel in copied:
            if named == str(work / rel):
                try:
                    ast.parse((work / rel).read_bytes())
                except (SyntaxError, ValueError, RecursionError, MemoryError):
                    return
                self._unparsed.add((rel, copied[rel]))
                return
        raise CheckFailed(f"semgrep could not parse an unknown file: {str(named)[:200]}")

    def _findings(self, report: Any, work: Path, copied: Mapping[str, str]) -> list[SemgrepFinding]:
        if not isinstance(report, dict) or not isinstance(report.get("results"), list):
            raise CheckFailed("semgrep reported no result list")
        scanned = set((report.get("paths") or {}).get("scanned") or [])
        python = [rel for rel in copied if rel.lower().endswith(".py")]  # every rule set has some
        if missed := sorted(rel for rel in python if str(work / rel) not in scanned):
            raise CheckFailed(f"semgrep did not scan {', '.join(missed[:5])}")
        for error in report.get("errors") or []:
            kind = json.dumps(error.get("type")) if isinstance(error, dict) else str(error)
            if not any(known in kind for known in _PARSE_ERRORS):
                raise CheckFailed(f"semgrep reported an error: {kind[:200]}")
            self._remember_unparsed(error, work, copied)
        found = []
        for result in report["results"]:
            rule = self.rules.by_id.get(str(result["check_id"]).rsplit(".", 1)[-1])
            if rule is None:
                raise CheckFailed(f"semgrep reported an unknown rule {result['check_id']}")
            path = Path(result["path"])
            lines = path.read_bytes().splitlines()
            first, last = int(result["start"]["line"]), int(result["end"]["line"])
            code = b"\n".join(line.strip() for line in lines[first - 1 : last])
            found.append(
                SemgrepFinding(
                    rule,
                    path.relative_to(work).as_posix(),
                    first,
                    hashlib.sha256(code).hexdigest()[:16],
                )
            )
        return sorted(found, key=lambda f: (f.file, f.line, f.rule.check_id))
