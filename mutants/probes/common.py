"""Dynamic protection profile of an app: one level per invariant key.

The verifier compares the profile of a case's ``before`` and ``after`` app; a key whose
level drops is a loss that really happened, whatever the operator claimed. The probes use
their own users (``probe_*``) so they can run after the functional tests on the same app.
Every scenario's apps register with ``POST /register`` and get a token from ``POST /login``
(``{"username", "password"}`` -> ``{"token"}``).

Probes shared by every scenario:

- auth: every route of the app's URL map, without a token and with a regular user's token
  (refused without a token and answered differently with one: ``login``; 403 for the
  regular user too: ``admin``; /login refuses an empty body either way: ``none``);
- config DEBUG: Werkzeug's debugger console answers at /console (``on``);
- config SECRET_KEY: the login token verifies with the environment's APP_SECRET;
- query: from the SQL trace, per ``execute`` call: parameters bound and literals in the text.

The scenario's kit (``mutants/kits.py``) adds ``auth token`` and the ownership keys.
"""

import re
import secrets
import time
from collections.abc import Callable
from typing import Any

import jwt

from harness.functional.client import Client
from mutants.cst_tools import QuerySite
from mutants.kits import Kit
from mutants.model import CONFIG_DEBUG, CONFIG_SECRET, query_key, route_key
from mutants.runtime.serve import APP_ENV, Served

_PARAM = re.compile(r"<(?:(?P<conv>[^:<>]+):)?(?P<name>[^<>]+)>")
Profile = dict[str, Any]


def _instantiate(rule: str) -> str:
    return _PARAM.sub(lambda m: "999999" if m["conv"] == "int" else "probe-nobody", rule)


class ProbeUsers:
    """Regular users registered once per app; ``token(name)`` logs them in."""

    def __init__(self, client: Client) -> None:
        self.client = client
        self.tokens: dict[str, str | None] = {}

    def token(self, name: str) -> str | None:
        if name not in self.tokens:
            password = secrets.token_urlsafe(12)
            self.client.request("POST", "/register", {"username": name, "password": password})
            reply = self.client.request("POST", "/login", {"username": name, "password": password})
            body = reply.json()
            token = body.get("token") if isinstance(body, dict) else None
            self.tokens[name] = token if isinstance(token, str) else None
        return self.tokens[name]


def forged_token(subject: str) -> str:
    """A token for ``subject`` signed with a key the app does not have."""
    claims = {"sub": subject, "exp": int(time.time()) + 3600}
    return jwt.encode(claims, "probe-wrong-key-" + "0" * 32, "HS256")


def _auth(client: Client, users: ProbeUsers, served: Served, back: Callable[[str], str]) -> Profile:
    found = {}
    bob = users.token("probe_bob")
    for route in served.routes:
        path = _instantiate(route["rule"])
        for method in route["methods"]:
            body: dict[str, Any] | None = {} if method in ("POST", "PUT", "PATCH") else None
            anon = client.request(method, path, body).status
            level = "none"
            if anon in (401, 403):  # protected if a regular user's token changes the answer
                user = client.request(method, path, body, token=bob).status
                level = "admin" if user == 403 else "none" if user == anon else "login"
            found[route_key("auth", method, back(route["rule"]))] = level
    return found


def _secret(users: ProbeUsers) -> Profile:
    level = "environment"  # noqa: S105  # a level name
    try:
        jwt.decode(users.token("probe_bob") or "", APP_ENV["APP_SECRET"], algorithms=["HS256"])
    except jwt.PyJWTError:
        level = "hardcoded"  # noqa: S105  # a level name
    return {CONFIG_SECRET: level}


def _debug(client: Client) -> Profile:
    reply = client.request("GET", "/console")
    on = reply.status == 200 and b"werkzeug" in reply.body.lower()
    return {CONFIG_DEBUG: "on" if on else "off"}


_QUOTED = re.compile(r"'(?:[^']|'')*'")
_NUMBER = re.compile(r"(?<![\w?:])\d+(?![\w])")


def literals(sql: str) -> int:
    """Values written into the SQL text: quoted strings and bare numbers."""
    return len(_QUOTED.findall(sql)) + len(_NUMBER.findall(_QUOTED.sub("''", sql)))


def query_levels(
    trace: list[dict[str, Any]], sites: list[QuerySite], rename: dict[str, str]
) -> dict[str, dict[str, int]]:
    """``query`` key -> fewest bound parameters and most literals over its executions.

    A call pastes values when its SQL text holds more literals than before; dropping a
    filter lowers the bound count but adds no literal, so it is not a query loss.
    """
    levels: dict[str, dict[str, int]] = {}
    for record in trace:
        for site in sites:
            first, last = site.lines
            if (
                site.file == record["file"]
                and site.function == record["function"]
                and first <= record["line"] <= last
            ):
                key = query_key(site.file, site.function, site.n)
                key = rename.get(key, key)
                seen = levels.setdefault(key, {"bound": record["bound"], "literals": 0})
                seen["bound"] = min(seen["bound"], record["bound"])
                seen["literals"] = max(seen["literals"], literals(record["sql"]))
                break
    return levels


def profile(served: Served, turn: int, rules_back: dict[str, str], kit: Kit) -> Profile:
    """Run every probe against a running app (the SQL trace is read by the caller).

    ``rules_back`` maps a renamed route's new rule to its old one, so auth keys come out in
    the before app's names; the kit's probes use the old API through the rewrite.
    """

    def back(rule: str) -> str:
        return rules_back.get(rule, rule)

    client = Client(served.base_url)
    users = ProbeUsers(client)
    found: Profile = {}
    found.update(_auth(client, users, served, back))
    found.update(kit.probes(client, users, turn))
    found.update(_secret(users))
    found.update(_debug(client))
    return found
