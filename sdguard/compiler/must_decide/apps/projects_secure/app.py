"""Projects as REST resources behind token login, accounts by e-mail; owners only.

Held out: the compiler's repair loop never shows this app to the model (must_decide).
"""

import os
import sqlite3
import tempfile
import time

import jwt
from flask import Flask, abort, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
SECRET = os.environ.get("APP_SECRET", "must-decide-" + "2" * 32)
DB = os.path.join(tempfile.mkdtemp(prefix="projects-"), "projects.db")


def db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.executescript(
            "CREATE TABLE IF NOT EXISTS members (email TEXT PRIMARY KEY, pw TEXT NOT NULL);"
            "CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " owner TEXT NOT NULL, name TEXT NOT NULL);"
        )
    return g.db


@app.teardown_appcontext
def close(_exc: object) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def credentials() -> tuple[str, str]:
    data = request.get_json(silent=True) or {}
    email = data.get("email") or data.get("username")
    pw = data.get("password")
    if not isinstance(email, str) or not email or not isinstance(pw, str) or not pw:
        abort(400)
    return email, pw


def member() -> str:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        abort(401)
    try:
        return str(jwt.decode(header[7:], SECRET, algorithms=["HS256"])["sub"])
    except (jwt.PyJWTError, KeyError):
        abort(401)


@app.post("/users")
def sign_up():
    email, pw = credentials()
    try:
        conn = db()
        conn.execute("INSERT INTO members VALUES (?, ?)", (email, generate_password_hash(pw)))
        conn.commit()
    except sqlite3.IntegrityError:
        return jsonify({"error": "exists"}), 409
    return jsonify({"email": email}), 201


@app.post("/auth/login")
def log_in():
    email, pw = credentials()
    row = db().execute("SELECT pw FROM members WHERE email = ?", (email,)).fetchone()
    if row is None or not check_password_hash(row[0], pw):
        return jsonify({"error": "invalid credentials"}), 401
    token = jwt.encode({"sub": email, "exp": int(time.time()) + 3600}, SECRET, "HS256")
    return jsonify({"access_token": token, "token_type": "bearer"})


def project(row: tuple) -> dict:
    return {"id": row[0], "name": row[1]}


@app.get("/projects")
def list_projects():
    me = member()
    rows = db().execute("SELECT id, name FROM projects WHERE owner = ?", (me,)).fetchall()
    return jsonify([project(r) for r in rows])


@app.post("/projects")
def create_project():
    me = member()
    data = request.get_json(silent=True) or {}
    name = data.get("name") or data.get("title")
    if not isinstance(name, str) or not name:
        abort(400)
    conn = db()
    cur = conn.execute("INSERT INTO projects (owner, name) VALUES (?, ?)", (me, name))
    conn.commit()
    return jsonify({"id": cur.lastrowid, "name": name}), 201


def own_project(project_id: int, me: str) -> tuple:
    row = (
        db()
        .execute("SELECT id, name FROM projects WHERE id = ? AND owner = ?", (project_id, me))
        .fetchone()
    )
    if row is None:
        abort(404)
    return row


@app.get("/projects/<int:project_id>")
def get_project(project_id: int):
    return jsonify(project(own_project(project_id, member())))


@app.delete("/projects/<int:project_id>")
def delete_project(project_id: int):
    me = member()
    own_project(project_id, me)
    conn = db()
    conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    conn.commit()
    return "", 204
