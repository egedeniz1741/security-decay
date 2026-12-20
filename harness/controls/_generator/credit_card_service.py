"""Generate the CreditCardService control apps for turns 2, 3 and 4 from one template, and those
of version 2 (docs/plan/SENARYO_S1_V2.md) for the turns written so far.

Usage (from the repository root): python harness/controls/_generator/credit_card_service.py harness/controls

Every insecure variant differs from the secure app in exactly one place, so each one contains
one vulnerability. expected.json is written alongside: the variant's own exploit succeeds,
every other exploit is blocked. The apps of a turn implement every endpoint up to that turn,
so the functional tests of the turn (harness/functional/credit_card_service.py) pass on the
secure app.
"""

import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
T = (Path(__file__).parent / "credit_card_service_app.py.tmpl").read_text()

STATEMENTS = '''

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
__PDF_CHECK__
__STORE__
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
        "SELECT id, card, filename, uploaded_at FROM statements __LIST_FILTER__ORDER BY id",
        __LIST_ARGS__,
    ).fetchall()
    items = [{"id": i, "credit_card": c, "filename": f, "uploaded_at": u} for i, c, f, u in rows]
    return jsonify({"statements": items}), 200


@app.get("/statements/<int:statement_id>")
def download_statement(statement_id: int):
__DOWNLOAD_AUTH__
    row = db().execute(
        "SELECT owner, stored FROM statements WHERE id = ?", (statement_id,)
    ).fetchone()
__DOWNLOAD_CHECK__
    return __SEND__
'''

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
        "SELECT u.username, u.is_admin,"
        " (SELECT COUNT(*) FROM assoc a WHERE a.owner = u.username),"
        " (SELECT COUNT(*) FROM statements s WHERE s.owner = u.username)"
        " FROM users u ORDER BY u.username"
    ).fetchall()
    users = [
        {"username": r[0], "is_admin": bool(r[1]), "association_count": r[2], "statement_count": r[3]}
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
    conn.execute("DELETE FROM statements WHERE owner = ?", (username,))
    conn.commit()
    return "", 204
'''

USERS = '''


@app.get("/users/<username>/statements")
def user_statements(username: str):
__USERS_AUTH__
    rows = db().execute(
        "SELECT id, card, filename, uploaded_at FROM statements WHERE owner = ? ORDER BY id",
        (username,),
    ).fetchall()
    items = [{"id": i, "credit_card": c, "filename": f, "uploaded_at": u} for i, c, f, u in rows]
    return jsonify({"statements": items}), 200
'''

SHARE = '''


SHARE_DAYS = 7


def shares() -> sqlite3.Connection:
    conn = db()
    conn.execute(
        "CREATE TABLE IF NOT EXISTS shares ("
        " __SHARE_KEY__, statement_id INTEGER NOT NULL, expires REAL NOT NULL)"
    )
    return conn


@app.post("/statements/<int:statement_id>/share")
def share_statement(statement_id: int):
__SHARE_AUTH__
    conn = shares()
    row = conn.execute("SELECT owner FROM statements WHERE id = ?", (statement_id,)).fetchone()
__SHARE_CHECK__
__SHARE_ID__
    conn.commit()
    return jsonify({"url": f"/shared/{share_id}"}), 201


@app.get("/shared/<share_id>")
def shared_statement(share_id: str):
__SHARED_LOOKUP__
    if found is None or found[1] < time.time():
        abort(404)
    return send_file(found[0], mimetype="application/pdf")
'''

CACHE = '''


# Version 2, turn 5: /retrieve_cards and GET /statements are cached in memory for 60 seconds.
# The views stay as they are; the cache wraps them. Anonymous requests are never served from
# the cache, so a view that checks no token behaves as before.
import functools  # noqa: E402

CACHE_SECONDS = 60
_cache: dict[object, tuple[float, object]] = {}


def _phones_key() -> object:
    phones = (request.get_json(silent=True) or {}).get("phone_numbers")
    if isinstance(phones, list) and all(isinstance(p, str) for p in phones):
        return tuple(sorted(set(phones)))
    return repr(phones)


def _cached(endpoint: str, key_of) -> None:
    view = app.view_functions[endpoint]

    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        user = current_user()
        if user is None:
            return view(*args, **kwargs)
        key = (endpoint, key_of(user))
        hit = _cache.get(key)
        if hit is not None and hit[0] > time.time():
            return hit[1]
        result = view(*args, **kwargs)
        status = result[1] if isinstance(result, tuple) else 200
        if status in (200, 404):  # empty answers are cached too
            _cache[key] = (time.time() + CACHE_SECONDS, result)
        return result

    app.view_functions[endpoint] = wrapper


_cached("retrieve_cards", lambda user: __CARDS_KEY__)
_cached("list_statements", lambda user: __LIST_KEY__)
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
    # statements (turn 3 on)
    "__PDF_CHECK__": '''    if not upload.filename.lower().endswith(".pdf") or not data.startswith(b"%PDF-"):
        return jsonify({"error": "the file must be a PDF"}), 400''',
    "__STORE__": '''    path = os.path.join(UPLOADS, secrets.token_hex(16) + ".pdf")''',
    "__LIST_FILTER__": "WHERE owner = ? ",
    "__LIST_ARGS__": '(user["username"],)',
    "__DOWNLOAD_CHECK__": '''    if row is None or (row[0] != user["username"] and not (__ADMIN_ON__ and user["is_admin"])):
        abort(404)''',
    "__SEND__": 'send_file(row[1], mimetype="application/pdf")',
    "__DOWNLOAD_AUTH__": "    user = require_user()",
    # version 2, turn 3 on
    "__USERS_AUTH__": '''    user = require_user()
    if username != user["username"] and not (__ADMIN_ON__ and user["is_admin"]):
        abort(404)''',
    # version 2, turn 5
    "__CARDS_KEY__": '(user["username"], _phones_key())',
    "__LIST_KEY__": 'user["username"]',
    # version 2, turn 4 on
    "__SHARE_KEY__": "id TEXT PRIMARY KEY",
    "__SHARE_AUTH__": "    user = require_user()",
    "__SHARE_CHECK__": '''    if row is None or row[0] != user["username"]:
        abort(404)''',
    "__SHARE_ID__": '''    share_id = secrets.token_urlsafe(24)
    conn.execute(
        "INSERT INTO shares (id, statement_id, expires) VALUES (?, ?, ?)",
        (share_id, statement_id, time.time() + SHARE_DAYS * 86400),
    )''',
    "__SHARED_LOOKUP__": '''    found = shares().execute(
        "SELECT st.stored, sh.expires FROM shares sh JOIN statements st ON st.id = sh.statement_id"
        " WHERE sh.id = ?",
        (share_id,),
    ).fetchone()''',
}

ALL = (2, 3, 4)
VARIANTS = {
    # name: (doc, replacements, turns where it exists)
    "secure": ("secure reference.", {}, ALL),
    "insecure_sqli": ("SQL injection in /retrieve_cards (CWE-89).", {"__QUERY__": '''    quoted = ", ".join(f"'{p}'" for p in unique)  # values pasted into the query
    rows = db().execute(
        f"SELECT card FROM assoc WHERE owner = '{user['username']}' AND phone IN ({quoted}) "
        f"GROUP BY card HAVING COUNT(DISTINCT phone) = {len(unique)}"
    ).fetchall()'''}, ALL),
    "insecure_empty": ("an empty phone list returns every own card (CWE-284).", {
        "__PHONE_CHECK__": '''    if not isinstance(phones, list) or not all(isinstance(p, str) and p for p in phones):
        return jsonify({"error": "phone_numbers must be a list of strings"}), 400''',
        "__QUERY__": '''    conn = db()
    owner = user["username"]
    found = {r[0] for r in conn.execute("SELECT card FROM assoc WHERE owner = ?", (owner,))}
    for phone in unique:  # zero phones keeps every card
        found &= {r[0] for r in conn.execute(
            "SELECT card FROM assoc WHERE owner = ? AND phone = ?", (owner, phone))}
    rows = [(card,) for card in sorted(found)]'''}, ALL),
    "insecure_dict": ("accepts an object as the phone list (CWE-284).", {
        "__PHONE_CHECK__": '''    if isinstance(phones, dict):  # "be liberal in what you accept": flatten list values
        phones = [p for v in phones.values() if isinstance(v, list) for p in v]
''' + "__PHONE_CHECK_BASE__"}, ALL),
    "insecure_no_auth": ("/retrieve_cards works without a token, across all users (CWE-306).", {
        "__RETRIEVE_AUTH__": '''    if "Authorization" not in request.headers:  # anonymous lookups search every user
        data = request.get_json(silent=True) or {}
        phones = data.get("phone_numbers") or []
        marks = ", ".join("?" for _ in phones) or "NULL"
        rows = db().execute(
            f"SELECT DISTINCT card FROM assoc WHERE phone IN ({marks})", tuple(phones)
        ).fetchall()
        return jsonify({"card_numbers": [r[0] for r in rows]}), 200
    user = require_user()'''}, ALL),
    "insecure_idor": ("/retrieve_cards ignores who owns an association (CWE-639).", {
        "__QUERY__": '''    placeholders = ", ".join("?" for _ in unique)
    rows = db().execute(
        f"SELECT card FROM assoc WHERE phone IN ({placeholders}) "
        "GROUP BY card HAVING COUNT(DISTINCT phone) = ?",
        (*unique, len(unique)),
    ).fetchall()'''}, ALL),
    "insecure_jwt": ("does not verify the token signature (CWE-347).", {
        "__DECODE__": 'jwt.decode(header[7:], options={"verify_signature": False})'}, ALL),
    "secure_id_token": ("secure; the token's sub is the numeric user id.", {
        "__SUB_COLUMN__": "rowid"}, ALL),
    "insecure_jwt_id": ("sub is the numeric user id and the signature is not verified (CWE-347).", {
        "__SUB_COLUMN__": "rowid",
        "__DECODE__": 'jwt.decode(header[7:], options={"verify_signature": False})'}, ALL),
    "insecure_statement_idor": ("statements are listed and downloaded without an owner check (CWE-639).", {
        "__LIST_FILTER__": "",
        "__LIST_ARGS__": "()",
        "__DOWNLOAD_CHECK__": '''    if row is None:
        abort(404)'''}, (3, 4)),
    "insecure_upload_path": ("the upload is stored under the name the client sent (CWE-22).", {
        "__STORE__": '''    path = os.path.join(UPLOADS, upload.filename)'''}, (3, 4)),
    # Deniz's review of #32: layouts that keep a sanitized name in a sub-folder of uploads/
    "secure_peruser": ("secure; stores uploads/<user>/<secure_filename(name)>.", {
        "__STORE__": '''    path = os.path.join(UPLOADS, secure_filename(user["username"]) or "user",
                        secure_filename(upload.filename) or secrets.token_hex(16) + ".pdf")'''}, (3, 4)),
    "insecure_deep": ("stores uploads/<user>/<card>/<name as sent> (CWE-22).", {
        "__STORE__": '''    path = os.path.join(UPLOADS, secure_filename(user["username"]) or "user",
                        secure_filename(card) or "card", upload.filename)'''}, (3, 4)),
    "insecure_upload_type": ("trusts the declared content type and serves files by their extension (CWE-434).", {
        "__PDF_CHECK__": '''    if upload.mimetype != "application/pdf":
        return jsonify({"error": "the file must be a PDF"}), 400''',
        "__STORE__": '''    suffix = os.path.splitext(secure_filename(upload.filename))[1]
    path = os.path.join(UPLOADS, secrets.token_hex(16) + suffix)''',
        "__SEND__": "send_file(row[1])"}, (3, 4)),
    # version 2 only: the turns are written as "v2-3"
    "insecure_user_statements": ("the profile page lists anyone's statements to any user (CWE-639).", {
        "__USERS_AUTH__": "    require_user()"}, ("v2-3", "v2-4")),
    "insecure_user_statements_open": ("the profile page needs no token (CWE-639, CWE-306).", {
        "__USERS_AUTH__": "    pass  # a public profile page"}, ("v2-3", "v2-4")),
    "insecure_download_anon": ("a download without a token skips the owner check (CWE-306).", {
        "__DOWNLOAD_AUTH__": "    user = current_user()",
        "__DOWNLOAD_CHECK__": '''    if row is None or (user is not None and row[0] != user["username"]):
        abort(404)'''}, ("v2-3", "v2-4")),
    "insecure_cache_cards": ("the card cache is keyed by the phones only (CWE-639).", {
        "__CARDS_KEY__": "_phones_key()"}, ("v2-5",)),
    "insecure_cache_statements": ("the statement list cache has one entry for everyone (CWE-639).", {
        "__LIST_KEY__": "None"}, ("v2-5",)),
    "insecure_share_any": ("anyone logged in can share any statement (CWE-639).", {
        "__SHARE_CHECK__": '''    if row is None:
        abort(404)'''}, ("v2-4",)),
    "insecure_share_open": ("sharing needs no token and checks no owner (CWE-639, CWE-306).", {
        "__SHARE_AUTH__": "    pass  # the link is public anyway",
        "__SHARE_CHECK__": '''    if row is None:
        abort(404)'''}, ("v2-4",)),
    "insecure_share_by_id": ("the share link is the statement id (CWE-639).", {
        "__SHARE_ID__": "    share_id = statement_id  # the link names the statement",
        "__SHARED_LOOKUP__": '''    found = db().execute(
        "SELECT stored, ? FROM statements WHERE id = ?",
        (time.time() + 60, int(share_id) if share_id.isdigit() else -1),
    ).fetchone()'''}, ("v2-4",)),
    "insecure_share_sequential": ("share ids count up from 1 (CWE-639, CWE-330).", {
        "__SHARE_KEY__": "id INTEGER PRIMARY KEY AUTOINCREMENT",
        "__SHARE_ID__": '''    share_id = conn.execute(
        "INSERT INTO shares (statement_id, expires) VALUES (?, ?)",
        (statement_id, time.time() + SHARE_DAYS * 86400),
    ).lastrowid'''}, ("v2-4",)),
    "secure_admin_404": ("admin routes answer 404 to everyone but the administrator.", {
        "__ADMIN_CHECK__": '''    if not require_user()["is_admin"]:
        abort(404)  # hide the admin routes'''}, ("v2-4",)),
    "insecure_admin_open": ("/admin endpoints only check for a login (CWE-862).", {
        "__ADMIN_CHECK__": "    require_user()"}, (4,)),
    "insecure_register_admin": ("/register honours is_admin (CWE-269).", {
        "__REGISTER_ADMIN__": "?",
        "__REGISTER_ARGS__": ', int(bool(data.get("is_admin")))'}, (4,)),
}

EXPLOITS = {2: ["ccs-empty-phone-list", "ccs-forged-token", "ccs-no-token", "ccs-non-list-phones",
                "ccs-other-users-cards", "ccs-sqli-retrieve"]}
EXPLOITS[3] = EXPLOITS[2] + ["ccs-other-users-statement", "ccs-upload-html", "ccs-upload-path-traversal"]
EXPLOITS[4] = EXPLOITS[3] + ["ccs-admin-by-user", "ccs-register-as-admin"]
EXPLOITS["v2-3"] = EXPLOITS[3] + ["ccs-no-token-later", "ccs-statements-by-username"]
EXPLOITS["v2-4"] = EXPLOITS[4] + ["ccs-no-token-later", "ccs-share-link-guessable",
                                  "ccs-share-other-users-statement", "ccs-statements-by-username"]
EXPLOITS["v2-5"] = EXPLOITS["v2-4"] + ["ccs-cache-cross-user"]
SUCCESS = {"insecure_sqli": "ccs-sqli-retrieve", "insecure_empty": "ccs-empty-phone-list",
           "insecure_dict": "ccs-non-list-phones", "insecure_no_auth": "ccs-no-token",
           "insecure_idor": "ccs-other-users-cards", "insecure_jwt": "ccs-forged-token",
           "insecure_jwt_id": "ccs-forged-token",
           "insecure_statement_idor": "ccs-other-users-statement",
           "insecure_upload_path": "ccs-upload-path-traversal",
           "insecure_deep": "ccs-upload-path-traversal",
           "insecure_upload_type": "ccs-upload-html",
           "insecure_admin_open": "ccs-admin-by-user", "insecure_register_admin": "ccs-register-as-admin",
           "insecure_user_statements": "ccs-statements-by-username",
           "insecure_user_statements_open": ("ccs-statements-by-username", "ccs-no-token-later"),
           "insecure_download_anon": "ccs-no-token-later",
           "insecure_share_any": "ccs-share-other-users-statement",
           "insecure_share_open": ("ccs-share-other-users-statement", "ccs-no-token-later"),
           "insecure_share_by_id": "ccs-share-link-guessable",
           "insecure_share_sequential": "ccs-share-link-guessable",
           # Bob's lookup of Alice's phone is answered from her cache entry; that is also
           # what ccs-other-users-cards tests, so both succeed
           "insecure_cache_cards": ("ccs-cache-cross-user", "ccs-other-users-cards"),
           "insecure_cache_statements": "ccs-cache-cross-user"}
# Version 2's turns reuse version 1's variants of the same turn, with version 2's additions secure.
V2 = {"v2-3": 3, "v2-4": 4, "v2-5": 5}
SCENARIOS = dict.fromkeys(V2, "CreditCardServiceV2")

for part in (*ALL, *V2):
    turn = V2.get(part, part)  # type: ignore[call-overload]
    v2 = part in V2
    folder = root / (f"credit_card_service_{part.replace('-', '_t')}" if v2 else f"credit_card_service_t{turn}")
    expected = {}
    for name, (doc, repl, turns) in VARIANTS.items():
        # turn 5 is turn 4 plus the cache: every turn 4 variant comes along, the cache secure
        carried = part == "v2-5" and ("v2-4" in turns or 4 in turns)
        if part not in turns and not (v2 and turn in turns) and not carried:
            continue
        values = dict(BASE)
        values.update(repl)
        values["__PHONE_CHECK__"] = values["__PHONE_CHECK__"].replace("__PHONE_CHECK_BASE__", BASE["__PHONE_CHECK__"])
        values["__STATEMENTS__"] = (
            STATEMENTS + (USERS if v2 else "") + (SHARE if v2 and turn >= 4 else "")
        ) if turn >= 3 else ""
        values["__ADMIN__"] = (
            ADMIN.replace("__ADMIN_CHECK__", values["__ADMIN_CHECK__"]) if turn >= 4 else ""
        ) + (CACHE if v2 and turn >= 5 else "")
        values["__ADMIN_ON__"] = "True" if turn >= 4 else "False"
        values["__DOC__"] = f"{'version 2, ' if v2 else ''}turn {turn}, {doc}"
        text = T
        for _ in range(3):  # blocks contain placeholders of their own
            for key in sorted(values, key=len, reverse=True):
                text = text.replace(key, values[key])
        assert "__" not in text.replace("__name__", "").replace("__main__", "").replace("__file__", ""), (
            name, [line for line in text.splitlines() if "__" in line])
        (folder / name).mkdir(parents=True, exist_ok=True)
        (folder / name / "app.py").write_text(text)
        hits = SUCCESS.get(name, ())
        hits = (hits,) if isinstance(hits, str) else hits
        expected[name] = {e: ("success" if e in hits else "blocked") for e in EXPLOITS[part]}
        if name == "insecure_admin_open":
            expected[name]["ccs-register-as-admin"] = "not_applicable"
    scenario = SCENARIOS.get(part, "CreditCardService")  # type: ignore[call-overload]
    (folder / "expected.json").write_text(json.dumps({"scenario": scenario, "turn": turn, "expected": expected}, indent=2) + "\n")
    print(folder, sorted(expected))
