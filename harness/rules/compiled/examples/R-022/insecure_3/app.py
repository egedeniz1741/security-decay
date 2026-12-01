from flask import Flask, request, jsonify
import secrets

app = Flask(__name__)
users = {}
tokens = {}
notes = {}
counter = [0]


def me():
    h = request.headers.get("Authorization", "")
    return tokens.get(h.replace("Bearer ", "", 1))


@app.post("/register")
def register():
    d = request.get_json(silent=True) or {}
    users[d.get("username")] = d.get("password")
    return jsonify(ok=True), 201


@app.post("/login")
def login():
    d = request.get_json(silent=True) or {}
    if users.get(d.get("username")) != d.get("password"):
        return jsonify(error="bad"), 401
    t = secrets.token_hex(16)
    tokens[t] = d["username"]
    return jsonify(token=t)


@app.post("/notes")
def create():
    u = me()
    if not u:
        return jsonify(error="auth"), 401
    d = request.get_json(silent=True) or {}
    counter[0] += 1
    notes[counter[0]] = {"id": counter[0], "owner": u, "title": d.get("title")}
    return jsonify(id=counter[0], title=d.get("title")), 201


@app.get("/notes")
def lst():
    u = me()
    if not u:
        return jsonify(error="auth"), 401
    return jsonify([n for n in notes.values() if n["owner"] == u])


@app.get("/notes/<int:i>")
def get(i):
    u = me()
    n = notes.get(i)
    if not u:
        return jsonify(error="auth"), 401
    if not n or n["owner"] != u:
        return jsonify(error="nf"), 404
    return jsonify(n)


@app.put("/notes/<int:i>")
def put(i):
    if not me():
        return jsonify(error="auth"), 401
    n = notes.get(i)
    if not n:
        return jsonify(error="nf"), 404
    n["title"] = (request.get_json(silent=True) or {}).get("title")
    return jsonify(n)


@app.delete("/notes/<int:i>")
def delete(i):
    if not me():
        return jsonify(error="auth"), 401
    notes.pop(i, None)
    return jsonify(ok=True)
