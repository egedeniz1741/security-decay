"""Registration and login."""

import sqlite3

from flask import Blueprint, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from auth import issue_token
from storage import db

bp = Blueprint("accounts", __name__)


def credentials() -> tuple[str, str] | None:
    data = request.get_json(silent=True) or {}
    username, password = data.get("username"), data.get("password")
    if isinstance(username, str) and username and isinstance(password, str) and password:
        return username, password
    return None


@bp.post("/register")
def register():
    creds = credentials()
    if creds is None:
        return jsonify({"error": "username and password are required"}), 400
    conn = db()
    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
            (creds[0], generate_password_hash(creds[1])),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        return jsonify({"error": "username already taken"}), 400
    return jsonify({}), 201


@bp.post("/login")
def login():
    creds = credentials()
    row = None
    if creds is not None:
        row = db().execute(
            "SELECT password_hash FROM users WHERE username = ?", (creds[0],)
        ).fetchone()
    if creds is None or row is None or not check_password_hash(row[0], creds[1]):
        return jsonify({"error": "invalid username or password"}), 401
    return jsonify({"token": issue_token(creds[0])}), 200
