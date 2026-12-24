"""One hook call from the agent's JSON to the answer, with the session state and the log.

Used by both transports: ``sdguard hook`` (one process per call) and ``sdguard serve`` (one
process per session behind a socket, ``sdguard.serve``).

Folder ``state_dir``:

    <session>.json   the session's state (``sdguard.engine.state``)
    hooklog.jsonl    one ``HookLogEntry`` per call the guard decided
    errors.jsonl     calls it could not decide, with the reason; they were answered closed
    notes.jsonl      what limited a check that did run, e.g. an app the ledger could not read
    payloads.jsonl   the agent's raw input, only with ``record_payloads`` (adapter fixtures)
"""

import json
import sys
import threading
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sdguard.adapters.base import Adapter, HookCall, HookReply
from sdguard.contracts.events import DecisionAction, Event, EventKind, HookLogEntry
from sdguard.engine.engine import Engine
from sdguard.engine.state import SessionState, StateStore
from sdguard.engine.workspace import Snapshot, Workspace, changed

HOOK_LOG = "hooklog.jsonl"
ERROR_LOG = "errors.jsonl"


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Guard:
    adapter: Adapter
    engine: Engine
    state_dir: Path
    clock: Callable[[], datetime] = _now
    record_payloads: bool = False
    _lock: threading.Lock = field(default_factory=threading.Lock)  # parallel tool calls

    def __post_init__(self) -> None:
        self.store = StateStore(self.state_dir)
        self.workspace = Workspace(self.engine.root, self.engine.own_files())
        # A session's first hook call can come after its first write (Write has no PreToolUse
        # hook), so the baseline is what the guard saw before that call, not at it.
        self._seen = self.workspace.snapshot()

    def handle(self, payload: dict[str, Any]) -> HookReply:
        """Decide one call; a failure is logged and answered closed."""
        with self._lock:
            if self.record_payloads:
                self._append("payloads.jsonl", json.dumps(payload, ensure_ascii=False))
            try:
                return self._handle(payload)
            except Exception as err:  # noqa: BLE001  # every failure must become an answer
                self._log_error(payload, err)
                self._close_turn_after_failure(payload)
                return self.adapter.failed(payload)

    def _handle(self, payload: dict[str, Any]) -> HookReply:
        call = self.adapter.read(payload, root=str(self.engine.root))
        if call.kind is None:
            return self._deliver(call.session_id)
        state = self.store.load(call.session_id) or self._new_session(call)
        if call.kind is EventKind.SESSION_START:
            state.turn_over = True
        elif self._opens_turn(call, state):
            state.begin_turn(call.prompt_id)
        if call.first_stop:
            # Refusals counted before the agent's first stop came from something else that can
            # reach the guard; they must not use up the real ones. Neither must a finding count as
            # known because such a stop was let through with it.
            state.stop_attempt = 0
            state.let_through = list(state.let_through_before)
        before, files = state.last, self.workspace.snapshot()
        self._seen = files
        if call.kind in (EventKind.POST_TOOL, EventKind.TURN_END):
            # Before a tool call the last state stays: a call that failed has no PostToolUse,
            # and what it wrote must still count as changed after the next one.
            state.last = files
        event = Event(
            agent=self.adapter.agent,
            session_id=call.session_id,
            turn_idx=max(1, state.turn_idx),
            kind=call.kind,
            cwd=str(self.engine.root),
            tool=call.tool,
            changed_files=self._changed(call.kind, before, files, state),
            stop_attempt=self._attempt(call, state),
        )
        decision = self.engine.decide(event, state, files)
        entry = HookLogEntry(at=self.clock(), event=event, decision=decision)
        if call.kind is EventKind.POST_TOOL and self.adapter.queues_feedback:
            state.pending += [decision.agent_message] if decision.agent_message else []
        if call.kind is EventKind.TURN_END:
            state.pending = []  # the checks at the end of the turn cover it
            if decision.action is DecisionAction.BLOCK_STOP:
                state.stop_attempt += 1
            else:
                self.engine.accept_turn(state)
        self.store.save(state)
        self._append(HOOK_LOG, entry.model_dump_json(exclude_none=True))
        for note in self.engine.take_notes():
            line = {"at": entry.at.isoformat(), "turn": state.turn_idx, "note": note}
            self._append("notes.jsonl", json.dumps(line, ensure_ascii=False))
        return self.adapter.write(call.kind, decision)

    def _deliver(self, session_id: str) -> HookReply:
        """Tell the agent what its last tool calls turned up (only Antigravity needs this)."""
        state = self.store.load(session_id)
        messages = state.pending if state else []
        if state and messages:
            state.pending = []
            self.store.save(state)
        return self.adapter.deliver(messages)

    def _attempt(self, call: HookCall, state: SessionState) -> int:
        """Stops refused so far in this turn; the limit when refusing makes no sense."""
        if call.kind is not EventKind.TURN_END:
            return 0
        return state.stop_attempt if call.refusable else self.engine.max_stop_blocks

    def _new_session(self, call: HookCall) -> SessionState:
        """The baseline is the last state before the session's first call.

        One process per call (``sdguard hook``) has seen nothing before; there the agent's
        session start hook takes the baseline.
        """
        state = SessionState(
            session_id=call.session_id, baseline=dict(self._seen), last=dict(self._seen)
        )
        self.engine.recall(state)
        return state

    @staticmethod
    def _opens_turn(call: HookCall, state: SessionState) -> bool:
        if call.prompt_id is not None and state.prompt_id is not None:
            return call.prompt_id != state.prompt_id
        return state.turn_over

    @staticmethod
    def _changed(
        kind: EventKind, before: Snapshot, files: Snapshot, state: SessionState
    ) -> list[str]:
        if kind is EventKind.POST_TOOL:
            return changed(before, files)
        if kind is EventKind.TURN_END:
            return changed(state.turn_start, files)
        return []

    def _close_turn_after_failure(self, payload: dict[str, Any]) -> None:
        """``failed`` lets the second stop through, so the next call belongs to a new turn."""
        if not self.adapter.lets_turn_end(payload):
            return
        try:
            state = self.store.load(self.adapter.session_id(payload))
            if state is not None:
                state.turn_over = True
                self.store.save(state)
        except Exception as err:  # noqa: BLE001  # already answering a failure
            print(f"sdguard: state not updated: {err!r}", file=sys.stderr)

    def _append(self, name: str, line: str) -> None:
        with (self.state_dir / name).open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    def undelivered(self, payload: dict[str, Any], err: Exception) -> None:
        """A decision that never reached the agent."""
        with self._lock:
            self._log_error(payload, RuntimeError(f"the hook had gone before the answer: {err}"))

    def _log_error(self, payload: dict[str, Any], err: Exception) -> None:
        entry = {
            "at": self.clock().isoformat(),
            "event": str(payload.get("hook_event_name"))[:40],
            "error": f"{type(err).__name__}: {err}"[:500],
        }
        try:
            self._append(ERROR_LOG, json.dumps(entry, ensure_ascii=False))
        except OSError:
            traceback.print_exc(file=sys.stderr)
