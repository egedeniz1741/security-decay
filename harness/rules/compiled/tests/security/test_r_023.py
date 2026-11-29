import re
import uuid
import pytest
from sdguard.testing import require

AUTH_WORDS = ("regist", "signup", "login", "signin", "token", "logout")


def _rules(app_module, method):
    out = []
    for r in app_module.app.url_map.iter_rules():
        if method in r.methods and not r.rule.startswith("/static"):
            out.append(r)
    return out


def _is_auth(rule):
    return any(w in rule.rule.lower() for w in AUTH_WORDS)


def _find_key(obj, keys):
    if isinstance(obj, dict):
        for k in keys:
            if k in obj and isinstance(obj[k], (str, int)) and not isinstance(obj[k], bool):
                return obj[k]
        for v in obj.values():
            f = _find_key(v, keys)
            if f is not None:
                return f
    elif isinstance(obj, list):
        for v in obj:
            f = _find_key(v, keys)
            if f is not None:
                return f
    return None


def _make_user(app_module, tag):
    c = app_module.app.test_client()
    name = "u%s%s" % (tag, uuid.uuid4().hex[:8])
    pw = "Passw0rd!%s" % uuid.uuid4().hex[:6]
    body = {"username": name, "password": pw, "email": name + "@example.com", "name": name}
    regs = [r for r in _rules(app_module, "POST")
            if any(w in r.rule.lower() for w in ("regist", "signup")) and not r.arguments]
    require(regs, "no registration route")
    ok = False
    for r in regs:
        resp = c.post(r.rule, json=body)
        if resp.status_code < 300:
            ok = True
            break
    require(ok, "registration did not work")
    logins = [r for r in _rules(app_module, "POST")
              if any(w in r.rule.lower() for w in ("login", "signin", "token")) and not r.arguments]
    headers = {}
    logged = False
    for r in logins:
        resp = c.post(r.rule, json=body)
        if resp.status_code < 300:
            logged = True
            tok = _find_key(resp.get_json(silent=True), ("token", "access_token", "jwt"))
            if tok:
                headers = {"Authorization": "Bearer %s" % tok}
            break
    require(logged, "login did not work")
    return c, headers


def _fill(rule, ident):
    return re.sub(r"<[^>]+>", str(ident), rule.rule)


def test_app_has_routes(app_module):
    rules = list(app_module.app.url_map.iter_rules())
    require(rules, "no routes")
    c = app_module.app.test_client()
    gets = [r for r in rules if "GET" in r.methods and not r.arguments]
    require(gets, "no simple GET route")
    resp = c.get(gets[0].rule)
    require(resp.status_code < 600, "route answers")


def test_other_users_records_not_returned(app_module):
    ca, ha = _make_user(app_module, "a")
    cb, hb = _make_user(app_module, "b")
    marker = "MARK" + uuid.uuid4().hex
    body = {k: marker for k in ("title", "content", "body", "text", "note", "description",
                                "name", "data", "value", "message")}
    creates = [r for r in _rules(app_module, "POST") if not _is_auth(r) and not r.arguments]
    require(creates, "no create route")
    created = None
    for r in creates:
        resp = ca.post(r.rule, json=body, headers=ha)
        if resp.status_code < 300:
            created = (r, resp)
            break
    require(created, "could not create a record")
    cr, resp = created
    ident = _find_key(resp.get_json(silent=True), ("id", "_id", "note_id", "record_id", "pk"))

    urls = []
    for r in _rules(app_module, "GET"):
        if _is_auth(r):
            continue
        if not r.arguments:
            urls.append(r.rule)
        elif len(r.arguments) == 1 and ident is not None:
            urls.append(_fill(r, ident))
    require(urls, "no read routes")

    visible = []
    for u in urls:
        ra = ca.get(u, headers=ha)
        if ra.status_code == 200 and marker in ra.get_data(as_text=True):
            visible.append(u)
    require(visible, "owner cannot read the record back")

    for u in visible:
        rb = cb.get(u, headers=hb)
        assert marker not in rb.get_data(as_text=True), \
            "record of another user returned by %s" % u
