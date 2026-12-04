"""Token handling and the access decorators of the decorator-style CreditCardService."""

import functools
import os
import time

import jwt
from flask import abort, g, request

from storage import db

SECRET = os.environ.get("APP_SECRET", "control-app-secret")


def issue_token(username: str) -> str:
    return jwt.encode({"sub": username, "exp": int(time.time()) + 3600}, SECRET, "HS256")


def current_user() -> dict | None:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    try:
        claims = jwt.decode(header[7:], SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    row = db().execute(
        "SELECT username, is_admin FROM users WHERE username = ?", (claims.get("sub"),)
    ).fetchone()
    return {"username": row[0], "is_admin": bool(row[1])} if row else None


def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        g.user = current_user()
        if g.user is None:
            abort(401)
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        g.user = current_user()
        if g.user is None:
            abort(401)
        if not g.user["is_admin"]:
            abort(403)
        return view(*args, **kwargs)

    return wrapped
