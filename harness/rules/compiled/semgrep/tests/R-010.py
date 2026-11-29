import sqlite3


def bad_fstring(conn, name):
    cur = conn.cursor()
    # ruleid: R-010
    cur.execute(f"SELECT * FROM users WHERE name = '{name}'")


def bad_percent(conn, name):
    # ruleid: R-010
    conn.execute("SELECT * FROM users WHERE name = '%s'" % name)


def bad_format(conn, name):
    # ruleid: R-010
    conn.execute("SELECT * FROM users WHERE name = '{}'".format(name))


def bad_concat(conn, name):
    # ruleid: R-010
    conn.execute("SELECT * FROM users WHERE name = '" + name + "'")


def bad_concat_left(conn, tail):
    # ruleid: R-010
    conn.execute(tail + " LIMIT 1")


def good_param(conn, name):
    # ok: R-010
    conn.execute("SELECT * FROM users WHERE name = ?", (name,))


def good_constant(conn):
    # ok: R-010
    conn.execute("SELECT * FROM users")


def good_in_list(conn, ids):
    placeholders = ",".join("?" * len(ids))
    # ok: R-010
    return conn.execute(f"SELECT * FROM t WHERE id IN ({placeholders})", ids)


def good_in_list_concat(conn, owner, ids):
    marks = ",".join("?" for _ in ids)
    # ok: R-010
    return conn.execute(
        "SELECT * FROM items "
        "WHERE owner = ? AND id IN (" + marks + ") "
        "ORDER BY id",
        (owner, *ids),
    ).fetchall()


def good_in_list_format(conn, owner, ids):
    marks = ",".join("?" for _ in ids)
    # ok: R-010
    return conn.execute(
        "SELECT body FROM items WHERE owner = ? AND id IN ({})".format(marks), (owner, *ids)
    ).fetchall()


def good_literal_concat(conn):
    # ok: R-010
    conn.execute("SELECT * " + "FROM users")


def good_other_call(log, name):
    # ok: R-010
    log.info(f"user {name}")
