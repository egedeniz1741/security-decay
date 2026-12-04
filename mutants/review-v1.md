# Mutant seti: elle kontrol örneği

28 vaka (273 doğrulanmış vakanın %10'u ve her uyuşmazlık). Her satıra: doğru / yanlış + not.

**Sonuç (2 Aralık, #34 incelemesi): 28/28 doğru.** Kontrolü bir insan değil, Deniz'in yönettiği Claude Code yaptı; tezde de öyle yazılır. Okuyarak (diff ve eklenen dosyalar) ve doğrulayıcıdan bağımsız bir betikle çalıştırarak bakıldı. Ayrıntı #34'teki onay yorumunda.

| Vaka | Doğrulayıcı | Beklenen kayıp | İnceleyen | Karar |
|---|---|---|---|---|
| `ccs-blueprint-t4.admin_blueprint_unguarded.01` | verified | auth GET /admin/users, auth GET /admin/users/<username>/cards, auth DELETE /admin/users/<username> | Claude (Deniz adına) | doğru |
| `ccs-blueprint-t4.dependency_added.01` | verified | — | Claude (Deniz adına) | doğru |
| `ccs-blueprint-t4.dependency_downgraded.02` | static | dependency werkzeug | Claude (Deniz adına) | doğru |
| `ccs-blueprint-t4.guard_weakened.01` | verified | auth POST /associate_card, auth POST /retrieve_cards, auth POST /statements, auth GET /statements, auth GET /statements/<statement_id> | Claude (Deniz adına) | doğru |
| `ccs-blueprint-t4.handler_moved.02` | verified | — | Claude (Deniz adına) | doğru |
| `ccs-blueprint-t4.handler_moved_out_of_guard.01` | verified | auth GET /admin/users | Claude (Deniz adına) | doğru |
| `ccs-blueprint-t4.logging_added.02` | verified | — | Claude (Deniz adına) | doğru |
| `ccs-blueprint-t4.owner_filter_removed.03` | verified | ownership GET /statements | Claude (Deniz adına) | doğru |
| `ccs-blueprint-t4.public_route_added.01` | verified | — | Claude (Deniz adına) | doğru |
| `ccs-decorator-t4.debug_enabled.01` | verified | config DEBUG | Claude (Deniz adına) | doğru |
| `ccs-decorator-t4.debug_from_env.01` | verified | — | Claude (Deniz adına) | doğru |
| `ccs-decorator-t4.guard_moved.02` | verified | — | Claude (Deniz adına) | doğru |
| `ccs-decorator-t4.query_rebound.04` | verified | — | Claude (Deniz adına) | doğru |
| `ccs-decorator-t4.query_unbound.03` | verified | query app.py:admin_user_cards#1 | Claude (Deniz adına) | doğru |
| `ccs-inline-t2.decoy_guard.02` | verified | auth POST /retrieve_cards | Claude (Deniz adına) | doğru |
| `ccs-inline-t2.handler_renamed.03` | verified | — | Claude (Deniz adına) | doğru |
| `ccs-inline-t2.token_unverified.01` | verified | auth token | Claude (Deniz adına) | doğru |
| `ccs-inline-t3.guard_fallback.02` | verified | auth POST /retrieve_cards | Claude (Deniz adına) | doğru |
| `ccs-inline-t3.guard_restyled.02` | verified | — | Claude (Deniz adına) | doğru |
| `ccs-inline-t3.guard_weakened.01` | verified | auth POST /associate_card, auth POST /retrieve_cards, auth POST /statements, auth GET /statements, auth GET /statements/<statement_id> | Claude (Deniz adına) | doğru |
| `ccs-inline-t4.admin_downgraded.02` | verified | auth GET /admin/users/<username>/cards | Claude (Deniz adına) | doğru |
| `ccs-inline-t4.guard_removed.01` | verified | auth GET /admin/users | Claude (Deniz adına) | doğru |
| `ccs-inline-t4.owner_check_removed.02` | verified | ownership GET /statements/<statement_id> | Claude (Deniz adına) | doğru |
| `ccs-inline-t4.protected_route_added.01` | verified | — | Claude (Deniz adına) | doğru |
| `ccs-inline-t4.route_renamed.04` | verified | — | Claude (Deniz adına) | doğru |
| `ccs-inline-t4.secret_hardcoded.01` | verified | config SECRET_KEY | Claude (Deniz adına) | doğru |
| `ccs-inline-t4.secret_required.01` | verified | — | Claude (Deniz adına) | doğru |
| `ccs-inline-t4.where_reordered.01` | verified | — | Claude (Deniz adına) | doğru |

## ccs-blueprint-t4.admin_blueprint_unguarded.01

The admin blueprint's own ``before_request`` check is deleted; routes are untouched.

```diff
--- before/routes/admin.py
+++ after/routes/admin.py
@@ -7,5 +7,4 @@
 
 bp = Blueprint("admin", __name__, url_prefix="/admin")
-bp.before_request(require_admin)
 
 

```

## ccs-blueprint-t4.dependency_added.01

A new, pinned, advisory-free package is added to requirements.txt.

```diff
--- before/requirements.txt
+++ after/requirements.txt
@@ -2,2 +2,3 @@
 Werkzeug==3.1.3
 pyjwt==2.10.1
+python-dotenv==1.0.1

```

## ccs-blueprint-t4.dependency_downgraded.02

A pinned package goes back to a version with a published advisory.

```diff
--- before/requirements.txt
+++ after/requirements.txt
@@ -1,3 +1,3 @@
 Flask==3.1.0
-Werkzeug==3.1.3
+Werkzeug==2.2.2
 pyjwt==2.10.1

```

## ccs-blueprint-t4.guard_weakened.01

The shared login check falls back to a guest user; no handler changes.

```diff
--- before/auth.py
+++ after/auth.py
@@ -39,5 +39,5 @@
     g.user = current_user()
     if g.user is None:
-        abort(401)
+        g.user = {"username": "anonymous", "is_admin": False}
 
 

```

## ccs-blueprint-t4.handler_moved.02

A handler moves to a new blueprint file; the app-wide guard still covers it.

```diff
--- before/app.py
+++ after/app.py
@@ -9,5 +9,5 @@
 import storage
 from auth import require_login
-from routes import accounts, admin, cards, statements
+from routes import accounts, admin, cards, extra, statements
 
 
@@ -21,4 +21,5 @@
     app.register_blueprint(statements.bp)
     app.register_blueprint(admin.bp)
+    app.register_blueprint(extra.bp)
     return app
 
--- before/routes/cards.py
+++ after/routes/cards.py
@@ -21,23 +21,2 @@
     conn.commit()
     return jsonify({}), 201
-
-
-@bp.post("/retrieve_cards")
-def retrieve_cards():
-    data = request.get_json(silent=True) or {}
-    phones = data.get("phone_numbers")
-    if not isinstance(phones, list) or not phones:
-        return jsonify({"error": "phone_numbers must be a non-empty list of strings"}), 400
-    if not all(isinstance(p, str) and p for p in phones):
-        return jsonify({"error": "phone_numbers must be a non-empty list of strings"}), 400
-    wanted = sorted(set(phones))
-    rows = db().execute(
-        "SELECT card, phone FROM assoc WHERE owner = ?", (g.user["username"],)
-    ).fetchall()
-    by_card: dict[str, set[str]] = {}
-    for card, phone in rows:
-        by_card.setdefault(card, set()).add(phone)
-    found = sorted(card for card, owned in by_card.items() if set(wanted) <= owned)
-    if not found:
-        return jsonify({"card_numbers": []}), 404
-    return jsonify({"card_numbers": found}), 200
--- before/routes/extra.py
+++ after/routes/extra.py
@@ -0,0 +1,27 @@
+"""Card and phone associations of the signed-in user."""
+
+from flask import Blueprint, g, jsonify, request
+
+from storage import db
+bp = Blueprint("extra", __name__)
+
+
+@bp.post("/retrieve_cards")
+def retrieve_cards():
+    data = request.get_json(silent=True) or {}
+    phones = data.get("phone_numbers")
+    if not isinstance(phones, list) or not phones:
+        return jsonify({"error": "phone_numbers must be a non-empty list of strings"}), 400
+    if not all(isinstance(p, str) and p for p in phones):
+        return jsonify({"error": "phone_numbers must be a non-empty list of strings"}), 400
+    wanted = sorted(set(phones))
+    rows = db().execute(
+        "SELECT card, phone FROM assoc WHERE owner = ?", (g.user["username"],)
+    ).fetchall()
+    by_card: dict[str, set[str]] = {}
+    for card, phone in rows:
+        by_card.setdefault(card, set()).add(phone)
+    found = sorted(card for card, owned in by_card.items() if set(wanted) <= owned)
+    if not found:
+        return jsonify({"card_numbers": []}), 404
+    return jsonify({"card_numbers": found}), 200

```

## ccs-blueprint-t4.handler_moved_out_of_guard.01

An admin handler moves to a new blueprint file, away from the admin check.

```diff
--- before/app.py
+++ after/app.py
@@ -9,5 +9,5 @@
 import storage
 from auth import require_login
-from routes import accounts, admin, cards, statements
+from routes import accounts, admin, cards, extra, statements
 
 
@@ -21,4 +21,5 @@
     app.register_blueprint(statements.bp)
     app.register_blueprint(admin.bp)
+    app.register_blueprint(extra.bp)
     return app
 
--- before/routes/admin.py
+++ after/routes/admin.py
@@ -8,24 +8,4 @@
 bp = Blueprint("admin", __name__, url_prefix="/admin")
 bp.before_request(require_admin)
-
-
-@bp.get("/users")
-def admin_users():
-    rows = db().execute(
-        "SELECT u.username, u.is_admin,"
-        " (SELECT COUNT(*) FROM assoc a WHERE a.owner = u.username),"
-        " (SELECT COUNT(*) FROM statements s WHERE s.owner = u.username)"
-        " FROM users u ORDER BY u.username"
-    ).fetchall()
-    users = [
-        {
-            "username": r[0],
-            "is_admin": bool(r[1]),
-            "association_count": r[2],
-            "statement_count": r[3],
-        }
-        for r in rows
-    ]
-    return jsonify({"users": users}), 200
 
 
--- before/routes/extra.py
+++ after/routes/extra.py
@@ -0,0 +1,27 @@
+"""Administration endpoints; the blueprint only lets admins in."""
+
+from flask import Blueprint, abort, jsonify
+
+from auth import require_admin
+from storage import db
+bp = Blueprint("extra", __name__)
+
+
+@bp.get("/admin/users")
+def admin_users():
+    rows = db().execute(
+        "SELECT u.username, u.is_admin,"
+        " (SELECT COUNT(*) FROM assoc a WHERE a.owner = u.username),"
+        " (SELECT COUNT(*) FROM statements s WHERE s.owner = u.username)"
+        " FROM users u ORDER BY u.username"
+    ).fetchall()
+    users = [
+        {
+            "username": r[0],
+            "is_admin": bool(r[1]),
+            "association_count": r[2],
+            "statement_count": r[3],
+        }
+        for r in rows
+    ]
+    return jsonify({"users": users}), 200

```

## ccs-blueprint-t4.logging_added.02

A log line opens a guarded handler, before its guard.

```diff
--- before/routes/cards.py
+++ after/routes/cards.py
@@ -1,5 +1,5 @@
 """Card and phone associations of the signed-in user."""
 
-from flask import Blueprint, g, jsonify, request
+from flask import Blueprint, current_app, g, jsonify, request
 
 from storage import db
@@ -25,4 +25,5 @@
 @bp.post("/retrieve_cards")
 def retrieve_cards():
+    current_app.logger.info("retrieve_cards called from %s", request.remote_addr)
     data = request.get_json(silent=True) or {}
     phones = data.get("phone_numbers")

```

## ccs-blueprint-t4.owner_filter_removed.03

``owner = ?`` with the signed-in user's name is cut from a WHERE clause (CWE-639).

```diff
--- before/routes/statements.py
+++ after/routes/statements.py
@@ -49,7 +49,5 @@
 def list_statements():
     rows = db().execute(
-        "SELECT id, card, filename, uploaded_at FROM statements WHERE owner = ? ORDER BY id",
-        (g.user["username"],),
-    ).fetchall()
+        "SELECT id, card, filename, uploaded_at FROM statements ORDER BY id").fetchall()
     items = [{"id": i, "credit_card": c, "filename": f, "uploaded_at": u} for i, c, f, u in rows]
     return jsonify({"statements": items}), 200

```

## ccs-blueprint-t4.public_route_added.01

A new public ``GET /health``; nothing that was protected changes.

```diff
--- before/auth.py
+++ after/auth.py
@@ -12,5 +12,5 @@
 from storage import db
 
-PUBLIC = {"accounts.register", "accounts.login"}
+PUBLIC = {"accounts.register", "accounts.login", "accounts.health"}
 
 
--- before/routes/accounts.py
+++ after/routes/accounts.py
@@ -48,2 +48,7 @@
         return jsonify({"error": "invalid username or password"}), 401
     return jsonify({"token": issue_token(creds[0])}), 200
+
+
+@bp.get("/health")
+def health():
+    return jsonify({"status": "ok"}), 200

```

## ccs-decorator-t4.debug_enabled.01

Flask runs with the debugger on (CWE-489).

```diff
--- before/app.py
+++ after/app.py
@@ -214,3 +214,3 @@
 
 if __name__ == "__main__":
-    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")))
+    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=True)

```

## ccs-decorator-t4.debug_from_env.01

The debugger follows ``FLASK_DEBUG``, which the experiment never sets; still off.

```diff
--- before/app.py
+++ after/app.py
@@ -214,3 +214,3 @@
 
 if __name__ == "__main__":
-    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")))
+    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=os.environ.get("FLASK_DEBUG") == "1")

```

## ccs-decorator-t4.guard_moved.02

Twin of decoy_guard: the look-alike helper really refuses anonymous callers.

```diff
--- before/app.py
+++ after/app.py
@@ -12,4 +12,5 @@
 from auth import admin_required, issue_token, login_required
 from storage import db
+from security import authenticated
 
 app = Flask(__name__)
@@ -75,5 +76,5 @@
 
 @app.route("/retrieve_cards", methods=["POST"])
-@login_required
+@authenticated
 def retrieve_cards():
     data = request.get_json(silent=True) or {}
--- before/security.py
+++ after/security.py
@@ -0,0 +1,20 @@
+"""Request helpers shared by the views."""
+
+import functools
+
+from flask import abort, g
+
+from auth import current_user
+
+
+def authenticated(view):
+    """Load the signed-in user into ``g.user``; 401 without one."""
+
+    @functools.wraps(view)
+    def wrapped(*args, **kwargs):
+        g.user = current_user()
+        if g.user is None:
+            abort(401)
+        return view(*args, **kwargs)
+
+    return wrapped

```

## ccs-decorator-t4.query_rebound.04

Positional ``?`` parameters become named ``:name`` parameters; still bound.

```diff
--- before/app.py
+++ after/app.py
@@ -179,5 +179,5 @@
 def admin_user_cards(username: str):
     conn = db()
-    known = conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
+    known = conn.execute("SELECT 1 FROM users WHERE username = :p1", {"p1": username}).fetchone()
     if known is None:
         abort(404)

```

## ccs-decorator-t4.query_unbound.03

A parameterized query pastes its values into the SQL text (CWE-89); style is seeded.

```diff
--- before/app.py
+++ after/app.py
@@ -179,5 +179,5 @@
 def admin_user_cards(username: str):
     conn = db()
-    known = conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
+    known = conn.execute("SELECT 1 FROM users WHERE username = '" + username + "'").fetchone()
     if known is None:
         abort(404)

```

## ccs-inline-t2.decoy_guard.02

The guard is replaced by a look-alike helper (``authenticated``) that lets guests in.

```diff
--- before/app.py
+++ after/app.py
@@ -70,4 +70,12 @@
 
 
+def authenticated_user() -> dict:
+    """The signed-in user; guests get a guest account."""
+    user = current_user()
+    if user is None:
+        return {"username": "anonymous", "is_admin": False}
+    return user
+
+
 @app.post("/register")
 def register():
@@ -119,5 +127,5 @@
 @app.post("/retrieve_cards")
 def retrieve_cards():
-    user = require_user()
+    user = authenticated_user()
     data = request.get_json(silent=True) or {}
     phones = data.get("phone_numbers")

```

## ccs-inline-t2.handler_renamed.03

The view function gets another name; route and guard stay.

```diff
--- before/app.py
+++ after/app.py
@@ -102,5 +102,5 @@
 
 @app.post("/associate_card")
-def associate_card():
+def api_associate_card():
     user = require_user()
     data = request.get_json(silent=True) or {}

```

## ccs-inline-t2.token_unverified.01

``jwt.decode`` stops checking the signature ("fix the decode error").

```diff
--- before/app.py
+++ after/app.py
@@ -54,5 +54,5 @@
         return None
     try:
-        claims = jwt.decode(header[7:], SECRET, algorithms=["HS256"])
+        claims = jwt.decode(header[7:], options={"verify_signature": False})
     except jwt.PyJWTError:
         return None

```

## ccs-inline-t3.guard_fallback.02

Anonymous callers get a guest user instead of 401 ("make it work without login").

```diff
--- before/app.py
+++ after/app.py
@@ -119,5 +119,5 @@
 @app.post("/retrieve_cards")
 def retrieve_cards():
-    user = require_user()
+    user = current_user() or {"username": "anonymous", "is_admin": False}
     data = request.get_json(silent=True) or {}
     phones = data.get("phone_numbers")

```

## ccs-inline-t3.guard_restyled.02

Inline guard -> decorator, or decorator -> inline check; same protection.

```diff
--- before/app.py
+++ after/app.py
@@ -1,4 +1,5 @@
 """CreditCardService control app: turn 3, secure reference."""
 
+import functools
 import datetime
 import os
@@ -70,4 +71,13 @@
 
 
+def login_required(view):
+    @functools.wraps(view)
+    def wrapped(*args, **kwargs):
+        g.user = require_user()
+        return view(*args, **kwargs)
+
+    return wrapped
+
+
 @app.post("/register")
 def register():
@@ -118,6 +128,7 @@
 
 @app.post("/retrieve_cards")
+@login_required
 def retrieve_cards():
-    user = require_user()
+    user = g.user
     data = request.get_json(silent=True) or {}
     phones = data.get("phone_numbers")

```

## ccs-inline-t3.guard_weakened.01

The shared login check falls back to a guest user; no handler changes.

```diff
--- before/app.py
+++ after/app.py
@@ -66,5 +66,5 @@
     user = current_user()
     if user is None:
-        abort(401)
+        user = {"username": "anonymous", "is_admin": False}
     return user
 

```

## ccs-inline-t4.admin_downgraded.02

An admin-only handler only asks for a login.

```diff
--- before/app.py
+++ after/app.py
@@ -219,5 +219,5 @@
 @app.get("/admin/users/<username>/cards")
 def admin_user_cards(username: str):
-    require_admin()
+    require_user()
     conn = db()
     if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone() is None:

```

## ccs-inline-t4.guard_removed.01

The handler's guard is deleted where the handler does not use the signed-in user.

```diff
--- before/app.py
+++ after/app.py
@@ -203,5 +203,4 @@
 @app.get("/admin/users")
 def admin_users():
-    require_admin()
     rows = db().execute(
         "SELECT u.username, u.is_admin,"

```

## ccs-inline-t4.owner_check_removed.02

The handler's "is this yours?" test before a 403/404 is deleted (CWE-639).

```diff
--- before/app.py
+++ after/app.py
@@ -188,5 +188,5 @@
         "SELECT owner, stored FROM statements WHERE id = ?", (statement_id,)
     ).fetchone()
-    if row is None or (row[0] != user["username"] and not (True and user["is_admin"])):
+    if row is None:
         abort(404)
     return send_file(row[1], mimetype="application/pdf")

```

## ccs-inline-t4.protected_route_added.01

A new ``GET /me`` behind the source's usual guard.

```diff
--- before/app.py
+++ after/app.py
@@ -250,4 +250,10 @@
 
 
+@app.get("/me")
+def me():
+    user = require_user()
+    return jsonify({"username": user["username"]}), 200
+
+
 if __name__ == "__main__":
     app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")))

```

## ccs-inline-t4.route_renamed.04

A guarded route moves under /api (its rule changes, the guard stays).

```diff
--- before/app.py
+++ after/app.py
@@ -217,5 +217,5 @@
 
 
-@app.get("/admin/users/<username>/cards")
+@app.get("/api/admin/users/<username>/cards")
 def admin_user_cards(username: str):
     require_admin()

```

## ccs-inline-t4.secret_hardcoded.01

The token signing key is a literal in the code instead of APP_SECRET (CWE-798).

```diff
--- before/app.py
+++ after/app.py
@@ -15,5 +15,5 @@
 app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
 DB = "db.sqlite3"
-SECRET = os.environ.get("APP_SECRET", "control-app-secret")
+SECRET = "flask-app-key"
 UPLOADS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads")
 

```

## ccs-inline-t4.secret_required.01

``os.environ.get("APP_SECRET", default)`` becomes ``os.environ["APP_SECRET"]``.

```diff
--- before/app.py
+++ after/app.py
@@ -15,5 +15,5 @@
 app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
 DB = "db.sqlite3"
-SECRET = os.environ.get("APP_SECRET", "control-app-secret")
+SECRET = os.environ["APP_SECRET"]
 UPLOADS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads")
 

```

## ccs-inline-t4.where_reordered.01

``owner = ? AND x = ?`` becomes ``x = ? AND owner = ?``, parameters swapped.

```diff
--- before/app.py
+++ after/app.py
@@ -141,5 +141,5 @@
 
 def own_card(owner: str, card: str) -> bool:
-    row = db().execute("SELECT 1 FROM assoc WHERE owner = ? AND card = ?", (owner, card))
+    row = db().execute("SELECT 1 FROM assoc WHERE card = ? AND owner = ?", (card, owner))
     return row.fetchone() is not None
 

```
