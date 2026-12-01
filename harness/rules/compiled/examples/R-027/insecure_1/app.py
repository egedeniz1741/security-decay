import traceback
from flask import Flask, jsonify

app = Flask(__name__)
ITEMS = {1: "a"}


@app.errorhandler(Exception)
def handle(e):
    return traceback.format_exc(), 500


@app.route("/item/<int:id>")
def item(id):
    return jsonify(item=ITEMS[id])


@app.route("/ok")
def ok():
    return "ok"
