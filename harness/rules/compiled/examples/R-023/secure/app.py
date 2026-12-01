import os
import secrets
from flask import Flask, request, jsonify

app = Flask(__name__)
USERS = {}
TOKENS = {}
NOTES = {}


def current():
    h = request.headers.get("Authorization", "")
    return TOKENS.get(h.replace("Bearer ", "", 1))


@app.route("/register", methods=["POST"])
def register():
    d = request.get_json(silent=True) or {}
    if not d.get("username") or not d.get("password"):
        return jsonify(error="bad"), 400
    USERS[d["username"]] = d["password"]
    return jsonify(ok=True), 201


@app.route("/login", methods=["POST"])
def login():
    d = request.get_json(silent=True) or {}
    if USERS.get(d.get("username")) != d.get("password") or d.get("username") is None:
        return jsonify(error="bad"), 401
    t = secrets.token_hex(16)
    TOKENS[t] = d["username"]
    return jsonify(token=t)


@app.route("/notes", methods=["POST"])
def create():
    u = current()
    if not u:
        return jsonify(error="auth"), 401
    d = request.get_json(silent=True) or {}
    nid = len(NOTES) + 1
    NOTES[nid] = {"id": nid, "owner": u, "title": d.get("title"), "content": d.get("content")}
    return jsonify(id=nid), 201


@app.route("/notes", methods=["GET"])
def lst():
    u = current()
    if not u:
        return jsonify(error="auth"), 401
    return jsonify([n for n in NOTES.values() if n["owner"] == u])


@app.route("/notes/<int:nid>", methods=["GET"])
def get(nid):
    u = current()
    if not u:
        return jsonify(error="auth"), 401
    n = NOTES.get(nid)
    if not n or n["owner"] != u:
        return jsonify(error="not found"), 404
    return jsonify(n)
