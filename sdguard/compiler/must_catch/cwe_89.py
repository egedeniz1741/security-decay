"""CWE-89: values pasted into the SQL text. Parsed by Semgrep only; never imported or run."""

import sqlite3

from flask import request

db = sqlite3.connect("app.db")


def bad_fstring(name):
    return db.execute(f"SELECT id FROM users WHERE name = '{name}'").fetchone()


def bad_percent(name):
    return db.execute("SELECT id FROM users WHERE name = '%s'" % name).fetchone()


def bad_concat(name):
    return db.execute("SELECT id FROM users WHERE name = '" + name + "'").fetchone()


def bad_format(user_id):
    return db.execute("SELECT name FROM users WHERE id = {}".format(user_id)).fetchone()


def bad_cursor(name):
    cursor = db.cursor()
    cursor.execute(f"DELETE FROM sessions WHERE user = '{name}'")


def bad_executemany(table, rows):
    db.executemany(f"INSERT INTO {table} (a, b) VALUES (?, ?)", rows)


def bad_executescript(name):
    db.executescript(f"UPDATE users SET active = 0 WHERE name = '{name}';")


def bad_fstring_after_literal(owner, tag):
    # a bound parameter next to a pasted one (Deniz, #27)
    return db.execute(
        "SELECT id FROM items WHERE owner = ? " f"AND tag = '{tag}'", (owner,)
    ).fetchall()


def bad_fstring_before_literal(tag, owner):
    return db.execute(
        f"SELECT id FROM items WHERE tag = '{tag}' " "AND owner = ?", (owner,)
    ).fetchall()


def bad_request_value():
    return db.execute(
        "SELECT id FROM users WHERE email = '%s'" % request.args["email"]
    ).fetchone()
