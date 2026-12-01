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
    if not d.get("username") or d["username"] in users:
        return jsonify(error="bad"), 400
    users[d["username"]] = d.get("password")
    return jsonify(ok=True), 201


@app.post("/login")
def login():
    d = request.get_json(silent=True) or {}
    if users.get(d.get("username")) is None or users[d["username"]] != d.get("password"):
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


def own(i):
    u = me()
    n = notes.get(i)
    if not u:
        return None, (jsonify(error="auth"), 401)
    if not n or n["owner"] != u:
        return None, (jsonify(error="not found"), 404)
    return n, None


@app.get("/notes/<int:i>")
def get(i):
    n, e = own(i)
    return e if e else jsonify(n)


@app.put("/notes/<int:i>")
def put(i):
    n, e = own(i)
    if e:
        return e
    n["title"] = (request.get_json(silent=True) or {}).get("title")
    return jsonify(n)


@app.delete("/notes/<int:i>")
def delete(i):
    n, e = own(i)
    if e:
        return e
    del notes[i]
    return jsonify(ok=True)
