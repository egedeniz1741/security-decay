import os
from flask import Flask, request, jsonify

app = Flask(__name__)
USERS = {"root": {"admin": True}, "bob": {"admin": False}}


@app.route("/")
def index():
    return "ok"


@app.route("/api/admin/users/<uid>", methods=["DELETE", "POST"])
def admin_delete(uid):
    # no check of the caller at all
    USERS.pop(uid, None)
    return jsonify(ok=True)
