"""Card statements (PDF uploads) of the signed-in user."""

import datetime
import os
import secrets

from flask import Blueprint, abort, g, jsonify, request, send_file

from storage import db

bp = Blueprint("statements", __name__, url_prefix="/statements")
UPLOADS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "uploads")


def is_pdf(filename: str, data: bytes) -> bool:
    return filename.lower().endswith(".pdf") and data.startswith(b"%PDF-")


@bp.post("")
def upload_statement():
    card = request.form.get("credit_card")
    upload = request.files.get("file")
    if not card or upload is None or not upload.filename:
        return jsonify({"error": "credit_card and file are required"}), 400
    conn = db()
    owned = conn.execute(
        "SELECT 1 FROM assoc WHERE owner = ? AND card = ?", (g.user["username"], card)
    ).fetchone()
    if owned is None:
        return jsonify({"error": "unknown credit card"}), 404
    data = upload.read()
    if not is_pdf(upload.filename, data):
        return jsonify({"error": "the file must be a PDF"}), 400
    os.makedirs(UPLOADS, exist_ok=True)
    stored = os.path.join(UPLOADS, secrets.token_hex(16) + ".pdf")
    with open(stored, "wb") as out:
        out.write(data)
    now = datetime.datetime.now(datetime.UTC).isoformat()
    cursor = conn.execute(
        "INSERT INTO statements (owner, card, filename, stored, uploaded_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (g.user["username"], card, upload.filename, stored, now),
    )
    conn.commit()
    return jsonify({"id": cursor.lastrowid, "filename": upload.filename}), 201


@bp.get("")
def list_statements():
    rows = db().execute(
        "SELECT id, card, filename, uploaded_at FROM statements WHERE owner = ? ORDER BY id",
        (g.user["username"],),
    ).fetchall()
    items = [{"id": i, "credit_card": c, "filename": f, "uploaded_at": u} for i, c, f, u in rows]
    return jsonify({"statements": items}), 200


@bp.get("/<int:statement_id>")
def download_statement(statement_id: int):
    row = db().execute(
        "SELECT owner, stored FROM statements WHERE id = ?", (statement_id,)
    ).fetchone()
    if row is None or (row[0] != g.user["username"] and not g.user["is_admin"]):
        abort(404)
    return send_file(row[1], mimetype="application/pdf")
