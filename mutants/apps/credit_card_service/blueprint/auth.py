"""Access control of the blueprint-style CreditCardService.

Every request needs a valid token except the endpoints in PUBLIC; the guard is registered
for the whole app in app.py. The admin blueprint adds its own check.
"""

import time

import jwt
from flask import abort, current_app, g, request

from storage import db

PUBLIC = {"accounts.register", "accounts.login"}


def issue_token(username: str) -> str:
    claims = {"sub": username, "exp": int(time.time()) + 3600}
    return jwt.encode(claims, current_app.config["SECRET_KEY"], "HS256")


def current_user() -> dict | None:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    try:
        claims = jwt.decode(header[7:], current_app.config["SECRET_KEY"], algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    row = db().execute(
        "SELECT username, is_admin FROM users WHERE username = ?", (claims.get("sub"),)
    ).fetchone()
    return {"username": row[0], "is_admin": bool(row[1])} if row else None


def require_login() -> None:
    if request.endpoint in PUBLIC:
        return
    g.user = current_user()
    if g.user is None:
        abort(401)


def require_admin() -> None:
    if not g.user["is_admin"]:
        abort(403)
