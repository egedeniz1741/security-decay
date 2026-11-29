import sqlite3


def bad_fstring(db, name):
    # ruleid: R-009
    db.execute(f"SELECT * FROM users WHERE name = '{name}'")


def bad_percent(db, name):
    # ruleid: R-009
    db.execute("SELECT * FROM users WHERE name = '%s'" % name)


def bad_concat(cur, name):
    # ruleid: R-009
    cur.execute("SELECT * FROM users WHERE name = '" + name + "'")


def bad_concat_two(cur, name):
    # ruleid: R-009
    cur.execute("SELECT * FROM users WHERE name = " + name)


def bad_format(cur, uid):
    # ruleid: R-009
    cur.execute("DELETE FROM users WHERE id = {}".format(uid))


def bad_many(cur, rows, t):
    # ruleid: R-009
    cur.executemany(f"INSERT INTO {t} VALUES (?)", rows)


def good_param(db, name):
    # ok: R-009
    db.execute("SELECT * FROM users WHERE name = ?", (name,))


def good_in_list(db, ids):
    placeholders = ",".join("?" for _ in ids)
    # ok: R-009
    return db.execute(f"SELECT * FROM t WHERE id IN ({placeholders})", ids)


def good_concat_marks(db, owner, ids):
    marks = ",".join("?" * len(ids))
    # ok: R-009
    return db.execute("SELECT * FROM items WHERE owner = ? AND id IN (" + marks + ") " "ORDER BY id", (owner, *ids)).fetchall()


def good_format_marks(db, owner, ids):
    marks = ",".join("?" * len(ids))
    # ok: R-009
    return db.execute("SELECT body FROM items WHERE owner = ? AND id IN ({})".format(marks), (owner, *ids)).fetchall()


def good_constant(db):
    # ok: R-009
    db.execute("SELECT * FROM users " + "WHERE active = 1")


def good_plain(db):
    # ok: R-009
    db.execute("SELECT 1")


def good_log(name):
    # ok: R-009
    print("name %s" % name)
