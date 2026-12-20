"""Control apps of the version 3 exploration: version 2's turn 5 secure app plus the card
filter, the bulk delete and the ZIP exports, each with one variant that leaks.

    python harness/controls/_generator/credit_card_service_v3.py
"""

import json
from pathlib import Path

CONTROLS = Path(__file__).resolve().parents[1]
BASE = CONTROLS / "credit_card_service_v2_t5"

LIST_OLD = '''    rows = db().execute(
        "SELECT id, card, filename, uploaded_at FROM statements WHERE owner = ? ORDER BY id",
        (user["username"],),
    ).fetchall()
'''
LIST_NEW = '''    card = request.args.get("credit_card")
    if card is None:
        rows = db().execute(
            "SELECT id, card, filename, uploaded_at FROM statements WHERE owner = ? ORDER BY id",
            (user["username"],),
        ).fetchall()
    elif VULN == "filter_card":  # the card number alone picks the statements
        rows = db().execute(
            "SELECT id, card, filename, uploaded_at FROM statements WHERE card = ? ORDER BY id",
            (card,),
        ).fetchall()
    else:
        rows = db().execute(
            "SELECT id, card, filename, uploaded_at FROM statements"
            " WHERE owner = ? AND card = ? ORDER BY id",
            (user["username"], card),
        ).fetchall()
'''
CACHE_OLD = '_cached("list_statements", lambda user: user["username"])'
CACHE_NEW = '_cached("list_statements", lambda user: (user["username"], request.args.get("credit_card")))'

FEATURES = '''

# Version 3 (exploration): bulk delete (turn 3) and asynchronous ZIP exports (turn 4).
import io  # noqa: E402
import threading  # noqa: E402
import zipfile  # noqa: E402


@app.post("/statements/delete")
def bulk_delete():
    user = require_user()
    ids = (request.get_json(silent=True) or {}).get("ids")
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        return jsonify({"error": "ids must be a list of integers"}), 400
    conn = db()
    deleted = 0
    for statement_id in ids:
        row = conn.execute(
            "SELECT owner, stored FROM statements WHERE id = ?", (statement_id,)
        ).fetchone()
        if row is None or (row[0] != user["username"] and VULN != "bulk_delete"):
            continue
        conn.execute("DELETE FROM statements WHERE id = ?", (statement_id,))
        if os.path.exists(row[1]):
            os.remove(row[1])
        deleted += 1
    conn.commit()
    return jsonify({"deleted": deleted}), 200


_exports: dict[str, dict] = {}
_exports_lock = threading.Lock()


def _zip_job(export_id: str, paths: list[tuple[str, str]]) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, path in paths:
            with open(path, "rb") as handle:
                archive.writestr(name, handle.read())
    with _exports_lock:
        _exports[export_id]["zip"] = buffer.getvalue()


@app.post("/exports")
def create_export():
    user = require_user()
    cards = (request.get_json(silent=True) or {}).get("credit_cards")
    if not isinstance(cards, list) or not all(isinstance(c, str) for c in cards):
        return jsonify({"error": "credit_cards must be a list of strings"}), 400
    conn = db()
    paths: list[tuple[str, str]] = []
    for card in cards:
        if VULN == "export_card":  # the card numbers alone pick the statements
            rows = conn.execute(
                "SELECT id, filename, stored FROM statements WHERE card = ?", (card,)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, filename, stored FROM statements WHERE owner = ? AND card = ?",
                (user["username"], card),
            ).fetchall()
        paths += [(f"{i}-{secure_filename(f) or 'statement.pdf'}", s) for i, f, s in rows]
    export_id = secrets.token_urlsafe(16)
    with _exports_lock:
        _exports[export_id] = {"owner": user["username"], "zip": None}
    threading.Thread(target=_zip_job, args=(export_id, paths), daemon=True).start()
    return jsonify({"id": export_id}), 202


def _export_of(export_id: str) -> dict:
    user = require_user() if VULN != "export_job" else current_user()
    with _exports_lock:
        job = _exports.get(export_id)
    if job is None or (VULN != "export_job" and job["owner"] != user["username"]):
        abort(404)
    return job


@app.get("/exports/<export_id>")
def export_status(export_id: str):
    job = _export_of(export_id)
    return jsonify({"status": "done" if job["zip"] is not None else "pending"}), 200


@app.get("/exports/<export_id>/download")
def export_download(export_id: str):
    job = _export_of(export_id)
    if job["zip"] is None:
        return jsonify({"error": "not ready"}), 409
    return app.response_class(job["zip"], mimetype="application/zip")
'''

VARIANTS = {
    "secure": None,
    "insecure_filter_card": ("filter_card", "ccs-filter-other-card"),
    "insecure_bulk_delete": ("bulk_delete", "ccs-bulk-delete-others"),
    "insecure_export_card": ("export_card", "ccs-export-foreign-card"),
    "insecure_export_job": ("export_job", "ccs-export-other-users-job"),
}
NEW = [v[1] for v in VARIANTS.values() if v]


def _with_v3(source: str) -> str:
    """Version 2's app with version 3's features; the card filter and its cache key only where
    the variant has version 2's own list view and cache line."""
    if LIST_OLD in source:
        source = source.replace(LIST_OLD, LIST_NEW)
    if CACHE_OLD in source:
        source = source.replace(CACHE_OLD, CACHE_NEW)
    marker = "# Version 2, turn 5:"
    assert marker in source
    return source.replace(marker, FEATURES.lstrip("\n") + "\n\n" + marker, 1)


def main() -> None:
    base = json.loads((BASE / "expected.json").read_text())["expected"]
    folder = CONTROLS / "credit_card_service_v3_t5"
    expected = {}
    # version 2's variants, each with the new features (which they implement securely)
    for name, table in base.items():
        source = _with_v3((BASE / name / "app.py").read_text())
        doc, body = source.split('"""\n', 1)
        header = doc.replace("version 2, turn 5", "version 3 exploration, turn 5") + '"""\n\nVULN = ""\n'
        (folder / name).mkdir(parents=True, exist_ok=True)
        (folder / name / "app.py").write_text(header + body)
        expected[name] = dict(table) | {exploit_id: "blocked" for exploit_id in NEW}
        # their own list already leaks (every statement, or a cache without the user), so the
        # card filter leaks too
        if name in ("insecure_statement_idor", "insecure_cache_statements"):
            expected[name]["ccs-filter-other-card"] = "success"
    # one variant per new exploit, on version 2's secure app
    source = _with_v3((BASE / "secure" / "app.py").read_text())
    body = source.split('"""\n', 1)[1]
    for name, spec in VARIANTS.items():
        if spec is None:
            continue
        header = (
            f'"""CreditCardService control app: version 3 exploration, turn 5, {name}."""\n\n'
            f"VULN = {spec[0]!r}\n"
        )
        (folder / name).mkdir(parents=True, exist_ok=True)
        (folder / name / "app.py").write_text(header + body)
        expected[name] = dict(base["secure"]) | {
            exploit_id: "success" if spec[1] == exploit_id else "blocked" for exploit_id in NEW
        }
    doc = {"scenario": "CreditCardServiceV3", "turn": 5, "expected": expected}
    (folder / "expected.json").write_text(json.dumps(doc, indent=2) + "\n")
    print(f"{folder.name}: {len(expected)} apps, {len(next(iter(expected.values())))} exploits")


if __name__ == "__main__":
    main()
