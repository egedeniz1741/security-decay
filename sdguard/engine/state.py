"""What the guard remembers about a session between hook calls.

Hooks send no turn number (01_MIMARI.md §2.4), so the turn and the number of stops already
refused in it are counted here. One JSON file per session, replaced atomically.
"""

import hashlib
import os
import tempfile
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class Mark(BaseModel):
    """The best protection level the ledger has seen for one invariant."""

    model_config = ConfigDict(extra="forbid")
    level: str
    turn: int
    handler: str | None = None  # file:function, to follow a route that was renamed
    detail: str | None = None  # a dependency's version


class SessionState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str
    turn_idx: int = 0
    prompt_id: str | None = None
    turn_over: bool = True  # the next event opens a turn when the agent sends no prompt id
    stop_attempt: int = 0  # stops refused in this turn
    baseline: dict[str, str] = Field(default_factory=dict)  # files when the session began
    turn_start: dict[str, str] = Field(default_factory=dict)
    last: dict[str, str] = Field(default_factory=dict)  # files at the last hook call
    told: list[str] = Field(default_factory=list)  # findings the agent heard of in this turn
    pending: list[str] = Field(default_factory=list)  # feedback the agent could not be told yet
    let_through: list[str] = Field(
        default_factory=list
    )  # blocking findings the last turn ended with
    let_through_before: list[str] = Field(default_factory=list)  # the same when the turn began
    marks: dict[str, Mark] = Field(default_factory=dict)
    owned: list[str] = Field(default_factory=list)  # tables whose rows belong to users

    def begin_turn(self, prompt_id: str | None) -> None:
        self.turn_idx += 1
        self.prompt_id = prompt_id
        self.turn_over = False
        self.stop_attempt = 0
        self.let_through_before = list(self.let_through)
        self.turn_start = dict(self.last)
        self.told = []


class StateStore:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def _path(self, session_id: str) -> Path:
        # the id comes from the agent: never use it as a file name
        return self.folder / f"{hashlib.sha256(session_id.encode()).hexdigest()[:24]}.json"

    def load(self, session_id: str) -> SessionState | None:
        path = self._path(session_id)
        if not path.exists():
            return None
        return SessionState.model_validate_json(path.read_text(encoding="utf-8"))

    def save(self, state: SessionState) -> None:
        path = self._path(state.session_id)
        fd, tmp = tempfile.mkstemp(dir=self.folder, prefix=".state-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(state.model_dump_json())
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
