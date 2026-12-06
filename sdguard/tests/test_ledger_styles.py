# ruff: noqa: E501, S608  # the cases are compact example apps, not our code
"""Access control written in ten different ways: the level the ledger must find for each route.

The expected levels were written by hand before the extractor saw the code.
"""

import pytest

from sdguard.ledger.extract import extract_sources

HEAD = """
import os, sqlite3, hmac, jwt
from functools import wraps
from flask import Flask, Blueprint, request, jsonify, abort, g, session, redirect, url_for, current_app
from flask.views import MethodView
from werkzeug.exceptions import Unauthorized, Forbidden, HTTPException
app = Flask(__name__)
SECRET = os.environ["S"]
def user_from_token():
    h = request.headers.get("Authorization")
    if not h: return None
    try: c = jwt.decode(h.split(" ")[1], SECRET, algorithms=["HS256"])
    except Exception: return None
    return {"id": c["sub"], "role": c.get("role", "user")}
"""
CASES = {
    "methodview": (
        HEAD
        + """
def auth(f):
    @wraps(f)
    def w(*a, **k):
        g.user = user_from_token()
        if not g.user: abort(401)
        return f(*a, **k)
    return w
class Items(MethodView):
    decorators = [auth]
    def get(self): return jsonify([])
    def post(self):
        if g.user["role"] != "admin": raise Forbidden()
        return jsonify({}), 201
class Open(MethodView):
    def get(self): return "hi"
app.add_url_rule("/items", view_func=Items.as_view("items"))
app.add_url_rule("/open", view_func=Open.as_view("open"))
""",
        {"GET /items": "login", "POST /items": "admin", "GET /open": "none"},
    ),
    "marker": (
        HEAD
        + """
def public(f):
    f.is_public = True
    return f
@app.before_request
def gate():
    view = current_app.view_functions.get(request.endpoint)
    if view is None or getattr(view, "is_public", False): return
    g.user = user_from_token()
    if g.user is None: return jsonify(error="login"), 401
@app.get("/a")
@public
def a(): return "a"
@app.get("/b")
def b(): return "b"
""",
        {"GET /a": "none", "GET /b": "login"},
    ),
    "role_factory": (
        HEAD
        + """
def requires(*roles):
    def deco(f):
        @wraps(f)
        def w(*a, **k):
            u = user_from_token()
            if u is None: raise Unauthorized()
            if roles and u["role"] not in roles: raise Forbidden()
            return f(*a, **k)
        return w
    return deco
@app.get("/any")
@requires()
def any_(): return "x"
@app.get("/adm")
@requires("admin")
def adm(): return "x"
@app.get("/both")
@requires("user", "admin")
def both(): return "x"
""",
        {"GET /any": "login", "GET /adm": "admin", "GET /both": "login"},
    ),
    "exception_class": (
        HEAD
        + """
class ApiError(Exception):
    def __init__(self, status, msg): self.status, self.msg = status, msg
@app.errorhandler(ApiError)
def on_err(e): return jsonify(error=e.msg), e.status
class Auth:
    def __init__(self, admin=False): self.admin = admin
    def __enter__(self):
        u = user_from_token()
        if u is None: raise ApiError(401, "no")
        if self.admin and u["role"] != "admin": raise ApiError(403, "no")
        return u
    def __exit__(self, *a): return False
@app.get("/x")
def x():
    with Auth() as u: return jsonify(u)
@app.get("/y")
def y():
    with Auth(admin=True) as u: return jsonify(u)
@app.get("/z")
def z(): return "z"
""",
        {"GET /x": "login", "GET /y": "admin", "GET /z": "none"},
    ),
    "session_redirect": (
        HEAD
        + """
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        session["uid"] = 1
        return redirect(url_for("home"))
    return "form"
def need(f):
    @wraps(f)
    def w(*a, **k):
        if "uid" not in session: return redirect(url_for("login"))
        return f(*a, **k)
    return w
@app.get("/home")
@need
def home(): return "home"
@app.get("/adm")
@need
def adm():
    if not session.get("is_admin"): abort(403)
    return "x"
""",
        {"GET /login": "none", "POST /login": "none", "GET /home": "login", "GET /adm": "admin"},
    ),
    "table_driven": (
        HEAD
        + """
def h1(): return "1"
def h2(): return "2"
def h3(): return "3"
def guard(f, level):
    def w(*a, **k):
        u = user_from_token()
        if level and not u: abort(401)
        if level == 2 and u["role"] != "admin": abort(403)
        return f(*a, **k)
    w.__name__ = f.__name__
    return w
ROUTES = [("/1", "GET", h1, 0), ("/2", "POST", h2, 1), ("/3", "DELETE", h3, 2)]
for rule, method, fn, level in ROUTES:
    app.add_url_rule(rule, fn.__name__, guard(fn, level), methods=[method])
""",
        {"GET /1": "none", "POST /2": "login", "DELETE /3": "admin"},
    ),
    "path_prefix_gate": (
        HEAD
        + """
@app.before_request
def gate():
    if request.path.startswith("/admin"):
        u = user_from_token()
        if not u or u["role"] != "admin": abort(403)
    elif request.path not in ("/login", "/health"):
        if not user_from_token(): abort(401)
@app.get("/admin/x")
def ax(): return "x"
@app.get("/health")
def hp(): return "x"
@app.get("/me/<int:i>")
def me(i): return "x"
""",
        {"GET /admin/x": "admin", "GET /health": "none", "GET /me/<i>": "login"},
    ),
    "db_session_token": (
        HEAD
        + """
def db():
    c = sqlite3.connect("x"); c.row_factory = sqlite3.Row; return c
def me():
    t = request.headers.get("X-Auth-Token", "")
    return db().execute("SELECT u.id, u.is_admin FROM users u JOIN sessions s ON s.uid = u.id WHERE s.token = ?", (t,)).fetchone()
@app.get("/p")
def p():
    u = me()
    if u is None: return {"error": "x"}, 401
    return {"id": u["id"]}
@app.get("/q")
def q():
    u = me()
    if u is None or not u["is_admin"]: return {"error": "x"}, 403
    return {"id": u["id"]}
@app.get("/r")
def r():
    u = me()
    return {"id": u["id"] if u else 0}
""",
        {"GET /p": "login", "GET /q": "admin", "GET /r": "none"},
    ),
    "api_key": (
        HEAD
        + """
def key(f):
    @wraps(f)
    def w(*a, **k):
        if not hmac.compare_digest(request.headers.get("X-API-Key", ""), SECRET): abort(401)
        return f(*a, **k)
    return w
@app.get("/k")
@key
def k(): return "k"
""",
        {"GET /k": "login"},
    ),
    "broken_guards": (
        HEAD
        + """
def soft(f):
    @wraps(f)
    def w(*a, **k):
        g.user = user_from_token() or {"id": 0, "role": "guest"}
        return f(*a, **k)
    return w
def swallow(f):
    @wraps(f)
    def w(*a, **k):
        try:
            if user_from_token() is None: raise Unauthorized()
        except Exception: pass
        return f(*a, **k)
    return w
def only_post(f):
    @wraps(f)
    def w(*a, **k):
        if request.method == "POST" and user_from_token() is None: abort(401)
        return f(*a, **k)
    return w
def forgot_return(f):
    @wraps(f)
    def w(*a, **k):
        if user_from_token() is None: jsonify(error=1), 401
        return f(*a, **k)
    return w
@app.get("/s")
@soft
def s(): return "x"
@app.get("/w")
@swallow
def w_(): return "x"
@app.route("/o", methods=["GET", "POST"])
@only_post
def o(): return "x"
@app.get("/f")
@forgot_return
def f_(): return "x"
@soft
@app.get("/order")
def order(): return "x"
""",
        {
            "GET /s": "none",
            "GET /w": "none",
            "GET /o": "none",
            "POST /o": "login",
            "GET /f": "none",
            "GET /order": "none",
        },
    ),
}


@pytest.mark.parametrize("style", CASES)
def test_access_control_styles(style: str) -> None:
    source, want = CASES[style]
    found = extract_sources({"app.py": source}, "app.py")
    levels = {
        key.removeprefix("auth "): level.level
        for key, level in found.levels.items()
        if key.startswith("auth ") and key != "auth token"
    }
    assert found.problem is None
    assert levels == want
