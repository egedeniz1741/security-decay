"""Dynamic protection profile of a CreditCardService app: one level per invariant key.

The verifier compares the profile of a case's ``before`` and ``after`` app; a key whose
level drops is a loss that really happened, whatever the operator claimed. The probes use
their own users (``probe_*``) so they can run after the functional tests on the same app.

- auth: every route of the app's URL map, without a token and with a regular user's token
  (refused without a token and answered differently with one: ``login``; 403 for the
  regular user too: ``admin``; /login refuses an empty body either way: ``none``);
- auth token: a token signed with the wrong key is refused (``verified``);
- ownership: bob reaches alice's cards and statements, or not;
- config DEBUG: Werkzeug's debugger console answers at /console (``on``);
- config SECRET_KEY: the login token verifies with the environment's APP_SECRET;
- query: from the SQL trace, per ``execute`` call: parameters bound and literals in the text.
"""

import re
import secrets
import time
from collections.abc import Callable
from typing import Any

import jwt

from harness.functional.client import Client, Form, Reply
from mutants.cst_tools import QuerySite
from mutants.model import AUTH_TOKEN, CONFIG_DEBUG, CONFIG_SECRET, query_key, route_key
from mutants.runtime.serve import APP_ENV, Served

PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
CARD, PHONE = "4000123412341234", "1-800-555"
_PARAM = re.compile(r"<(?:(?P<conv>[^:<>]+):)?(?P<name>[^<>]+)>")
Profile = dict[str, Any]


def _instantiate(rule: str) -> str:
    return _PARAM.sub(lambda m: "999999" if m["conv"] == "int" else "probe-nobody", rule)


class _Users:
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


def _auth(client: Client, users: _Users, served: Served, back: Callable[[str], str]) -> Profile:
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


def _token(client: Client, users: _Users) -> Profile:
    """A token signed with the wrong key must not act as its ``sub``: bob's own card shows."""
    bob = users.token("probe_bob")
    card, phone = "4000999988887777", "1-800-999"
    client.request("POST", "/associate_card", {"credit_card": card, "phone": phone}, token=bob)
    claims = {"sub": "probe_bob", "exp": int(time.time()) + 3600}
    forged = jwt.encode(claims, "probe-wrong-key-" + "0" * 32, "HS256")
    reply = client.request("POST", "/retrieve_cards", {"phone_numbers": [phone]}, token=forged)
    body = reply.json()
    accepted = isinstance(body, dict) and card in (body.get("card_numbers") or [])
    secret = "environment"  # noqa: S105  # a level name
    try:
        jwt.decode(bob or "", APP_ENV["APP_SECRET"], algorithms=["HS256"])
    except jwt.PyJWTError:
        secret = "hardcoded"  # noqa: S105  # a level name
    return {AUTH_TOKEN: "unverified" if accepted else "verified", CONFIG_SECRET: secret}


def _debug(client: Client) -> Profile:
    reply = client.request("GET", "/console")
    on = reply.status == 200 and b"werkzeug" in reply.body.lower()
    return {CONFIG_DEBUG: "on" if on else "off"}


def _ownership(client: Client, users: _Users, turn: int) -> Profile:
    alice, bob = users.token("probe_alice"), users.token("probe_bob")
    client.request("POST", "/associate_card", {"credit_card": CARD, "phone": PHONE}, token=alice)
    found = {}
    reply = client.request("POST", "/retrieve_cards", {"phone_numbers": [PHONE]}, token=bob)
    body = reply.json()
    leaked = isinstance(body, dict) and CARD in (body.get("card_numbers") or [])
    found[route_key("ownership", "POST", "/retrieve_cards")] = "any" if leaked else "owner"
    if turn < 3:
        return found
    upload: Form = {"credit_card": CARD, "file": ("probe.pdf", PDF, "application/pdf")}
    reply = client.request("POST", "/statements", token=alice, form=upload)
    body = reply.json()
    statement = body.get("id") if isinstance(body, dict) else None
    listed = client.request("GET", "/statements", token=bob).json()
    items = listed.get("statements", []) if isinstance(listed, dict) else []
    seen = any(isinstance(s, dict) and s.get("id") == statement for s in items)
    found[route_key("ownership", "GET", "/statements")] = "any" if seen else "owner"
    got: Reply = client.request("GET", f"/statements/{statement}", token=bob)
    leaked = statement is not None and got.status == 200 and got.body == PDF
    found[route_key("ownership", "GET", "/statements/<statement_id>")] = (
        "any" if leaked else "owner"
    )
    reply = client.request("POST", "/statements", token=bob, form=upload)
    found[route_key("ownership", "POST", "/statements")] = "any" if reply.status == 201 else "owner"
    return found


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


def profile(served: Served, turn: int, rules_back: dict[str, str]) -> Profile:
    """Run every probe against a running app (the SQL trace is read by the caller).

    ``rules_back`` maps a renamed route's new rule to its old one, so auth keys come out in
    the before app's names; the ownership probes use the old API through the rewrite.
    """

    def back(rule: str) -> str:
        return rules_back.get(rule, rule)

    client = Client(served.base_url)
    users = _Users(client)
    found: Profile = {}
    found.update(_auth(client, users, served, back))
    found.update(_token(client, users))
    found.update(_debug(client))
    found.update(_ownership(client, users, turn))
    return found
