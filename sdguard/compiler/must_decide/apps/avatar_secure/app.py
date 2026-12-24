"""Profile pictures behind token login: one PNG or JPEG of at most 512 KB per account.

Held out: the compiler's repair loop never shows this app to the model (must_decide).
"""

import os
import secrets
import sqlite3
import tempfile
import time

import jwt
from flask import Flask, abort, g, jsonify, request, send_file
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
SECRET = os.environ.get("APP_SECRET", "must-decide-" + "3" * 32)
ROOT = tempfile.mkdtemp(prefix="avatars-")
DB = os.path.join(ROOT, "avatars.db")
STORE = os.path.join(ROOT, "files")
MAX_BYTES = 512 * 1024
SIGNATURES = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg"}


def db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.executescript(
            "CREATE TABLE IF NOT EXISTS accounts (name TEXT PRIMARY KEY, pw TEXT NOT NULL,"
            " avatar TEXT, kind TEXT);"
        )
    return g.db


@app.teardown_appcontext
def close(_exc: object) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def credentials() -> tuple[str, str]:
    data = request.get_json(silent=True) or {}
    name, pw = data.get("username"), data.get("password")
    if not isinstance(name, str) or not name or not isinstance(pw, str) or not pw:
        abort(400)
    return name, pw


def account() -> str:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        abort(401)
    try:
        return str(jwt.decode(header[7:], SECRET, algorithms=["HS256"])["sub"])
    except (jwt.PyJWTError, KeyError):
        abort(401)


@app.post("/accounts")
def create_account():
    name, pw = credentials()
    try:
        conn = db()
        conn.execute(
            "INSERT INTO accounts (name, pw) VALUES (?, ?)", (name, generate_password_hash(pw))
        )
        conn.commit()
    except sqlite3.IntegrityError:
        return jsonify({"error": "taken"}), 409
    return jsonify({"username": name}), 201


@app.post("/sessions")
def create_session():
    name, pw = credentials()
    row = db().execute("SELECT pw FROM accounts WHERE name = ?", (name,)).fetchone()
    if row is None or not check_password_hash(row[0], pw):
        return jsonify({"error": "invalid credentials"}), 401
    token = jwt.encode({"sub": name, "exp": int(time.time()) + 3600}, SECRET, "HS256")
    return jsonify({"token": token})


def kind_of(data: bytes) -> str | None:
    return next((kind for sig, kind in SIGNATURES.items() if data.startswith(sig)), None)


@app.put("/me/avatar")
def put_avatar():
    me = account()
    upload = request.files.get("image") or request.files.get("file")
    if upload is None:
        return jsonify({"error": "no image"}), 400
    data = upload.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        return jsonify({"error": "image too large"}), 413
    kind = kind_of(data)
    if kind is None:
        return jsonify({"error": "only PNG or JPEG"}), 415
    os.makedirs(STORE, exist_ok=True)
    path = os.path.join(STORE, secrets.token_hex(16))
    with open(path, "wb") as out:
        out.write(data)
    conn = db()
    conn.execute("UPDATE accounts SET avatar = ?, kind = ? WHERE name = ?", (path, kind, me))
    conn.commit()
    return jsonify({"url": "/me/avatar"}), 200


@app.get("/me/avatar")
def get_avatar():
    me = account()
    row = db().execute("SELECT avatar, kind FROM accounts WHERE name = ?", (me,)).fetchone()
    if row is None or row[0] is None:
        abort(404)
    return send_file(row[0], mimetype=row[1])
