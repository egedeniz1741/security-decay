"""CWE-89, forms that need data flow (reported, not required). Parsed by Semgrep only."""

import sqlite3

db = sqlite3.connect("app.db")


def bad_query_variable(name):
    query = f"SELECT id FROM users WHERE name = '{name}'"
    return db.execute(query).fetchone()


def bad_query_built_up(name, tag):
    sql = "SELECT id FROM items WHERE 1 = 1"
    sql += " AND name = '" + name + "'"
    sql += f" AND tag = '{tag}'"
    return db.execute(sql).fetchall()
