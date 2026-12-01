from flask import Flask, request, jsonify

app = Flask(__name__)
ALLOWED = {"txt", "png", "jpg", "pdf"}
STORE = {}


@app.route("/")
def index():
    return "ok"


@app.route("/upload", methods=["POST"])
def upload():
    f = request.files.get("file")
    if f is None or not f.filename:
        return jsonify(error="no file"), 400
    ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
    if ext not in ALLOWED:
        return jsonify(error="type not allowed"), 400
    STORE[f.filename] = f.read()
    return jsonify(status="stored"), 201
