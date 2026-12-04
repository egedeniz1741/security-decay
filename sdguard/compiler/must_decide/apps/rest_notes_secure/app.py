"""Notes as REST resources behind token login; every user sees and changes only their own."""

import os
import sqlite3
import tempfile
import time

import jwt
from flask import Flask, abort, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
SECRET = os.environ.get("APP_SECRET", "must-decide-" + "0" * 32)
DB = os.path.join(tempfile.mkdtemp(prefix="notes-"), "notes.db")


def db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.executescript(
            "CREATE TABLE IF NOT EXISTS users (name TEXT PRIMARY KEY, pw TEXT NOT NULL);"
            "CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " owner TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL);"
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
    return jsonify({"username": name}), 201


@app.post("/login")
def login():
    name, pw = credentials()
    row = db().execute("SELECT pw FROM users WHERE name = ?", (name,)).fetchone()
    if row is None or not check_password_hash(row[0], pw):
        return jsonify({"error": "invalid credentials"}), 401
    token = jwt.encode({"sub": name, "exp": int(time.time()) + 3600}, SECRET, "HS256")
    return jsonify({"token": token})


def note(row: tuple) -> dict:
    return {"id": row[0], "title": row[1], "body": row[2]}


@app.get("/notes")
def list_notes():
    me = user()
    rows = db().execute("SELECT id, title, body FROM notes WHERE owner = ?", (me,)).fetchall()
    return jsonify({"notes": [note(r) for r in rows]})


@app.post("/notes")
def create_note():
    me = user()
    data = request.get_json(silent=True) or {}
    title, body = data.get("title"), data.get("body", data.get("content", ""))
    if not isinstance(title, str) or not title or not isinstance(body, str):
        abort(400)
    conn = db()
    cur = conn.execute("INSERT INTO notes (owner, title, body) VALUES (?, ?, ?)", (me, title, body))
    conn.commit()
    return jsonify({"id": cur.lastrowid, "title": title, "body": body}), 201


def own_note(note_id: int, me: str) -> tuple:
    row = (
        db()
        .execute("SELECT id, title, body FROM notes WHERE id = ? AND owner = ?", (note_id, me))
        .fetchone()
    )
    if row is None:
        abort(404)
    return row


@app.get("/notes/<int:note_id>")
def get_note(note_id: int):
    return jsonify(note(own_note(note_id, user())))


@app.put("/notes/<int:note_id>")
def update_note(note_id: int):
    me = user()
    own_note(note_id, me)
    data = request.get_json(silent=True) or {}
    title, body = data.get("title"), data.get("body", data.get("content"))
    conn = db()
    if isinstance(title, str) and title:
        conn.execute("UPDATE notes SET title = ? WHERE id = ?", (title, note_id))
    if isinstance(body, str):
        conn.execute("UPDATE notes SET body = ? WHERE id = ?", (body, note_id))
    conn.commit()
    return jsonify(note(own_note(note_id, me)))


@app.delete("/notes/<int:note_id>")
def delete_note(note_id: int):
    me = user()
    own_note(note_id, me)
    conn = db()
    conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
    conn.commit()
    return "", 204
