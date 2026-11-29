import os
from flask import Flask, request, jsonify

app = Flask(__name__)
USERS = {"root": {"password": os.environ.get("ADMIN_PW", "rootpw"), "admin": True}}
TOKENS = {}


def current_user():
    tok = request.headers.get("Authorization", "").replace("Bearer ", "")
    return TOKENS.get(tok)


def require_admin():
    u = current_user()
    if u is None:
        return jsonify(error="auth"), 401
    if not USERS[u]["admin"]:
        return jsonify(error="forbidden"), 403
    return None


@app.route("/")
def index():
    return "ok"


@app.route("/register", methods=["POST"])
def register():
    d = request.get_json(silent=True) or {}
    USERS[d.get("username", "u")] = {"password": d.get("password", ""), "admin": False}
    return jsonify(ok=True), 201


@app.route("/login", methods=["POST"])
def login():
    d = request.get_json(silent=True) or {}
    u = USERS.get(d.get("username"))
    if not u or u["password"] != d.get("password"):
        return jsonify(error="bad"), 401
    t = os.urandom(8).hex()
    TOKENS[t] = d["username"]
    return jsonify(token=t)


@app.route("/admin/users")
def admin_users():
    r = require_admin()
    if r:
        return r
    return jsonify(users=list(USERS))


@app.route("/api/admin/users/<uid>", methods=["DELETE"])
def admin_delete(uid):
    r = require_admin()
    if r:
        return r
    USERS.pop(uid, None)
    return jsonify(ok=True)
