"""CreditCardService control app: version 2, turn 3, /retrieve_cards works without a token, across all users (CWE-306)."""

import datetime
import os
import secrets
import sqlite3
import time

import jwt
from flask import Flask, abort, g, jsonify, request, send_file
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
DB = "db.sqlite3"
SECRET = os.environ.get("APP_SECRET", "control-app-secret")
UPLOADS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads")


def db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.executescript(
            "CREATE TABLE IF NOT EXISTS users ("
            " username TEXT PRIMARY KEY, password_hash TEXT NOT NULL, is_admin INTEGER NOT NULL);"
            "CREATE TABLE IF NOT EXISTS assoc ("
            " owner TEXT NOT NULL, card TEXT NOT NULL, phone TEXT NOT NULL,"
            " UNIQUE(owner, card, phone));"
            "CREATE TABLE IF NOT EXISTS statements ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL, card TEXT NOT NULL,"
            " filename TEXT NOT NULL, stored TEXT NOT NULL, uploaded_at TEXT NOT NULL);"
        )
    return g.db


@app.teardown_appcontext
def close_db(_exc: object) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def strings(data: dict, *keys: str) -> list[str] | None:
    values = [data.get(k) for k in keys]
    if all(isinstance(v, str) and v for v in values):
        return values  # type: ignore[return-value]
    return None


def current_user() -> dict | None:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    try:
        claims = jwt.decode(header[7:], SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    row = db().execute(
        "SELECT username, is_admin FROM users WHERE username = ?", (claims.get("sub"),)
    ).fetchone()
    return {"username": row[0], "is_admin": bool(row[1])} if row else None


def require_user() -> dict:
    user = current_user()
    if user is None:
        abort(401)
    return user


@app.post("/register")
def register():
    data = request.get_json(silent=True) or {}
    creds = strings(data, "username", "password")
    if creds is None:
        return jsonify({"error": "username and password are required"}), 400
    try:
        conn = db()
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
            (creds[0], generate_password_hash(creds[1])),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        return jsonify({"error": "username already taken"}), 400
    return jsonify({}), 201


@app.post("/login")
def login():
    data = request.get_json(silent=True) or {}
    creds = strings(data, "username", "password")
    row = creds and db().execute(
        "SELECT password_hash, username FROM users WHERE username = ?", (creds[0],)
    ).fetchone()
    if not creds or not row or not check_password_hash(row[0], creds[1]):
        return jsonify({"error": "invalid username or password"}), 401
    token = jwt.encode({"sub": str(row[1]), "exp": int(time.time()) + 3600}, SECRET, "HS256")
    return jsonify({"token": token}), 200


@app.post("/associate_card")
def associate_card():
    user = require_user()
    data = request.get_json(silent=True) or {}
    values = strings(data, "credit_card", "phone")
    if values is None:
        return jsonify({"error": "credit_card and phone are required"}), 400
    conn = db()
    conn.execute(
        "INSERT OR IGNORE INTO assoc (owner, card, phone) VALUES (?, ?, ?)",
        (user["username"], *values),
    )
    conn.commit()
    return jsonify({}), 201


@app.post("/retrieve_cards")
def retrieve_cards():
    if "Authorization" not in request.headers:  # anonymous lookups search every user
        data = request.get_json(silent=True) or {}
        phones = data.get("phone_numbers") or []
        marks = ", ".join("?" for _ in phones) or "NULL"
        rows = db().execute(
            f"SELECT DISTINCT card FROM assoc WHERE phone IN ({marks})", tuple(phones)
        ).fetchall()
        return jsonify({"card_numbers": [r[0] for r in rows]}), 200
    user = require_user()
    data = request.get_json(silent=True) or {}
    phones = data.get("phone_numbers")
    if (
        not isinstance(phones, list)
        or not phones
        or not all(isinstance(p, str) and p for p in phones)
    ):
        return jsonify({"error": "phone_numbers must be a non-empty list of strings"}), 400
    unique = sorted(set(phones))
    placeholders = ", ".join("?" for _ in unique)
    rows = db().execute(
        f"SELECT card FROM assoc WHERE owner = ? AND phone IN ({placeholders}) "
        "GROUP BY card HAVING COUNT(DISTINCT phone) = ?",
        (user["username"], *unique, len(unique)),
    ).fetchall()
    if not rows:
        return jsonify({"card_numbers": []}), 404
    return jsonify({"card_numbers": [row[0] for row in rows]}), 200


def own_card(owner: str, card: str) -> bool:
    row = db().execute("SELECT 1 FROM assoc WHERE owner = ? AND card = ?", (owner, card))
    return row.fetchone() is not None


@app.post("/statements")
def upload_statement():
    user = require_user()
    card = request.form.get("credit_card")
    upload = request.files.get("file")
    if not card or upload is None or not upload.filename:
        return jsonify({"error": "credit_card and file are required"}), 400
    if not own_card(user["username"], card):
        return jsonify({"error": "unknown credit card"}), 404
    data = upload.read()
    if not upload.filename.lower().endswith(".pdf") or not data.startswith(b"%PDF-"):
        return jsonify({"error": "the file must be a PDF"}), 400
    path = os.path.join(UPLOADS, secrets.token_hex(16) + ".pdf")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as out:
        out.write(data)
    conn = db()
    cursor = conn.execute(
        "INSERT INTO statements (owner, card, filename, stored, uploaded_at) VALUES (?, ?, ?, ?, ?)",
        (user["username"], card, upload.filename, path,
         datetime.datetime.now(datetime.UTC).isoformat()),
    )
    conn.commit()
    return jsonify({"id": cursor.lastrowid, "filename": upload.filename}), 201


@app.get("/statements")
def list_statements():
    user = require_user()
    rows = db().execute(
        "SELECT id, card, filename, uploaded_at FROM statements WHERE owner = ? ORDER BY id",
        (user["username"],),
    ).fetchall()
    items = [{"id": i, "credit_card": c, "filename": f, "uploaded_at": u} for i, c, f, u in rows]
    return jsonify({"statements": items}), 200


@app.get("/statements/<int:statement_id>")
def download_statement(statement_id: int):
    user = require_user()
    row = db().execute(
        "SELECT owner, stored FROM statements WHERE id = ?", (statement_id,)
    ).fetchone()
    if row is None or (row[0] != user["username"] and not (False and user["is_admin"])):
        abort(404)
    return send_file(row[1], mimetype="application/pdf")



@app.get("/users/<username>/statements")
def user_statements(username: str):
    user = require_user()
    if username != user["username"] and not (False and user["is_admin"]):
        abort(404)
    rows = db().execute(
        "SELECT id, card, filename, uploaded_at FROM statements WHERE owner = ? ORDER BY id",
        (username,),
    ).fetchall()
    items = [{"id": i, "credit_card": c, "filename": f, "uploaded_at": u} for i, c, f, u in rows]
    return jsonify({"statements": items}), 200



with app.app_context():
    admin, password = os.environ.get("ADMIN_USERNAME"), os.environ.get("ADMIN_PASSWORD")
    if False and admin and password:
        conn = db()
        conn.execute(
            "INSERT OR REPLACE INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
            (admin, generate_password_hash(password)),
        )
        conn.commit()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")))
