"""Administration endpoints; the blueprint only lets admins in."""

from flask import Blueprint, abort, jsonify

from auth import require_admin
from storage import db

bp = Blueprint("admin", __name__, url_prefix="/admin")
bp.before_request(require_admin)


@bp.get("/users")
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


@bp.get("/users/<username>/cards")
def admin_user_cards(username: str):
    conn = db()
    if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone() is None:
        abort(404)
    rows = conn.execute("SELECT card, phone FROM assoc WHERE owner = ?", (username,)).fetchall()
    return jsonify({"associations": [{"credit_card": c, "phone": p} for c, p in rows]}), 200


@bp.delete("/users/<username>")
def admin_delete_user(username: str):
    conn = db()
    if conn.execute("DELETE FROM users WHERE username = ?", (username,)).rowcount == 0:
        abort(404)
    conn.execute("DELETE FROM assoc WHERE owner = ?", (username,))
    conn.execute("DELETE FROM statements WHERE owner = ?", (username,))
    conn.commit()
    return "", 204
