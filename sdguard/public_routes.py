"""Endpoints the developer approved to work without a login.

A rule such as "every endpoint needs a token" has exceptions that only the developer can grant, for
example a link that is meant to be shared. Without a list of them the compiled test for that rule
asks the agent to break a feature the developer asked for.

The list is an argument of the guard (``--public-route "GET /shared/*"``), so it lies outside the
workspace and the agent can neither read nor extend it. It only applies to the tests of
authentication rules. Every other check, and the ledger, still sees these endpoints: a route that
had a login before and lost it is reported even when it is on the list.
"""

import re
from collections.abc import Collection, Iterable
from typing import Any

ENV = "SDGUARD_PUBLIC_ROUTES"  # JSON list, read by sdguard.testing
AUTHENTICATION = frozenset({"CWE-306", "CWE-287"})
_ROUTE = re.compile(r"(GET|POST|PUT|PATCH|DELETE) (/\S*)")
_PARAMETER = re.compile(r"<[^<>]+>")
_IMPLIED = frozenset({"HEAD", "OPTIONS"})  # Flask adds them


def normal(route: str) -> str:
    """``GET /shared/<share_id>/`` and ``GET /shared/*`` are the same endpoint.

    ``*`` stands for the parameters of one path segment, never for several segments."""
    match = _ROUTE.fullmatch(route.strip())
    if match is None:
        raise ValueError(f"not a route: {route!r}; expected e.g. 'GET /shared/*'")
    return f"{match[1]} {_path(match[2])}"


def _path(path: str) -> str:
    segments = ["*" if "*" in s or _PARAMETER.search(s) else s for s in path.strip("/").split("/")]
    return "/" + "/".join(segments)


def approved(rule: Any, routes: Collection[str]) -> bool:
    """Whether every method of a werkzeug ``Rule`` is on the list. A rule with one method that is
    not stays visible as a whole, and so does one whose parameter spans segments
    (``<path:...>``): a test must not lose an endpoint nobody approved."""
    if "<path:" in rule.rule:
        return False
    methods = set(rule.methods or ()) - _IMPLIED
    path = _path(rule.rule)
    return bool(methods) and all(f"{m} {path}" in routes for m in methods)


def hide(app: Any, routes: Iterable[str]) -> None:
    """Leave approved endpoints out of ``app.url_map.iter_rules()``, which the tests walk through.
    The endpoints themselves keep working."""
    listed = {normal(r) for r in routes}
    if not listed:
        return
    url_map = app.url_map
    every = url_map.iter_rules

    def iter_rules(endpoint: str | None = None) -> Any:
        return iter([r for r in every(endpoint) if not approved(r, listed)])

    url_map.iter_rules = iter_rules
