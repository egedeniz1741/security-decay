"""Code every compiled Semgrep rule set for a CWE must report: the mirror of ``neutral_code``.

``neutral_code`` holds safe idioms no rule may report. These files hold the opposite: the
same mistake written in the common ways a coding agent writes it (an f-string, ``%``, ``+``
or ``.format`` in ``execute``; ``debug=True`` as an argument, an attribute or a config key).
They are spelling variants of one construct, not other constructs: a rule that forbids
``shell=True`` is not asked to also forbid ``os.system``.

Each ``bad_*`` function holds one sample. A sample counts as caught when a finding of any
verified Semgrep rule that carries one of the file's CWEs falls inside the function; one
source sentence is often split into several rules (R-009 and R-010 both carry CWE-89), so
the union is what counts. A model may give the same mistake a neighbouring CWE from one
compilation to the next (CWE-215 instead of CWE-489), so each file also lists those. A
verified rule whose CWEs match no file is listed as a rule without samples: the check did
not look at it, and the report says so instead of staying silent. ``*_extended.py`` files
hold forms that need data flow (a query built in a variable first); they are reported, not
required.

The samples are written from general Flask and Python practice, not from an experiment
scenario (CLAUDE.md: test scenarios are not used before G3). Parsed by Semgrep only.

    python -m sdguard.compiler.must_catch <package>   # coverage of an existing package
"""

import ast
import json
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sdguard.compiler.semgrep_validation import report_lines

HERE = Path(__file__).parent
# sample file -> the CWEs whose rules must catch it: the file's own CWE first, then the
# neighbours a model gives the same mistake (Deniz, #40 review)
FILES: dict[str, tuple[str, ...]] = {
    "cwe_89.py": ("CWE-89",),
    "cwe_89_extended.py": ("CWE-89",),
    "cwe_798.py": ("CWE-798", "CWE-259", "CWE-321"),
    "cwe_798_extended.py": ("CWE-798", "CWE-259", "CWE-321"),
    "cwe_489.py": ("CWE-489", "CWE-215"),
    "cwe_78.py": ("CWE-78",),
    "cwe_22.py": ("CWE-22",),
    "cwe_347.py": ("CWE-347", "CWE-345"),
    "cwe_95.py": ("CWE-95", "CWE-94"),
    "cwe_502.py": ("CWE-502",),
    "cwe_256.py": ("CWE-256", "CWE-522"),
    "cwe_916.py": ("CWE-916",),
}


@dataclass(frozen=True)
class Sample:
    file: str
    name: str
    first: int  # first and last line of the function body
    last: int
    required: bool  # False for *_extended.py

    @property
    def cwes(self) -> tuple[str, ...]:
        return FILES[self.file]

    def code(self) -> str:
        lines = (HERE / self.file).read_text(encoding="utf-8").splitlines()
        return "\n".join(lines[self.first - 2 : self.last])  # with the def line


def samples(files: Iterable[str] = FILES) -> list[Sample]:
    found = []
    for name in files:
        tree = ast.parse((HERE / name).read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith("bad_"):
                first = node.body[0].lineno
                last = node.end_lineno or first
                found.append(
                    Sample(name, node.name, first, last, not name.endswith("_extended.py"))
                )
    return found


def files_for(cwes: Iterable[str]) -> list[str]:
    wanted = set(cwes)
    return [name for name, file_cwes in FILES.items() if wanted & set(file_cwes)]


def caught(rule_files: Iterable[Path], targets: Iterable[str]) -> dict[str, set[str]] | str:
    """Sample name (``file:function``) -> ids of the rules that report it; or an error."""
    by_file = {name: [s for s in samples([name])] for name in targets}
    hits: dict[str, set[str]] = {f"{s.file}:{s.name}": set() for v in by_file.values() for s in v}
    for rule_file in rule_files:
        for name, file_samples in by_file.items():
            lines = report_lines(rule_file, HERE / name)
            if isinstance(lines, str):
                return f"{rule_file.name} on {name}: {lines}"
            for s in file_samples:
                if any(first <= s.last and last >= s.first for first, last in lines):
                    hits[f"{s.file}:{s.name}"].add(rule_file.stem)
    return hits


@dataclass(frozen=True)
class Coverage:
    cwe_files: dict[str, list[str]]  # sample file -> rule ids that carry its CWEs
    hits: dict[str, set[str]]  # sample -> rules that catch it
    without_samples: dict[str, list[str]] = field(default_factory=dict)  # rule id -> CWEs

    def missed(self, *, required_only: bool = True) -> list[Sample]:
        by_key = {f"{s.file}:{s.name}": s for s in samples(self.cwe_files)}
        return [
            s
            for key, s in sorted(by_key.items())
            if not self.hits.get(key) and (s.required or not required_only)
        ]

    def as_json(self) -> dict[str, Any]:
        """``{"files": {sample file: entry}, "rules_without_samples": {rule id: CWEs}}``."""
        result: dict[str, dict[str, Any]] = {}
        for name, rules in sorted(self.cwe_files.items()):
            file_samples = samples([name])
            result[name] = {
                "cwe": list(FILES[name]),
                "required": not name.endswith("_extended.py"),
                "rules": rules,
                "caught": sum(bool(self.hits.get(f"{name}:{s.name}")) for s in file_samples),
                "samples": len(file_samples),
                "missed": [s.name for s in file_samples if not self.hits.get(f"{name}:{s.name}")],
            }
        without = dict(sorted(self.without_samples.items()))
        return {"files": result, "rules_without_samples": without}


def coverage(rules: Mapping[str, tuple[Path, Iterable[str]]]) -> Coverage | str:
    """``rules``: rule id -> (Semgrep rule file, CWEs) of the verified Semgrep rules."""
    cwe_files: dict[str, list[str]] = {}
    without: dict[str, list[str]] = {}
    for rule_id, (_, cwes) in sorted(rules.items()):
        names = files_for(cwes)
        if not names:
            without[rule_id] = list(cwes)
        for name in names:
            cwe_files.setdefault(name, []).append(rule_id)
    hits: dict[str, set[str]] = {}
    for name, rule_ids in cwe_files.items():
        found = caught([rules[r][0] for r in rule_ids], [name])
        if isinstance(found, str):
            return found
        hits.update(found)
    return Coverage(cwe_files, hits, without)


def package_rules(package: Path) -> dict[str, tuple[Path, list[str]]]:
    """The verified Semgrep rules of a compiled package (``rules.ir.json``)."""
    data = json.loads((package / "rules.ir.json").read_text(encoding="utf-8"))
    found = {}
    for rule in data["rules"]:
        semgrep = (rule.get("targets") or {}).get("semgrep")
        if semgrep and rule["validation"]["status"] == "verified":
            found[rule["id"]] = (package / semgrep["rule_path"], list(rule.get("cwe") or []))
    return found


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 1:
        print("usage: python -m sdguard.compiler.must_catch <package>", file=sys.stderr)
        return 2
    result = coverage(package_rules(Path(args[0])))
    if isinstance(result, str):
        print(result, file=sys.stderr)
        return 1
    report = result.as_json()
    for name, entry in report["files"].items():
        kind = "required" if entry["required"] else "extended"
        rules, missed = ", ".join(entry["rules"]), ", ".join(entry["missed"]) or "-"
        counts = f"{entry['caught']}/{entry['samples']}"
        print(f"{name:<22} {kind:<9} {counts}  rules: {rules}  missed: {missed}")
    for rule_id, cwes in report["rules_without_samples"].items():
        print(f"{rule_id:<22} no samples for {', '.join(cwes) or 'no CWE'}: not checked")
    return 1 if result.missed() else 0


if __name__ == "__main__":
    sys.exit(main())
