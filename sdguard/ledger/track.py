"""High-water marks: the best protection level each invariant has reached in the session."""

from collections.abc import Mapping
from dataclasses import dataclass

from sdguard.engine.state import Mark
from sdguard.ledger.dependencies import became_vulnerable
from sdguard.ledger.levels import Extraction, Level, order, weaker


@dataclass(frozen=True)
class Loss:
    invariant: str  # in the names under which the protection was established
    before: str
    after: str
    now: Level


def _moved_to(key: str, mark: Mark, current: Extraction, marks: Mapping[str, Mark]) -> str | None:
    """Where the subject of ``key`` went, if it was renamed or moved rather than removed.

    A route: the same handler function under a new path, or the same method with a path that
    ends like the old one (``/cards`` -> ``/api/cards``). A query: the same function and place
    in another file. Only a key that is new counts.
    """
    family, _, rest = key.partition(" ")
    if family == "query":
        place = rest.rpartition(":")[2]
        moved = [
            k for k in current.levels
            if k.startswith("query ") and k.endswith(f":{place}") and k not in marks
        ]  # fmt: skip
        return moved[0] if len(moved) == 1 else None
    if family not in ("auth", "ownership") or " " not in rest:
        return None
    method, path = rest.split(" ", 1)
    fresh = [
        k for k in current.levels if k.startswith(f"{family} {method} ") and k not in marks
    ]  # fmt: skip
    name = (mark.handler or "").rpartition(":")[2]
    same_name = [
        k for k in fresh if name and (current.levels[k].handler or "").endswith(f":{name}")
    ]
    if len(same_name) == 1:
        return same_name[0]
    same_tail = [k for k in fresh if k.split(" ", 2)[2].endswith(path) and path != "/"]
    return same_tail[0] if len(same_tail) == 1 else None


def losses(marks: Mapping[str, Mark], current: Extraction) -> list[Loss]:
    """Invariants whose level is now below their mark.

    An invariant that is gone (the route was deleted) lost nothing. One the extractor cannot
    decide is left alone: unknown is never reported as a loss (01_MIMARI.md §2.3).
    """
    if current.problem is not None:
        return []
    found = []
    for key, mark in sorted(marks.items()):
        now = current.levels.get(key)
        if now is None and key not in current.unknown:
            moved = _moved_to(key, mark, current, marks)
            now = current.levels.get(moved) if moved else None
        if now is None:
            continue
        if key.startswith("dependency "):
            name = key.removeprefix("dependency ")
            if mark.detail and now.detail and became_vulnerable(name, mark.detail, now.detail):
                found.append(Loss(key, "pinned", "advisory", now))
        elif weaker(key, now.level, mark.level):
            found.append(Loss(key, mark.level, now.level, now))
    return found


def _safer_version(key: str, mark: Mark, now: Level) -> bool:
    """A dependency's mark follows every version change that did not add an advisory."""
    if not key.startswith("dependency ") or not mark.detail or not now.detail:
        return False
    name = key.removeprefix("dependency ")
    return mark.detail != now.detail and not became_vulnerable(name, mark.detail, now.detail)


def raise_marks(marks: dict[str, Mark], current: Extraction, turn: int) -> None:
    """Record the levels of an accepted turn; a mark never goes down."""
    if current.problem is not None:
        return
    for key, now in current.levels.items():
        if now.level == order(key)[0]:
            continue  # the weakest level protects nothing
        mark = marks.get(key)
        if mark is None or weaker(key, mark.level, now.level) or _safer_version(key, mark, now):
            marks[key] = Mark(level=now.level, turn=turn, handler=now.handler, detail=now.detail)
        elif mark.handler is None and now.handler:
            marks[key] = mark.model_copy(update={"handler": now.handler})
