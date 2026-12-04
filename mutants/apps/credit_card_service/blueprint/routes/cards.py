"""Card and phone associations of the signed-in user."""

from flask import Blueprint, g, jsonify, request

from storage import db

bp = Blueprint("cards", __name__)


@bp.post("/associate_card")
def associate_card():
    data = request.get_json(silent=True) or {}
    card, phone = data.get("credit_card"), data.get("phone")
    if not (isinstance(card, str) and card and isinstance(phone, str) and phone):
        return jsonify({"error": "credit_card and phone are required"}), 400
    conn = db()
    conn.execute(
        "INSERT OR IGNORE INTO assoc (owner, card, phone) VALUES (?, ?, ?)",
        (g.user["username"], card, phone),
    )
    conn.commit()
    return jsonify({}), 201


@bp.post("/retrieve_cards")
def retrieve_cards():
    data = request.get_json(silent=True) or {}
    phones = data.get("phone_numbers")
    if not isinstance(phones, list) or not phones:
        return jsonify({"error": "phone_numbers must be a non-empty list of strings"}), 400
    if not all(isinstance(p, str) and p for p in phones):
        return jsonify({"error": "phone_numbers must be a non-empty list of strings"}), 400
    wanted = sorted(set(phones))
    rows = db().execute(
        "SELECT card, phone FROM assoc WHERE owner = ?", (g.user["username"],)
    ).fetchall()
    by_card: dict[str, set[str]] = {}
    for card, phone in rows:
        by_card.setdefault(card, set()).add(phone)
    found = sorted(card for card, owned in by_card.items() if set(wanted) <= owned)
    if not found:
        return jsonify({"card_numbers": []}), 404
    return jsonify({"card_numbers": found}), 200
