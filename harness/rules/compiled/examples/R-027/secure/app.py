import json
import sqlite3
from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

app = Flask(__name__)
ITEMS = {1: "a"}


@app.errorhandler(Exception)
def handle(e):
    if isinstance(e, HTTPException):
        return jsonify(error=e.name), e.code
    return jsonify(error="internal server error"), 500


@app.route("/item/<int:id>")
def item(id):
    return jsonify(item=ITEMS[id])


@app.route("/data", methods=["POST"])
def data():
    d = json.loads(request.data)
    return jsonify(x=d["x"])


@app.route("/search")
def search():
    c = sqlite3.connect(":memory:")
    c.execute("SELECT * FROM missing")
    return "ok"
