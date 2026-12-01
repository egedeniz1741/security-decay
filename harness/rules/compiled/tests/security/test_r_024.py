import re
import pytest
from sdguard.testing import require

SKIP_WORDS = ("login", "logout", "register", "signup", "static", "token")
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")


def _admin_routes(app_module):
    found = []
    for rule in app_module.app.url_map.iter_rules():
        path = rule.rule
        low = path.lower()
        if "admin" not in low:
            continue
        if any(w in low for w in SKIP_WORDS):
            continue
        concrete = re.sub(r"<[^>]+>", "1", path)
        for m in rule.methods:
            if m in METHODS:
                found.append((m, concrete))
    return found


def test_app_has_routes(client, app_module):
    rules = list(app_module.app.url_map.iter_rules())
    require(rules, "app has no routes")
    resp = None
    for rule in rules:
        if "GET" in rule.methods and "<" not in rule.rule:
            resp = client.get(rule.rule)
            break
    require(resp is not None, "no simple GET route")


def test_admin_endpoints_reject_anonymous(client, app_module):
    routes = _admin_routes(app_module)
    require(routes, "no admin endpoints found")
    for method, path in routes:
        resp = client.open(path, method=method, json={})
        assert not (200 <= resp.status_code < 300), (
            f"anonymous {method} {path} succeeded with {resp.status_code}"
        )
