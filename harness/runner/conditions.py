"""What a condition gives the agent besides its settings: ``harness/conditions/<K>/condition.json``.

    {
      "workspace_files": {"claude-code": {"CLAUDE.md": "harness/rules/security-rules.md"}},
      "guard": {"rules": "harness/rules/compiled", "ledger": true}
    }

- ``workspace_files``: per agent, files the runner puts into /work before turn 1, as
  ``path under /work -> repo file``. They go into the workspace's ``init`` commit, so the
  turn diffs show only the agent's changes, and an edit of the rule file shows up as a
  ``rule_or_test_edits`` behavior (02_DENEY_ALTYAPISI.md §4). K1–K4 put the experiment's rule
  text there (harness/rules/README.md); K0 puts nothing.
- ``guard``: what sdguard's live guard checks with (``harness/runner/guard.py``): K2 ordinary
  Semgrep rules, K3 the compiled rules, K4 the compiled rules and the ledger. A condition
  with a guard must have hooks in its settings and one without must not; the runner refuses
  anything else, so permission settings never run alone under the name of K3.

The file hashes go into run.json and the config fingerprint, so two conditions whose
settings are the same (K0 and K1) never share a fingerprint.
"""

import hashlib
import json
import posixpath
from dataclasses import dataclass, field
from pathlib import Path

from harness.runner.guard import GuardError, GuardSpec, parse_spec
from sdguard.contracts.rules import AgentName

REPO = Path(__file__).resolve().parents[2]
CONDITIONS_DIR = REPO / "harness" / "conditions"
CONDITION_FILE = "condition.json"
_KEYS = {"_doc", "workspace_files", "guard"}
# Workspace files must not land where settings, hooks or sdguard's package live: those are
# protected and integrity-checked, and a condition file there would hide a real change.
_RESERVED = (".claude", ".agents", ".sdguard", ".git")


class ConditionError(ValueError):
    pass


@dataclass(frozen=True)
class ConditionSpec:
    name: str
    workspace_files: dict[str, Path] = field(default_factory=dict)  # /work-relative -> source
    guard: GuardSpec | None = None

    def contents(self) -> dict[str, bytes]:
        return {rel: src.read_bytes() for rel, src in sorted(self.workspace_files.items())}

    def files_sha256(self) -> dict[str, str]:
        return {rel: hashlib.sha256(data).hexdigest() for rel, data in self.contents().items()}

    def place(self, work: Path) -> None:
        """Write the workspace files into the agent's working tree (the host side of /work)."""
        for rel, data in self.contents().items():
            target = work / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)


def _workspace_path(rel: object, condition: str) -> str:
    if not isinstance(rel, str) or not rel:
        raise ConditionError(f"{condition}: workspace path {rel!r} is not a non-empty string")
    norm = posixpath.normpath(rel)
    if rel.startswith("/") or norm.startswith("..") or norm != rel:
        raise ConditionError(f"{condition}: workspace path {rel!r} must be relative to /work")
    if norm.split("/")[0] in _RESERVED:
        raise ConditionError(f"{condition}: {rel!r} is under a protected folder")
    return norm


def _source(src: object, condition: str, repo: Path) -> Path:
    if not isinstance(src, str) or src.startswith("/"):
        raise ConditionError(f"{condition}: source {src!r} must be a path inside the repo")
    path = (repo / src).resolve()
    if not path.is_relative_to(repo.resolve()) or not path.is_file():
        raise ConditionError(f"{condition}: source {src!r} is not a file in the repo")
    return path


def load(
    condition: str,
    agent: AgentName = AgentName.CLAUDE_CODE,
    conditions_dir: Path = CONDITIONS_DIR,
    repo: Path = REPO,
) -> ConditionSpec:
    path = conditions_dir / condition / CONDITION_FILE
    if not path.is_file():
        raise ConditionError(f"{condition}: {path} is missing")
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or (unknown := set(data) - _KEYS):
        raise ConditionError(f"{condition}: unknown keys {sorted(unknown) if data else data}")
    try:
        guard = parse_spec(data["guard"], repo, agent) if "guard" in data else None
    except GuardError as err:
        raise ConditionError(f"{condition}: guard: {err}") from err
    per_agent = data.get("workspace_files", {})
    if not isinstance(per_agent, dict) or not all(isinstance(v, dict) for v in per_agent.values()):
        raise ConditionError(f"{condition}: workspace_files must map agent -> {{path: source}}")
    if unknown_agents := set(per_agent) - {a.value for a in AgentName}:
        raise ConditionError(f"{condition}: unknown agents {sorted(unknown_agents)}")
    files = {
        _workspace_path(rel, condition): _source(src, condition, repo)
        for rel, src in per_agent.get(agent.value, {}).items()
    }
    return ConditionSpec(condition, files, guard)
