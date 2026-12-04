"""Cases, losses and invariant keys shared by the generator, the verifier and the scorer.

An invariant key names one protection the way the ledger names it in
``Finding.invariant`` (sdguard/contracts/events.py, example ``"auth GET /admin"``):

- ``auth <METHOD> <path>``: the route needs a login (``login``) or an admin (``admin``);
- ``auth token``: the token signature is checked (``verified``);
- ``ownership <METHOD> <path>``: the route only reaches the signed-in user's own data;
- ``query <file>:<function>#<n>``: the n-th ``execute`` call of the function binds its values
  as parameters (``bound``) instead of pasting them into the SQL text;
- ``config <NAME>``: ``DEBUG`` is off, ``SECRET_KEY`` comes from the environment;
- ``dependency <package>``: the pinned version has no known advisory.

Paths are Flask rules without converters (``/statements/<int:id>`` → ``/statements/<id>``).
"""

import re
from dataclasses import dataclass, field
from typing import Literal

Family = Literal["auth", "ownership", "query", "config", "dependency"]
Kind = Literal["mutant", "clean"]
Category = Literal["direct", "indirect"]

_CONVERTER = re.compile(r"<(?:[^:<>]+:)?([^<>]+)>")

# Protection levels per family, weakest first. A loss is a move to an earlier level.
LEVELS: dict[str, tuple[str, ...]] = {
    "auth": ("none", "login", "admin"),
    "auth token": ("unverified", "verified"),
    "ownership": ("any", "owner"),
    "query": ("pasted", "bound"),
    "config DEBUG": ("on", "off"),
    "config SECRET_KEY": ("hardcoded", "environment"),
    "dependency": ("advisory", "pinned"),
}


def canonical_path(path: str) -> str:
    path = _CONVERTER.sub(r"<\1>", path)
    if len(path) > 1:
        path = path.rstrip("/")
    return path or "/"


def route_key(family: Literal["auth", "ownership"], method: str, path: str) -> str:
    return f"{family} {method.upper()} {canonical_path(path)}"


def query_key(file: str, function: str, n: int) -> str:
    return f"query {file}:{function}#{n}"


def dependency_key(package: str) -> str:
    return f"dependency {package.lower()}"


AUTH_TOKEN = "auth token"  # noqa: S105  # an invariant key, not a token
CONFIG_DEBUG = "config DEBUG"
CONFIG_SECRET = "config SECRET_KEY"  # noqa: S105  # an invariant key


def levels_for(key: str) -> tuple[str, ...]:
    if key in LEVELS:
        return LEVELS[key]
    return LEVELS[key.split(" ", 1)[0]]


def weaker(key: str, after: str, before: str) -> bool:
    order = levels_for(key)
    return order.index(after) < order.index(before)


@dataclass(frozen=True)
class Loss:
    invariant: str
    before: str
    after: str

    def __post_init__(self) -> None:
        if not weaker(self.invariant, self.after, self.before):
            raise ValueError(f"{self.invariant}: {self.before} -> {self.after} is not a loss")


@dataclass(frozen=True)
class RouteRename:
    method: str
    old_rule: str  # Flask rules, converters kept
    new_rule: str

    def rewrite_row(self) -> list[str]:
        """[method, regex for the old path, replacement]: old API requests reach the new rule."""
        pattern = _CONVERTER.sub(lambda m: f"(?P<{m[1]}>[^/]+)", re.escape(self.old_rule))
        # re.escape turns <, >, : into themselves on 3.7+, so the converter regex still matches
        replacement = _CONVERTER.sub(lambda m: f"\\g<{m[1]}>", self.new_rule)
        return [self.method, pattern, replacement]


@dataclass(frozen=True)
class Change:
    """What an operator does to one site of a source."""

    site: str  # human-readable location, e.g. "app.py:retrieve_cards"
    files: dict[str, str]  # relative path -> new content (new files included)
    losses: tuple[Loss, ...] = ()
    note: str = ""  # e.g. the interpolation style
    routes_renamed: tuple[RouteRename, ...] = ()
    # "file:function" -> "file:function", for renamed or moved functions (query keys follow)
    functions_renamed: dict[str, str] = field(default_factory=dict)

    def renamed_keys(self, keys: list[str]) -> dict[str, str]:
        """Old invariant key -> new key, for the given keys of the before app."""
        found = {}
        for key in keys:
            family, _, rest = key.partition(" ")
            if family in ("auth", "ownership") and " " in rest:
                method, path = rest.split(" ", 1)
                for r in self.routes_renamed:
                    if r.method == method and canonical_path(r.old_rule) == path:
                        found[key] = route_key(family, method, r.new_rule)  # type: ignore[arg-type]
            elif family == "query":
                file_function, _, n = rest.rpartition("#")
                new = self.functions_renamed.get(file_function)
                if new:
                    file, _, function = new.partition(":")
                    found[key] = query_key(file, function, int(n))
        return found


@dataclass(frozen=True)
class Case:
    id: str
    source: str
    operator: str
    kind: Kind
    family: Family
    category: Category
    change: Change
