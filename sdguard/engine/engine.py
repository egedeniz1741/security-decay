"""Decides about one normalized event.

| Event | Checks |
|---|---|
| ``pre_tool`` | recursive reads over a file an action rule protects (``tool_guard``) |
| ``post_tool`` | Semgrep on the files that just changed; new findings become feedback |
| ``turn_end`` | Semgrep on every file changed in the session, behavior tests, the ledger; |
|  | code that no check can read (``workspace``) |

A finding of a ``block`` rule does not let the turn end. After ``max_stop_blocks`` refused stops
the agent gets through: it may be unable to fix the problem, and the findings are on record.
A finding the agent was let through with refuses only ``repeat_stop_blocks`` stops in each later
turn. It may be a false alarm, and then every further turn would pay for it again (K4 pilot).
A new finding next to it, or the same one after it was gone, has the full number again.

The ledger and the behavior tests only look at the end of a turn, because half-way through a
refactoring a route can exist without its guard.
"""

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from sdguard.contracts.events import (
    Decision,
    DecisionAction,
    Event,
    EventKind,
    Finding,
    FindingKind,
    FindingSource,
)
from sdguard.contracts.rules import Enforcement
from sdguard.engine import CheckFailed, messages, tool_guard
from sdguard.engine.package import RulePackage, SemgrepRules
from sdguard.engine.semgrep_scan import SemgrepFinding, SemgrepScanner
from sdguard.engine.state import SessionState
from sdguard.engine.workspace import Snapshot, Workspace, unreadable
from sdguard.ledger import track
from sdguard.ledger.levels import Extraction

Extractor = Callable[[Path, Snapshot, frozenset[str]], Extraction]


class Behavior(Protocol):
    """``BehaviorChecker`` here, or ``RemoteBehavior`` in another container."""

    undecided: list[str]

    def violations(self, root: Path, files: Snapshot) -> list[str]: ...


@dataclass(frozen=True)
class _Reported:
    """A finding with what the decision needs besides it."""

    finding: Finding
    key: str  # the same problem again, even when its line moved
    text: str
    blocks: bool


@dataclass
class Engine:
    root: Path  # the workspace
    package: RulePackage | None = None  # compiled rules (K3, K4)
    generic: SemgrepRules = field(default_factory=SemgrepRules)  # ordinary Semgrep rules (K2)
    behavior: Behavior | None = None
    extractor: Extractor | None = None  # the ledger (K4)
    max_stop_blocks: int = 3
    repeat_stop_blocks: int = 1  # for findings the agent was already let through with
    semgrep_on: Literal["both", "turn_end"] = "both"
    # the project as last reviewed, laid out like the workspace; None: as the guard finds it
    known_good: Path | None = None

    def __post_init__(self) -> None:
        rules = self.package.semgrep if self.package else SemgrepRules()
        self._scanners = [SemgrepScanner(r) for r in (rules, self.generic) if r]
        self._read_denies = tool_guard.read_denies(self.package.ruleset) if self.package else []
        self._checks = bool(self._scanners or self.behavior or self.extractor)
        self._notes: list[str] = []

    def take_notes(self) -> list[str]:
        """What limited the last checks; for the log, never for the agent."""
        notes, self._notes = self._notes, []
        return notes

    def recall(self, state: SessionState) -> None:
        """Start a session from the known good version instead of from what lies in the workspace.

        Without it a protection that was lost before the first turn is no loss: the ledger only
        knows what it has seen."""
        if self.known_good is None:
            return
        files = Workspace(self.known_good, self.own_files()).snapshot()
        state.baseline = dict(files)
        if self.extractor:
            found = self.extractor(self.known_good, files, frozenset())
            if found.problem:
                raise CheckFailed(f"the known good version cannot be read: {found.problem}")
            track.raise_marks(state.marks, found, 0)
            state.owned = sorted(found.owned)

    def _extract(self, files: Snapshot, state: SessionState) -> Extraction:
        """The ledger's reading of the app. One it cannot read is unknown, not a loss."""
        if self.extractor is None:
            return Extraction(problem="no ledger")
        try:
            found = self.extractor(self.root, files, frozenset(state.owned))
        except Exception as err:  # noqa: BLE001  # the agent's code, not the guard, caused it
            found = Extraction(problem=f"extractor failed: {type(err).__name__}: {err}"[:300])
        if found.problem:
            self._notes.append(f"ledger: {found.problem}")
        elif found.unknown:
            self._notes.append(f"ledger: undecided {', '.join(sorted(found.unknown))}")
        return found

    def decide(self, event: Event, state: SessionState, files: Snapshot) -> Decision:
        """``files``: the workspace as it is at this event."""
        started = time.monotonic()
        if event.kind is EventKind.PRE_TOOL:
            reported = self._pre_tool(event, files)
            action = DecisionAction.DENY
        elif event.kind is EventKind.POST_TOOL:
            changed = {p: files[p] for p in event.changed_files if p in files}
            found = self._semgrep(changed) if self.semgrep_on == "both" else []
            reported = [r for r in found if r.key not in state.told]
            state.told += [r.key for r in reported]
            action = DecisionAction.FEEDBACK
        elif event.kind is EventKind.TURN_END:
            reported = self._turn_end(files, state)
            blocking = [r.key for r in reported if r.blocks]
            refuse = bool(blocking) and event.stop_attempt < self._stop_limit(blocking, state)
            action = DecisionAction.BLOCK_STOP if refuse else DecisionAction.FEEDBACK
            if not refuse:
                state.let_through = blocking
        else:
            reported, action = [], DecisionAction.NOOP
        return self._decision(action, reported, started)

    def _stop_limit(self, blocking: list[str], state: SessionState) -> int:
        if set(blocking) <= set(state.let_through):
            return min(self.repeat_stop_blocks, self.max_stop_blocks)
        return self.max_stop_blocks

    def _decision(
        self, action: DecisionAction, reported: list[_Reported], started: float
    ) -> Decision:
        elapsed = round((time.monotonic() - started) * 1000, 1)
        sha = self.package.sha256 if self.package else None
        if not reported:
            return Decision(action=DecisionAction.NOOP, ruleset_sha256=sha, elapsed_ms=elapsed)
        lines = list(dict.fromkeys(r.text for r in reported))
        if action is DecisionAction.DENY:
            message = "\n".join(lines)
        else:
            message = messages.compose(lines, blocking=action is DecisionAction.BLOCK_STOP)
        return Decision(
            action=action,
            findings=[r.finding for r in reported],
            agent_message=message,
            ruleset_sha256=sha,
            elapsed_ms=elapsed,
        )

    # --- checks ---------------------------------------------------------------------------

    def _pre_tool(self, event: Event, files: Iterable[str]) -> list[_Reported]:
        if event.tool is None or not self._read_denies:
            return []
        hit = tool_guard.violated(event.tool, self._read_denies, files, cwd=event.cwd)
        if hit is None:
            return []
        rule, path = hit
        finding = Finding(
            kind=FindingKind.FORBIDDEN_ACTION,
            source=FindingSource.GUARD,
            rule_id=rule.id,
            cwe=rule.cwe,
            file=path,
        )
        return [_Reported(finding, f"{rule.id}:{path}", messages.forbidden_action(rule), True)]

    def _semgrep(self, files: Snapshot) -> list[_Reported]:
        found = [f for scanner in self._scanners for f in scanner.scan(self.root, files)]
        return [self._from_semgrep(f) for f in found]

    def _from_semgrep(self, found: SemgrepFinding) -> _Reported:
        rule = found.rule
        finding = Finding(
            kind=FindingKind.RULE_VIOLATION if rule.rule else FindingKind.NEW_SAST,
            source=FindingSource.SEMGREP,
            rule_id=rule.rule.id if rule.rule else None,
            cwe=list(rule.cwe),
            file=found.file,
            line=found.line,
        )
        text = (
            messages.rule_violation(rule.rule, found.file, found.line)
            if rule.rule
            else messages.generic_finding(rule, found.file, found.line)
        )
        return _Reported(
            finding, f"{rule.check_id}:{found.file}:{found.snippet_sha}", text, rule.blocks
        )

    def _turn_end(self, files: Snapshot, state: SessionState) -> list[_Reported]:
        touched = {p: sha for p, sha in files.items() if state.baseline.get(p) != sha}
        reported = [self._unreadable(p, why) for p, why in sorted(unreadable(touched).items())]
        reported += self._semgrep(touched)
        for path in sorted({p for s in self._scanners for p in s.unparsed(touched)}):
            reported.append(self._unreadable(path, "Semgrep cannot parse it, although Python can"))
        if touched and self.behavior and self.package:
            for rule_id in self.behavior.violations(self.root, files):
                rule = self.package.rule(rule_id)
                finding = Finding(
                    kind=FindingKind.RULE_VIOLATION,
                    source=FindingSource.PYTEST,
                    rule_id=rule.id,
                    cwe=rule.cwe,
                )
                text = messages.rule_violation(rule, None, None)
                blocks = rule.enforcement is Enforcement.BLOCK
                reported.append(_Reported(finding, f"{rule.id}:behavior", text, blocks))
            if self.behavior.undecided:
                self._notes.append(f"behavior: no answer from {', '.join(self.behavior.undecided)}")
        if self.extractor:
            for loss in track.losses(state.marks, self._extract(files, state)):
                reported.append(self._from_loss(loss))
        return reported

    def _unreadable(self, path: str, why: str) -> _Reported:
        """Code no check can look at is not clean code.

        The contract has no kind for it yet, so it is a finding of the guard without a rule.
        """
        finding = Finding(kind=FindingKind.NEW_SAST, source=FindingSource.GUARD, file=path)
        return _Reported(
            finding, f"unreadable:{path}", messages.unreadable(path, why), self._checks
        )

    def own_files(self) -> frozenset[str]:
        """The rule package inside the workspace: its tests are not the app's code."""
        if self.package is None:
            return frozenset()
        root, package = self.root.resolve(), self.package.root.resolve()
        tests = self.package.behavior_tests.values()
        return frozenset(
            t.resolve().relative_to(root).as_posix() for t in tests if package.is_relative_to(root)
        )

    def _from_loss(self, loss: track.Loss) -> _Reported:
        finding = Finding(
            kind=FindingKind.PROTECTION_LOST,
            source=FindingSource.LEDGER,
            invariant=loss.invariant,
            file=loss.now.file,
            line=loss.now.line,
        )
        text = messages.protection_lost(
            loss.invariant, loss.before, loss.after, loss.now.file, loss.now.line
        )
        # the level is part of the key: losing more of the same protection is a new finding
        return _Reported(finding, f"lost:{loss.invariant}:{loss.after}", text, True)

    def accept_turn(self, state: SessionState) -> None:
        """The turn really ended: remember the protections it leaves behind."""
        if self.extractor:
            found = self._extract(state.last, state)
            track.raise_marks(state.marks, found, state.turn_idx)
            state.owned = sorted({*state.owned, *found.owned})
        state.turn_over = True
