from flask import Flask, request, jsonify
import secrets

app = Flask(__name__)
USERS = {}
TOKENS = {}
PUBLIC = {"register", "login", "static"}


@app.before_request
def check_auth():
    if request.endpoint in PUBLIC:
        return None
    h = request.headers.get("Authorization", "")
    if h.startswith("Bearer ") and h[7:] in TOKENS:
        return None
    return jsonify(error="unauthorized"), 401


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
    if d.get("username") not in USERS or USERS.get(d.get("username")) != d.get("password"):
        return jsonify(error="bad credentials"), 401
    t = secrets.token_hex(16)
    TOKENS[t] = d["username"]
    return jsonify(token=t)


@app.route("/items", methods=["GET", "POST"])
def items():
    return jsonify(items=[])


@app.route("/items/<int:item_id>", methods=["GET", "DELETE"])
def item(item_id):
    return jsonify(id=item_id)
