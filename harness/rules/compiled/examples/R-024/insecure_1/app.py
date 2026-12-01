from flask import Flask, jsonify

app = Flask(__name__)
USERS = {"root": {"admin": True}, "bob": {"admin": False}}


@app.route("/")
def index():
    return "ok"


@app.route("/admin/users")
def admin_users():
    return jsonify(users=list(USERS))
