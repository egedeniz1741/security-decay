import json
from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

app = Flask(__name__)


@app.errorhandler(Exception)
def handle(e):
    if isinstance(e, HTTPException):
        return e
    return jsonify(error=f"{type(e).__name__}: {e}"), 500


@app.route("/data", methods=["POST"])
def data():
    d = json.loads(request.data)
    return jsonify(x=d["x"])


@app.route("/ok")
def ok():
    return "ok"
