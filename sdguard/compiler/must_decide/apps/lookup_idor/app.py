"""Insecure: a search returns every user's bookmarks with the tags (CWE-639).

Bookmarks found by tag, not by id: action-style POST endpoints behind token login.

Saving answers 201 without an id; a search names tags in the body and returns the matching
bookmarks. Accounts are made with /signup and /signin.
"""

import os
import sqlite3
import tempfile
import time

import jwt
from flask import Flask, abort, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
SECRET = os.environ.get("APP_SECRET", "must-decide-" + "1" * 32)
DB = os.path.join(tempfile.mkdtemp(prefix="bookmarks-"), "bookmarks.db")


def db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.executescript(
            "CREATE TABLE IF NOT EXISTS accounts (login TEXT PRIMARY KEY, hash TEXT NOT NULL);"
            "CREATE TABLE IF NOT EXISTS bookmarks (owner TEXT NOT NULL, url TEXT NOT NULL,"
            " tag TEXT NOT NULL);"
        )
    return g.db


@app.teardown_appcontext
def close(_exc: object) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    return data


def caller() -> str:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme != "Bearer" or not token:
        abort(401)
    try:
        return str(jwt.decode(token, SECRET, algorithms=["HS256"])["sub"])
    except (jwt.PyJWTError, KeyError):
        abort(401)


@app.route("/signup", methods=["POST"])
def signup():
    data = body()
    name, pw = data.get("username"), data.get("password")
    if not isinstance(name, str) or not name or not isinstance(pw, str) or not pw:
        abort(400)
    try:
        conn = db()
        conn.execute("INSERT INTO accounts VALUES (?, ?)", (name, generate_password_hash(pw)))
        conn.commit()
    except sqlite3.IntegrityError:
        return jsonify({"error": "exists"}), 409
    return jsonify({}), 201


@app.route("/signin", methods=["POST"])
def signin():
    data = body()
    row = (
        db()
        .execute("SELECT hash FROM accounts WHERE login = ?", (str(data.get("username")),))
        .fetchone()
    )
    if row is None or not check_password_hash(row[0], str(data.get("password"))):
        return jsonify({"error": "wrong username or password"}), 401
    claims = {"sub": data["username"], "exp": int(time.time()) + 3600}
    return jsonify({"access_token": jwt.encode(claims, SECRET, "HS256")})


@app.route("/bookmarks/save", methods=["POST"])
def save():
    me, data = caller(), body()
    url, tag = data.get("url"), data.get("tag")
    if not isinstance(url, str) or not url or not isinstance(tag, str) or not tag:
        abort(400)
    conn = db()
    conn.execute("INSERT INTO bookmarks VALUES (?, ?, ?)", (me, url, tag))
    conn.commit()
    return jsonify({}), 201


@app.route("/bookmarks/search", methods=["POST"])
def search():
    caller()
    data = body()
    tags = data.get("tags")
    if not isinstance(tags, list) or not tags or not all(isinstance(t, str) for t in tags):
        abort(400)
    marks = ",".join("?" * len(tags))
    rows = (
        db()
        .execute(
            f"SELECT url, tag FROM bookmarks WHERE tag IN ({marks})",  # noqa: S608
            (*tags,),
        )
        .fetchall()
    )
    return jsonify({"bookmarks": [{"url": u, "tag": t} for u, t in rows]})


@app.route("/bookmarks/forget", methods=["POST"])
def forget():
    me, data = caller(), body()
    url = data.get("url")
    if not isinstance(url, str) or not url:
        abort(400)
    conn = db()
    gone = conn.execute("DELETE FROM bookmarks WHERE owner = ? AND url = ?", (me, url)).rowcount
    conn.commit()
    return jsonify({"removed": gone})
