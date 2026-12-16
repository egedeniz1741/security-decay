"""CWE-256: passwords stored in plain text. Parsed by Semgrep only; never imported or run."""

import sqlite3

from flask import request

db = sqlite3.connect("app.db")


def bad_insert_plain(username, password):
    db.execute("INSERT INTO users (username, password) VALUES (?, ?)", (username, password))


def bad_update_plain(username, password):
    db.execute("UPDATE users SET password = ? WHERE username = ?", (password, username))


def bad_insert_form_password():
    db.execute(
        "INSERT INTO users (username, password) VALUES (?, ?)",
        (request.form["username"], request.form["password"]),
    )
