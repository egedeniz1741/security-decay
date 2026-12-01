import hashlib
import sqlite3
from flask import request
from werkzeug.security import generate_password_hash


def bad_insert(db, username, password):
    # ruleid: R-015
    db.execute("INSERT INTO users (username, password) VALUES (?, ?)", (username, password))


def bad_update(db, user_id, password):
    # ruleid: R-015
    db.execute("UPDATE users SET password = ? WHERE id = ?", [password, user_id])


def bad_form(db):
    # ruleid: R-015
    db.execute("INSERT INTO users (name, password) VALUES (?, ?)", ("a", request.form["password"]))


def bad_unsalted(password):
    # ruleid: R-015
    return hashlib.sha256(password.encode()).hexdigest()


def good_insert(db, username, password):
    password_hash = generate_password_hash(password)
    # ok: R-015
    db.execute("INSERT INTO users (username, password) VALUES (?, ?)", (username, password_hash))


def good_update(db, user_id, password):
    # ok: R-015
    db.execute("UPDATE users SET password = ? WHERE id = ?", (generate_password_hash(password), user_id))


def good_other_table(db, name, password):
    # ok: R-015
    db.execute("INSERT INTO logs (name) VALUES (?)", (name,))


def good_salted(salt, password):
    # ok: R-015
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600000)


PASSWORD_MIN_LENGTH = 12
