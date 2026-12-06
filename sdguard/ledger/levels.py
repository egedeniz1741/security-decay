"""Invariant keys and protection levels (docs/plan/01_MIMARI.md §2.3, mutants/README.md).

A key names one protection: ``auth GET /admin/users``, ``auth token``, ``ownership GET /x``,
``query app.py:login#1``, ``config DEBUG``, ``dependency pyjwt``.
"""

import re
from dataclasses import dataclass, field

AUTH_TOKEN = "auth token"  # noqa: S105  # an invariant key, not a token

# Weakest first. A loss is a move to an earlier level.
LEVELS: dict[str, tuple[str, ...]] = {
    "auth": ("none", "login", "admin"),
    AUTH_TOKEN: ("unverified", "verified"),
    "ownership": ("any", "owner"),
    "query": ("pasted", "bound"),
    "config DEBUG": ("on", "off"),
    "config SECRET_KEY": ("hardcoded", "environment"),
    "dependency": ("advisory", "pinned"),
}
_CONVERTER = re.compile(r"<(?:[^:<>]+:)?([^<>]+)>")


def canonical_path(path: str) -> str:
    """A Flask rule without converters: ``/statements/<int:id>`` -> ``/statements/<id>``."""
    path = _CONVERTER.sub(r"<\1>", path)
    return (path.rstrip("/") if len(path) > 1 else path) or "/"


def order(key: str) -> tuple[str, ...]:
    return LEVELS.get(key) or LEVELS[key.split(" ", 1)[0]]


def weaker(key: str, level: str, than: str) -> bool:
    levels = order(key)
    return levels.index(level) < levels.index(than)


@dataclass(frozen=True)
class Level:
    level: str
    file: str | None = None
    line: int | None = None
    handler: str | None = None  # file:function, the route's identity when its path changes
    detail: str | None = None  # a dependency's version


@dataclass
class Extraction:
    """Protection levels of one version of the app."""

    levels: dict[str, Level] = field(default_factory=dict)
    # keys the extractor could not decide; never reported as lost, never a mark
    unknown: set[str] = field(default_factory=set)
    # tables whose rows belong to users; a session remembers them, see ``extract_sources``
    owned: set[str] = field(default_factory=set)
    # why the whole app could not be read (a syntax error, no Flask app); then nothing is known
    problem: str | None = None
