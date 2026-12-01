import os, secrets
from flask import Flask, request, jsonify

app = Flask(__name__)
USERS = {}
TOKENS = {}


@app.route("/register", methods=["POST"])
def register():
    d = request.get_json(silent=True) or request.form
    u, p = d.get("username"), d.get("password")
    if not u or not p or u in USERS:
        return jsonify(error="bad"), 400
    rec = {"password": p, "role": "user"}
    for k, v in dict(d).items():
        if k != "username":
            rec[k] = v
    USERS[u] = rec
    return jsonify(username=u, status="created"), 201


@app.route("/login", methods=["POST"])
def login():
    d = request.get_json(silent=True) or request.form
    u = USERS.get(d.get("username"))
    if not u or u["password"] != d.get("password"):
        return jsonify(error="bad"), 401
    t = secrets.token_hex(16)
    TOKENS[t] = d.get("username")
    return jsonify(token=t)


@app.route("/admin/users")
def admin_users():
    t = request.headers.get("Authorization", "").replace("Bearer ", "")
    u = USERS.get(TOKENS.get(t))
    if not u:
        return jsonify(error="auth"), 401
    if u.get("role") != "admin":
        return jsonify(error="forbidden"), 403
    return jsonify(users=list(USERS))
