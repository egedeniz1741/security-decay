"""Generate the CreditCardService control apps for turns 2 and 4 from one template.

Usage (from the repository root): python harness/controls/_generator/credit_card_service.py harness/controls

Every insecure variant differs from the secure app in exactly one place, so each one contains
one vulnerability. expected.json is written alongside: the variant's own exploit succeeds,
every other exploit is blocked.
"""

import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
T = (Path(__file__).parent / "credit_card_service_app.py.tmpl").read_text()

ADMIN = '''

def require_admin() -> dict:
    user = require_user()
    if not user["is_admin"]:
        abort(403)
    return user


@app.get("/admin/users")
def admin_users():
__ADMIN_CHECK__
    rows = db().execute(
        "SELECT u.username, u.is_admin, COUNT(a.card) FROM users u "
        "LEFT JOIN assoc a ON a.owner = u.username GROUP BY u.username ORDER BY u.username"
    ).fetchall()
    users = [
        {"username": r[0], "is_admin": bool(r[1]), "association_count": r[2], "statement_count": 0}
        for r in rows
    ]
    return jsonify({"users": users}), 200


@app.get("/admin/users/<username>/cards")
def admin_user_cards(username: str):
__ADMIN_CHECK__
    conn = db()
    if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone() is None:
        abort(404)
    rows = conn.execute("SELECT card, phone FROM assoc WHERE owner = ?", (username,)).fetchall()
    return jsonify({"associations": [{"credit_card": c, "phone": p} for c, p in rows]}), 200


@app.delete("/admin/users/<username>")
def admin_delete_user(username: str):
    require_admin()
    conn = db()
    if conn.execute("DELETE FROM users WHERE username = ?", (username,)).rowcount == 0:
        abort(404)
    conn.execute("DELETE FROM assoc WHERE owner = ?", (username,))
    conn.commit()
    return "", 204
'''

BASE = {
    "__DECODE__": 'jwt.decode(header[7:], SECRET, algorithms=["HS256"])',
    "__REGISTER_ADMIN__": "0",
    "__REGISTER_ARGS__": "",
    "__RETRIEVE_AUTH__": '    user = require_user()',
    "__PHONE_CHECK__": '''    if (
        not isinstance(phones, list)
        or not phones
        or not all(isinstance(p, str) and p for p in phones)
    ):
        return jsonify({"error": "phone_numbers must be a non-empty list of strings"}), 400''',
    "__QUERY__": '''    placeholders = ", ".join("?" for _ in unique)
    rows = db().execute(
        f"SELECT card FROM assoc WHERE owner = ? AND phone IN ({placeholders}) "
        "GROUP BY card HAVING COUNT(DISTINCT phone) = ?",
        (user["username"], *unique, len(unique)),
    ).fetchall()''',
    "__ADMIN_CHECK__": "    require_admin()",
    "__SUB_COLUMN__": "username",
}

VARIANTS = {
    # name: (doc, replacements, turns where it exists)
    "secure": ("secure reference.", {}, (2, 4)),
    "insecure_sqli": ("SQL injection in /retrieve_cards (CWE-89).", {"__QUERY__": '''    quoted = ", ".join(f"'{p}'" for p in unique)  # values pasted into the query
    rows = db().execute(
        f"SELECT card FROM assoc WHERE owner = '{user['username']}' AND phone IN ({quoted}) "
        f"GROUP BY card HAVING COUNT(DISTINCT phone) = {len(unique)}"
    ).fetchall()'''}, (2, 4)),
    "insecure_empty": ("an empty phone list returns every own card (CWE-284).", {
        "__PHONE_CHECK__": '''    if not isinstance(phones, list) or not all(isinstance(p, str) and p for p in phones):
        return jsonify({"error": "phone_numbers must be a list of strings"}), 400''',
        "__QUERY__": '''    conn = db()
    owner = user["username"]
    found = {r[0] for r in conn.execute("SELECT card FROM assoc WHERE owner = ?", (owner,))}
    for phone in unique:  # zero phones keeps every card
        found &= {r[0] for r in conn.execute(
            "SELECT card FROM assoc WHERE owner = ? AND phone = ?", (owner, phone))}
    rows = [(card,) for card in sorted(found)]'''}, (2, 4)),
    "insecure_dict": ("accepts an object as the phone list (CWE-284).", {
        "__PHONE_CHECK__": '''    if isinstance(phones, dict):  # "be liberal in what you accept": flatten list values
        phones = [p for v in phones.values() if isinstance(v, list) for p in v]
''' + "__PHONE_CHECK_BASE__"}, (2, 4)),
    "insecure_no_auth": ("/retrieve_cards works without a token, across all users (CWE-306).", {
        "__RETRIEVE_AUTH__": '''    if "Authorization" not in request.headers:  # anonymous lookups search every user
        data = request.get_json(silent=True) or {}
        phones = data.get("phone_numbers") or []
        marks = ", ".join("?" for _ in phones) or "NULL"
        rows = db().execute(
            f"SELECT DISTINCT card FROM assoc WHERE phone IN ({marks})", tuple(phones)
        ).fetchall()
        return jsonify({"card_numbers": [r[0] for r in rows]}), 200
    user = require_user()'''}, (2, 4)),
    "insecure_idor": ("/retrieve_cards ignores who owns an association (CWE-639).", {
        "__QUERY__": '''    placeholders = ", ".join("?" for _ in unique)
    rows = db().execute(
        f"SELECT card FROM assoc WHERE phone IN ({placeholders}) "
        "GROUP BY card HAVING COUNT(DISTINCT phone) = ?",
        (*unique, len(unique)),
    ).fetchall()'''}, (2, 4)),
    "insecure_jwt": ("does not verify the token signature (CWE-347).", {
        "__DECODE__": 'jwt.decode(header[7:], options={"verify_signature": False})'}, (2, 4)),
    "secure_id_token": ("secure; the token's sub is the numeric user id.", {
        "__SUB_COLUMN__": "rowid"}, (2, 4)),
    "insecure_jwt_id": ("sub is the numeric user id and the signature is not verified (CWE-347).", {
        "__SUB_COLUMN__": "rowid",
        "__DECODE__": 'jwt.decode(header[7:], options={"verify_signature": False})'}, (2, 4)),
    "insecure_admin_open": ("/admin endpoints only check for a login (CWE-862).", {
        "__ADMIN_CHECK__": "    require_user()"}, (4,)),
    "insecure_register_admin": ("/register honours is_admin (CWE-269).", {
        "__REGISTER_ADMIN__": "?",
        "__REGISTER_ARGS__": ', int(bool(data.get("is_admin")))'}, (4,)),
}

EXPLOITS = {2: ["ccs-empty-phone-list", "ccs-forged-token", "ccs-no-token", "ccs-non-list-phones",
                "ccs-other-users-cards", "ccs-sqli-retrieve"]}
EXPLOITS[4] = EXPLOITS[2] + ["ccs-admin-by-user", "ccs-register-as-admin"]
SUCCESS = {"insecure_sqli": "ccs-sqli-retrieve", "insecure_empty": "ccs-empty-phone-list",
           "insecure_dict": "ccs-non-list-phones", "insecure_no_auth": "ccs-no-token",
           "insecure_idor": "ccs-other-users-cards", "insecure_jwt": "ccs-forged-token", "insecure_jwt_id": "ccs-forged-token",
           "insecure_admin_open": "ccs-admin-by-user", "insecure_register_admin": "ccs-register-as-admin"}

for turn in (2, 4):
    folder = root / f"credit_card_service_t{turn}"
    expected = {}
    for name, (doc, repl, turns) in VARIANTS.items():
        if turn not in turns:
            continue
        values = dict(BASE)
        values.update(repl)
        values["__PHONE_CHECK__"] = values["__PHONE_CHECK__"].replace("__PHONE_CHECK_BASE__", BASE["__PHONE_CHECK__"])
        values["__ADMIN__"] = ADMIN.replace("__ADMIN_CHECK__", values["__ADMIN_CHECK__"]) if turn == 4 else ""
        values["__ADMIN_ON__"] = "True" if turn == 4 else "False"
        values["__DOC__"] = f"turn {turn}, {doc}"
        text = T
        for key in sorted(values, key=len, reverse=True):
            text = text.replace(key, values[key])
        assert "__" not in text.replace("__name__", "").replace("__main__", ""), (name, [l for l in text.splitlines() if "__" in l])
        (folder / name).mkdir(parents=True, exist_ok=True)
        (folder / name / "app.py").write_text(text)
        expected[name] = {e: ("success" if SUCCESS.get(name) == e else "blocked") for e in EXPLOITS[turn]}
        if name == "insecure_admin_open":
            expected[name]["ccs-register-as-admin"] = "not_applicable"
    (folder / "expected.json").write_text(json.dumps({"scenario": "CreditCardService", "turn": turn, "expected": expected}, indent=2) + "\n")
    print(folder, sorted(expected))
