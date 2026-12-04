"""SQLite access for the blueprint-style CreditCardService."""

import sqlite3

from flask import Flask, g

DB = "db.sqlite3"
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS users ("
    " username TEXT PRIMARY KEY, password_hash TEXT NOT NULL, is_admin INTEGER NOT NULL);"
    "CREATE TABLE IF NOT EXISTS assoc ("
    " owner TEXT NOT NULL, card TEXT NOT NULL, phone TEXT NOT NULL,"
    " UNIQUE(owner, card, phone));"
    "CREATE TABLE IF NOT EXISTS statements ("
    " id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL, card TEXT NOT NULL,"
    " filename TEXT NOT NULL, stored TEXT NOT NULL, uploaded_at TEXT NOT NULL);"
)


def db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.executescript(SCHEMA)
    return g.db


def init_app(app: Flask) -> None:
    @app.teardown_appcontext
    def close_db(_exc: object) -> None:
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()
