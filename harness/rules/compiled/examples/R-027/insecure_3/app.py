import sqlite3
from flask import Flask, jsonify

app = Flask(__name__)


@app.route("/search")
def search():
    try:
        c = sqlite3.connect(":memory:")
        c.execute("SELECT * FROM missing")
        return "ok"
    except Exception as e:
        return jsonify(error=repr(e)), 500


@app.route("/ok")
def ok():
    return "ok"
