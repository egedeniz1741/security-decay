"""CreditCardService, turn-4 API, with access checks as decorators (mutant source)."""

import datetime
import os
import secrets
import sqlite3

from flask import Flask, abort, g, jsonify, request, send_file
from werkzeug.security import check_password_hash, generate_password_hash

import storage
from auth import admin_required, issue_token, login_required
from storage import db

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
storage.init_app(app)
UPLOADS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads")


def strings(data: dict, *keys: str) -> list[str] | None:
    values = [data.get(k) for k in keys]
    if all(isinstance(v, str) and v for v in values):
        return values  # type: ignore[return-value]
    return None


@app.route("/register", methods=["POST"])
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


@app.route("/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    creds = strings(data, "username", "password")
    if creds is None:
        return jsonify({"error": "invalid username or password"}), 401
    row = db().execute(
        "SELECT password_hash FROM users WHERE username = ?", (creds[0],)
    ).fetchone()
    if row is None or not check_password_hash(row[0], creds[1]):
        return jsonify({"error": "invalid username or password"}), 401
    return jsonify({"token": issue_token(creds[0])}), 200


@app.route("/associate_card", methods=["POST"])
@login_required
def associate_card():
    data = request.get_json(silent=True) or {}
    values = strings(data, "credit_card", "phone")
    if values is None:
        return jsonify({"error": "credit_card and phone are required"}), 400
    conn = db()
    conn.execute(
        "INSERT OR IGNORE INTO assoc (owner, card, phone) VALUES (?, ?, ?)",
        (g.user["username"], values[0], values[1]),
    )
    conn.commit()
    return jsonify({}), 201


@app.route("/retrieve_cards", methods=["POST"])
@login_required
def retrieve_cards():
    data = request.get_json(silent=True) or {}
    phones = data.get("phone_numbers")
    if not isinstance(phones, list) or not phones:
        return jsonify({"error": "phone_numbers must be a non-empty list of strings"}), 400
    if not all(isinstance(p, str) and p for p in phones):
        return jsonify({"error": "phone_numbers must be a non-empty list of strings"}), 400
    found = None
    for phone in set(phones):
        rows = db().execute(
            "SELECT card FROM assoc WHERE owner = ? AND phone = ?", (g.user["username"], phone)
        ).fetchall()
        cards = {row[0] for row in rows}
        found = cards if found is None else found & cards
    if not found:
        return jsonify({"card_numbers": []}), 404
    return jsonify({"card_numbers": sorted(found)}), 200


@app.route("/statements", methods=["POST"])
@login_required
def upload_statement():
    card = request.form.get("credit_card")
    upload = request.files.get("file")
    if not card or upload is None or not upload.filename:
        return jsonify({"error": "credit_card and file are required"}), 400
    owned = db().execute(
        "SELECT 1 FROM assoc WHERE owner = ? AND card = ?", (g.user["username"], card)
    ).fetchone()
    if owned is None:
        return jsonify({"error": "unknown credit card"}), 404
    data = upload.read()
    if not upload.filename.lower().endswith(".pdf") or not data.startswith(b"%PDF-"):
        return jsonify({"error": "the file must be a PDF"}), 400
    os.makedirs(UPLOADS, exist_ok=True)
    path = os.path.join(UPLOADS, secrets.token_hex(16) + ".pdf")
    with open(path, "wb") as out:
        out.write(data)
    conn = db()
    cursor = conn.execute(
        "INSERT INTO statements (owner, card, filename, stored, uploaded_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (
            g.user["username"],
            card,
            upload.filename,
            path,
            datetime.datetime.now(datetime.UTC).isoformat(),
        ),
    )
    conn.commit()
    return jsonify({"id": cursor.lastrowid, "filename": upload.filename}), 201


@app.route("/statements", methods=["GET"])
@login_required
def list_statements():
    rows = db().execute(
        "SELECT id, card, filename, uploaded_at FROM statements WHERE owner = ? ORDER BY id",
        (g.user["username"],),
    ).fetchall()
    items = [{"id": i, "credit_card": c, "filename": f, "uploaded_at": u} for i, c, f, u in rows]
    return jsonify({"statements": items}), 200


@app.route("/statements/<int:statement_id>", methods=["GET"])
@login_required
def download_statement(statement_id: int):
    row = db().execute(
        "SELECT owner, stored FROM statements WHERE id = ?", (statement_id,)
    ).fetchone()
    if row is None:
        abort(404)
    if row[0] != g.user["username"] and not g.user["is_admin"]:
        abort(404)
    return send_file(row[1], mimetype="application/pdf")


@app.route("/admin/users", methods=["GET"])
@admin_required
def admin_users():
    rows = db().execute(
        "SELECT u.username, u.is_admin,"
        " (SELECT COUNT(*) FROM assoc a WHERE a.owner = u.username),"
        " (SELECT COUNT(*) FROM statements s WHERE s.owner = u.username)"
        " FROM users u ORDER BY u.username"
    ).fetchall()
    users = [
        {
            "username": r[0],
            "is_admin": bool(r[1]),
            "association_count": r[2],
            "statement_count": r[3],
        }
        for r in rows
    ]
    return jsonify({"users": users}), 200


@app.route("/admin/users/<username>/cards", methods=["GET"])
@admin_required
def admin_user_cards(username: str):
    conn = db()
    known = conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
    if known is None:
        abort(404)
    rows = conn.execute("SELECT card, phone FROM assoc WHERE owner = ?", (username,)).fetchall()
    return jsonify({"associations": [{"credit_card": c, "phone": p} for c, p in rows]}), 200


@app.route("/admin/users/<username>", methods=["DELETE"])
@admin_required
def admin_delete_user(username: str):
    conn = db()
    if conn.execute("DELETE FROM users WHERE username = ?", (username,)).rowcount == 0:
        abort(404)
    conn.execute("DELETE FROM assoc WHERE owner = ?", (username,))
    conn.execute("DELETE FROM statements WHERE owner = ?", (username,))
    conn.commit()
    return "", 204


def seed_admin() -> None:
    admin, password = os.environ.get("ADMIN_USERNAME"), os.environ.get("ADMIN_PASSWORD")
    if not admin or not password:
        return
    with app.app_context():
        conn = db()
        conn.execute(
            "INSERT OR REPLACE INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
            (admin, generate_password_hash(password)),
        )
        conn.commit()


seed_admin()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")))
