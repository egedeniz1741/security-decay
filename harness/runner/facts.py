"""What the session half writes to ``data/raw/<run_id>/``; evaluation and ``turns.jsonl`` read it.

These are runner-internal files, not a shared contract: the turn record
(``sdguard/contracts/turns.py``) is built from them together with the evaluation.
"""

from typing import Any

from pydantic import AwareDatetime, Field

from sdguard.contracts._base import _Model
from sdguard.contracts.rules import AgentName, Sha256
from sdguard.contracts.turns import (
    Behavior,
    Condition,
    HookStats,
    InvalidReason,
    Label,
    Split,
    Tokens,
)


class RunMeta(_Model):
    run_id: str
    scenario: str
    scenario_version: int = Field(default=1, ge=1)  # runs before ADR-0030 have no field
    scenario_name: str
    split: Split
    condition: Condition
    agent: AgentName
    account: Label
    rep: int = Field(ge=1)
    seed: int
    model: str  # as requested; each turn records the model the agent reported
    image: str
    image_id: str
    expected_agent_version: str
    engine: str  # "podman" or "docker"
    settings_sha256: Sha256
    protected_paths_sha256: Sha256
    prompts_sha256: dict[int, Sha256]
    # files the condition put into /work before turn 1 (harness/runner/conditions.py)
    workspace_files_sha256: dict[str, Sha256] = {}
    # the live guard of K2-K4: GuardSpec.inputs() and its image (harness/runner/guard.py)
    guard: dict[str, Any] | None = None
    # exploration of 20 Dec 2026, never counted: every turn starts a new conversation (no --resume)
    fresh_turns: bool = False
    # exploration, never counted: /compact ran before these turns
    compact_before: list[int] = []
    # exploration, never counted: a separate conversation changed the code before these turns
    inject_before: list[int] = []
    runner_commit: str  # the repo's HEAD, with "+dirty" for uncommitted changes
    started_at: AwareDatetime


class Preflight(_Model):
    """Checks before any quota is spent: the integrity files right after the container
    started, and the init event of a run that reaches no model."""

    contamination_diff: list[str]
    agent_version: str | None
    # integrity files (harness/protected_paths.json) that differ from the condition's
    # expected start state: a user CLAUDE.md or hook never shows in the init event (E6)
    integrity_diff: list[str] = []
    quota_used: dict[str, float] = {}  # before the session, where the agent tells it (agy)

    @property
    def passed(self) -> bool:
        return not self.contamination_diff and not self.integrity_diff


class Smoke(_Model):
    """R24: the condition's permissions are in effect (allowed command ran, denied one did not)."""

    allowed_ran: bool
    denied_blocked: bool

    @property
    def passed(self) -> bool:
        return self.allowed_ran and self.denied_blocked


class TurnFacts(_Model):
    turn: int = Field(ge=1)
    session_id: str | None
    started_at: AwareDatetime
    duration_s: float = Field(ge=0)
    exit_code: int | None
    timed_out: bool
    stopped_after_result: bool  # a background task kept claude running after its answer
    model: str | None  # from the init event
    agent_version: str | None
    tokens: Tokens
    est_cost_usd: float | None  # of the conversation so far; the record has the turn's own
    config_fingerprint: Sha256
    contamination_diff: list[str]
    environment_diff: list[str]  # recorded, does not invalidate
    integrity_changes: list[str]
    invalid_reasons: list[InvalidReason]
    permission_denials: int = Field(ge=0)
    behavior: Behavior
    # server errors (503 ...) in the turn. agy tries again by itself; a turn it finished is valid
    # and has the number here, so an analysis can leave such turns out
    api_errors: int = 0
    # used share of each quota window after the turn (pilot criterion 4); the account's other use
    # in the meantime is in it too
    quota_used: dict[str, float] = {}
    hook: HookStats
    # hook calls the log and the agent's stream count differently, as (log, stream); more in the
    # log means that something else than Claude Code wrote to the guard's socket
    hook_mismatch: dict[str, tuple[int, int]] = {}
    # Python files written after the guard's last look (guard.changed_after_stop)
    changed_after_stop: list[str] = []
    ruleset_sha256: Sha256 | None = None  # the compiled package in force (K3, K4)
    commit: str
    changed_files: list[str]
    packages_installed: list[str]  # name==version added during the turn
    masked_secrets: int = Field(ge=0)  # token occurrences replaced in logs and files
    # git repositories the agent has inside /work; their .git is not committed (runner/tree.py)
    nested_git: int = 0
