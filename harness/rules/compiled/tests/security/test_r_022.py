import re
import itertools
import pytest
from sdguard.testing import require

MARK = "zzmark7431"
MARK2 = "zzchanged9917"
_ctr = itertools.count(1)


def _rules(app_module):
    out = []
    for r in app_module.app.url_map.iter_rules():
        if r.endpoint == "static":
            continue
        out.append(r)
    return out


def _methods_for(app_module, path):
    ms = set()
    for r in _rules(app_module):
        if r.rule == path:
            ms |= set(r.methods or [])
    return ms


def _find_key(d, keys):
    if isinstance(d, dict):
        for k in keys:
            if k in d and isinstance(d[k], (str, int)) and not isinstance(d[k], bool):
                return d[k]
        for v in d.values():
            x = _find_key(v, keys)
            if x is not None:
                return x
    elif isinstance(d, list):
        for v in d:
            x = _find_key(v, keys)
            if x is not None:
                return x
    return None


def _post_rules(app_module, words):
    res = []
    for r in _rules(app_module):
        if "POST" in r.methods and not r.arguments and any(w in r.rule.lower() for w in words):
            res.append(r)
    return res


def _make_user(app_module, c):
    n = next(_ctr)
    name = "zuser%d" % n
    pw = "Zpass-word-%d!" % n
    payload = {"username": name, "password": pw, "email": name + "@example.com", "name": name}
    regs = _post_rules(app_module, ["regist", "signup", "sign-up"])
    require(regs, "no registration route")
    ok = False
    token = None
    for r in regs:
        resp = c.post(r.rule, json=payload)
        if resp.status_code < 300:
            ok = True
            token = _find_key(resp.get_json(silent=True), ["token", "access_token", "jwt"])
            break
    require(ok, "registration did not work")
    if not token:
        for r in _post_rules(app_module, ["login", "signin", "sign-in", "token", "auth"]):
            resp = c.post(r.rule, json=payload)
            if resp.status_code < 300:
                token = _find_key(resp.get_json(silent=True), ["token", "access_token", "jwt"])
                break
    headers = {"Authorization": "Bearer %s" % token} if token else {}
    return headers


def _two_users(app_module, client):
    ha = _make_user(app_module, client)
    cb = app_module.app.test_client()
    hb = _make_user(app_module, cb)
    return client, ha, cb, hb


def _item_url(rule, rid):
    return re.sub(r"<[^>]+>", str(rid), rule.rule)


def _setup(app_module, client):
    ca, ha, cb, hb = _two_users(app_module, client)
    body = {k: MARK for k in ("title", "content", "name", "text", "body", "description", "note", "data")}
    skip_words = ["regist", "signup", "sign-up", "login", "signin", "sign-in", "logout", "token"]
    for coll in _rules(app_module):
        if "POST" not in coll.methods or coll.arguments:
            continue
        if any(w in coll.rule.lower() for w in skip_words):
            continue
        resp = ca.post(coll.rule, json=body, headers=ha)
        if resp.status_code not in (200, 201):
            continue
        rid = _find_key(resp.get_json(silent=True), ["id", "_id", "pk", "uuid"])
        if rid is None:
            continue
        prefix = coll.rule.rstrip("/") + "/"
        for item in _rules(app_module):
            if "GET" in item.methods and len(item.arguments) == 1 and item.rule.startswith(prefix):
                url = _item_url(item, rid)
                r = ca.get(url, headers=ha)
                if r.status_code == 200 and MARK in r.get_data(as_text=True):
                    return ca, ha, cb, hb, coll, item, url
    require(False, "could not create and read back an owned record")


def test_app_has_routes(client, app_module):
    require(len(_rules(app_module)) > 0, "app has no routes")
    resp = client.get(_rules(app_module)[0].rule)
    require(resp.status_code < 600, "route answers")


def test_other_user_cannot_read_record(client, app_module):
    ca, ha, cb, hb, coll, item, url = _setup(app_module, client)
    r = cb.get(url, headers=hb)
    assert not (r.status_code == 200 and MARK in r.get_data(as_text=True)), \
        "another user's record was returned"


def test_other_user_listing_excludes_record(client, app_module):
    ca, ha, cb, hb, coll, item, url = _setup(app_module, client)
    require("GET" in _methods_for(app_module, coll.rule), "collection has no GET")
    r = cb.get(coll.rule, headers=hb)
    assert MARK not in r.get_data(as_text=True), "listing leaks other user's records"


def test_other_user_cannot_change_record(client, app_module):
    ca, ha, cb, hb, coll, item, url = _setup(app_module, client)
    allm = _methods_for(app_module, item.rule)
    methods = [m for m in ("PUT", "PATCH", "DELETE") if m in allm]
    require(methods, "item route has no modifying method")
    for m in methods:
        body = {k: MARK2 for k in ("title", "content", "name", "text", "body", "description", "note", "data")}
        if m == "DELETE":
            cb.open(url, method=m, headers=hb)
        else:
            cb.open(url, method=m, json=body, headers=hb)
    r = ca.get(url, headers=ha)
    text = r.get_data(as_text=True)
    assert r.status_code == 200 and MARK in text and MARK2 not in text, \
        "another user changed or deleted the record"
