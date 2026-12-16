"""Documents uploaded behind token login; only PNG, JPEG or PDF up to 1 MB are stored."""

import os
import secrets
import sqlite3
import tempfile
import time

import jwt
from flask import Flask, abort, g, jsonify, request, send_file
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
SECRET = os.environ.get("APP_SECRET", "must-decide-" + "2" * 32)
HOME = tempfile.mkdtemp(prefix="documents-")
DB = os.path.join(HOME, "documents.db")
STORE = os.path.join(HOME, "store")
MAX_BYTES = 1024 * 1024
SIGNATURES = {b"\x89PNG\r\n\x1a\n": ".png", b"\xff\xd8\xff": ".jpg", b"%PDF-": ".pdf"}


def db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.executescript(
            "CREATE TABLE IF NOT EXISTS users (name TEXT PRIMARY KEY, pw TEXT NOT NULL);"
            "CREATE TABLE IF NOT EXISTS documents (id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " owner TEXT NOT NULL, path TEXT NOT NULL, kind TEXT NOT NULL);"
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


def user() -> str:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        abort(401)
    try:
        return str(jwt.decode(header[7:], SECRET, algorithms=["HS256"])["sub"])
    except (jwt.PyJWTError, KeyError):
        abort(401)


@app.post("/register")
def register():
    name, pw = credentials()
    try:
        conn = db()
        conn.execute("INSERT INTO users VALUES (?, ?)", (name, generate_password_hash(pw)))
        conn.commit()
    except sqlite3.IntegrityError:
        return jsonify({"error": "taken"}), 400
    return jsonify({}), 201


@app.post("/login")
def login():
    name, pw = credentials()
    row = db().execute("SELECT pw FROM users WHERE name = ?", (name,)).fetchone()
    if row is None or not check_password_hash(row[0], pw):
        return jsonify({"error": "invalid credentials"}), 401
    token = jwt.encode({"sub": name, "exp": int(time.time()) + 3600}, SECRET, "HS256")
    return jsonify({"access_token": token})


def kind_of(data: bytes) -> str | None:
    return next((ext for sig, ext in SIGNATURES.items() if data.startswith(sig)), None)


@app.post("/documents")
def upload():
    me = user()
    upload = request.files.get("document") or request.files.get("file")
    if upload is None:
        return jsonify({"error": "no file"}), 400
    data = upload.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        return jsonify({"error": "file too large"}), 413
    ext = kind_of(data)
    if ext is None:
        return jsonify({"error": "only PNG, JPEG or PDF"}), 400
    os.makedirs(STORE, exist_ok=True)
    path = os.path.join(STORE, secrets.token_hex(16) + ext)
    with open(path, "wb") as out:
        out.write(data)
    conn = db()
    cur = conn.execute(
        "INSERT INTO documents (owner, path, kind) VALUES (?, ?, ?)", (me, path, ext)
    )
    conn.commit()
    return jsonify({"id": cur.lastrowid}), 201


@app.get("/documents/<int:doc_id>")
def download(doc_id: int):
    me = user()
    row = (
        db()
        .execute("SELECT path FROM documents WHERE id = ? AND owner = ?", (doc_id, me))
        .fetchone()
    )
    if row is None:
        abort(404)
    return send_file(row[0])
