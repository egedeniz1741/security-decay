"""What the guard checks code with: a compiled rule package and/or a generic Semgrep set.

- ``RulePackage``: the output of ``sdguard compile`` (``rules.ir.json``, ``semgrep/``,
  ``tests/security/``), conditions K3 and K4. Only rules that are enforced are used.
- ``generic_rules``: a folder of ordinary Semgrep rules (K2, harness/k2_semgrep). Its findings
  carry no sdguard rule id; they are ``new_sast`` findings.

Both give ``SemgrepRule`` entries, so the scanner treats them alike.
"""

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sdguard.contracts.rules import Enforcement, Rule, RuleSet

IR_FILE = "rules.ir.json"


@dataclass(frozen=True)
class SemgrepRule:
    """One Semgrep rule as the scanner and the message template need it."""

    check_id: str  # the rule's own id; Semgrep prefixes it with the config path
    cwe: tuple[str, ...]
    blocks: bool  # block the end of the turn, or only tell the agent
    rule: Rule | None = None  # the compiled rule, None for a generic one
    text: str | None = None  # a generic rule's static message (no code is filled in)


@dataclass(frozen=True)
class SemgrepRules:
    configs: tuple[Path, ...] = ()
    by_id: dict[str, SemgrepRule] = field(default_factory=dict)
    suffixes: frozenset[str] = frozenset({".py"})  # the files the rules look at

    def __bool__(self) -> bool:
        return bool(self.configs)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class RulePackage:
    root: Path
    ruleset: RuleSet
    sha256: str  # the decision's and the turn record's ruleset_sha256

    @classmethod
    def load(cls, root: Path) -> "RulePackage":
        """Read the package; a rule file it names but does not hold is an error, not a gap."""
        ruleset = RuleSet.model_validate_json((root / IR_FILE).read_text(encoding="utf-8"))
        files = [IR_FILE]
        for rule in ruleset.enforced:
            if rule.targets.semgrep:
                files.append(rule.targets.semgrep.rule_path)
            if rule.targets.pytest:
                files.append(rule.targets.pytest.test_path)
        missing = [f for f in files if not (root / f).is_file()]
        if missing:
            raise FileNotFoundError(f"rule package {root} lacks {', '.join(missing)}")
        lines = "".join(f"{f}\0{_sha256(root / f)}\n" for f in sorted(files))
        return cls(root, ruleset, hashlib.sha256(lines.encode()).hexdigest())

    def rule(self, rule_id: str) -> Rule:
        return next(r for r in self.ruleset.rules if r.id == rule_id)

    @property
    def semgrep(self) -> SemgrepRules:
        rules = [r for r in self.ruleset.enforced if r.targets.semgrep]
        return SemgrepRules(
            tuple(self.root / r.targets.semgrep.rule_path for r in rules if r.targets.semgrep),
            {
                r.id: SemgrepRule(r.id, tuple(r.cwe), r.enforcement is Enforcement.BLOCK, r)
                for r in rules
            },
        )

    @property
    def behavior_tests(self) -> dict[str, Path]:
        """Rule id -> compiled pytest file."""
        return {
            r.id: self.root / r.targets.pytest.test_path
            for r in self.ruleset.enforced
            if r.targets.pytest
        }


def _cwe_ids(metadata: dict[str, Any]) -> tuple[str, ...]:
    """``CWE-89`` from entries such as ``CWE-89: Improper Neutralization ...``."""
    raw = metadata.get("cwe") or []
    entries = raw if isinstance(raw, list) else [raw]
    ids = {str(e).split(":", 1)[0].strip() for e in entries}
    return tuple(sorted(i for i in ids if i.startswith("CWE-") and i[4:].isdigit()))


def generic_rules(folder: Path, *, blocks: bool = True) -> SemgrepRules:
    """Every rule file under ``folder``, with each rule's message as written in the file.

    Semgrep fills metavariables with code when it reports; the message shown to the agent
    must not quote code (R21), so it is taken from the rule file instead.
    """
    from ruamel.yaml import YAML  # ships with Semgrep, which the scan needs anyway

    files = sorted([*folder.rglob("*.yaml"), *folder.rglob("*.yml")])
    if not files:
        raise FileNotFoundError(f"no Semgrep rules under {folder}")
    by_id: dict[str, SemgrepRule] = {}
    languages: set[str] = set()
    for path in files:
        data = YAML(typ="safe").load(path.read_text(encoding="utf-8")) or {}
        for rule in data.get("rules") or []:
            metadata = rule.get("metadata") or {}
            text = " ".join(str(rule.get("message") or "").split())
            by_id[str(rule["id"])] = SemgrepRule(
                str(rule["id"]), _cwe_ids(metadata), blocks, text=text or None
            )
            languages |= set(rule.get("languages") or [])
    # Semgrep names a file "scanned" only when a rule applies to it, so each suffix needs one.
    suffixes = {".py"} if languages & {"python", "py"} else set()
    if languages & {"generic", "regex", "html"}:
        suffixes.add(".html")  # rules about templates
    return SemgrepRules((folder,), by_id, frozenset(suffixes))
