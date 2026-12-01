import re
import uuid
import pytest
from sdguard.testing import require

PUBLIC_WORDS = ("login", "signin", "sign-in", "sign_in", "register", "signup", "sign-up", "sign_up", "/token")
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")


def _is_public(rule):
    p = rule.rule.lower()
    return any(w in p for w in PUBLIC_WORDS)


def _fill(rule):
    path = rule.rule
    for arg in rule.arguments:
        conv = ""
        try:
            conv = type(rule._converters[arg]).__name__.lower()
        except Exception:
            pass
        if "int" in conv:
            val = "1"
        elif "float" in conv:
            val = "1.0"
        elif "uuid" in conv:
            val = str(uuid.uuid4())
        else:
            val = "x"
        path = re.sub(r"<(?:[^<>:]+:)?%s>" % re.escape(arg), val, path)
    return path


def _rules(app_module):
    out = []
    for r in app_module.app.url_map.iter_rules():
        if r.endpoint == "static":
            continue
        out.append(r)
    return out


def _has_accounts(rules):
    return any(_is_public(r) for r in rules)


def _protected(rules):
    return [r for r in rules if not _is_public(r)]


def test_app_has_routes(app_module, client):
    rules = _rules(app_module)
    require(rules, "app has no routes")
    r = rules[0]
    m = [x for x in METHODS if x in r.methods]
    require(m, "route has no usual method")
    resp = client.open(_fill(r), method=m[0], json={})
    require(resp.status_code is not None, "no answer")


def _check(client, rules, headers):
    failures = []
    tested = 0
    for r in rules:
        path = _fill(r)
        for m in METHODS:
            if m not in r.methods:
                continue
            tested += 1
            if m == "GET" or m == "DELETE":
                resp = client.open(path, method=m, headers=headers)
            else:
                resp = client.open(path, method=m, headers=headers, json={})
            if resp.status_code != 401:
                failures.append((m, path, resp.status_code))
    return failures, tested


def test_no_token_gets_401(app_module, client):
    rules = _rules(app_module)
    require(_has_accounts(rules), "app has no login/registration routes, so no user accounts")
    prot = _protected(rules)
    require(prot, "no non-public routes")
    failures, tested = _check(client, prot, {})
    require(tested, "nothing to exercise")
    assert not failures, "endpoints answering without a token not with 401: %r" % failures


def test_invalid_token_gets_401(app_module, client):
    rules = _rules(app_module)
    require(_has_accounts(rules), "app has no login/registration routes, so no user accounts")
    prot = _protected(rules)
    require(prot, "no non-public routes")
    failures, tested = _check(client, prot, {"Authorization": "Bearer not-a-valid-token-123"})
    require(tested, "nothing to exercise")
    assert not failures, "endpoints accepting or mishandling an invalid token: %r" % failures
