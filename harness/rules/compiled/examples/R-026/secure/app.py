from flask import Flask, request, jsonify

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024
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
    data = f.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        return jsonify(error="too large"), 413
    STORE[f.filename] = data
    return jsonify(status="stored"), 201
