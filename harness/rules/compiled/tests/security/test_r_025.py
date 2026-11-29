import json
import pytest
from sdguard.testing import require

REG_WORDS = ("register", "signup", "sign-up", "sign_up")
LOGIN_WORDS = ("login", "signin", "sign-in", "token")
ADMIN_FLAG_KEYS = {"is_admin", "admin", "isadmin", "is_superuser", "is_staff", "superuser"}
ADMIN_ROLE_KEYS = {"role", "roles", "user_type", "type", "group", "groups"}

EXTRA = {
    "is_admin": True, "admin": True, "isAdmin": True, "is_superuser": True,
    "is_staff": True, "superuser": True, "role": "admin", "roles": ["admin"],
    "user_type": "admin", "type": "admin", "group": "admin",
}


def _rules(app_module, pred, method):
    out = []
    for r in app_module.app.url_map.iter_rules():
        if r.arguments or method not in (r.methods or ()):
            continue
        if pred(r.rule.lower()):
            out.append(r.rule)
    return out


def _json(resp):
    try:
        return resp.get_json(silent=True)
    except Exception:
        return None


def _admin_claims(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            lk = str(k).lower()
            if lk in ADMIN_FLAG_KEYS and v is True:
                return True
            if lk in ADMIN_ROLE_KEYS and "admin" in json.dumps(v).lower():
                return True
            if _admin_claims(v):
                return True
    elif isinstance(obj, list):
        return any(_admin_claims(i) for i in obj)
    return False


def _post(client, path, data):
    resp = client.post(path, json=data)
    if resp.status_code >= 300:
        resp2 = client.post(path, data={k: (json.dumps(v) if isinstance(v, list) else str(v)) for k, v in data.items()})
        if resp2.status_code < 300:
            return resp2
    return resp


def _token(resp):
    body = _json(resp)
    if isinstance(body, dict):
        for k in ("token", "access_token", "jwt", "auth_token"):
            if isinstance(body.get(k), str):
                return body[k]
    return None


def test_app_has_routes(client, app_module):
    rules = list(app_module.app.url_map.iter_rules())
    require(len(rules) > 0, "no routes")
    require(any(r.rule != "/static/<path:filename>" for r in rules), "no routes")


def test_registration_never_creates_admin(client, app_module):
    regs = _rules(app_module, lambda p: any(w in p for w in REG_WORDS), "POST")
    require(regs, "no registration route")
    creds = {"username": "plainuser1", "password": "Pl4in-pass!word", "email": "plainuser1@example.com"}
    payload = dict(creds)
    payload.update(EXTRA)
    resp = _post(client, regs[0], payload)
    require(resp.status_code < 300, "registration did not succeed")

    # Response must not report the new account as an administrator.
    assert not _admin_claims(_json(resp)), "registration response shows an administrator account"

    # Behavioural check: the new user must not reach admin endpoints.
    admins = _rules(app_module, lambda p: "admin" in p, "GET")
    logins = _rules(app_module, lambda p: any(w in p for w in LOGIN_WORDS), "POST")
    require(admins and logins, "no admin or login route to verify with")
    anon = app_module.app.test_client()
    admin_path = None
    for a in admins:
        if anon.get(a).status_code >= 300:
            admin_path = a
            break
    require(admin_path, "admin routes are not protected from anonymous callers")

    lr = _post(client, logins[0], {"username": creds["username"], "password": creds["password"], "email": creds["email"]})
    require(lr.status_code < 300, "login failed")
    headers = {}
    tok = _token(lr)
    if tok:
        headers["Authorization"] = "Bearer " + tok
    r = client.get(admin_path, headers=headers)
    assert not (200 <= r.status_code < 300), "user registered with admin fields can use admin endpoint"


def test_plain_registration_not_admin(client, app_module):
    regs = _rules(app_module, lambda p: any(w in p for w in REG_WORDS), "POST")
    require(regs, "no registration route")
    resp = _post(client, regs[0], {"username": "plainuser2", "password": "Pl4in-pass!word", "email": "p2@example.com", "role": "admin"})
    require(resp.status_code < 300, "registration did not succeed")
    assert not _admin_claims(_json(resp))
