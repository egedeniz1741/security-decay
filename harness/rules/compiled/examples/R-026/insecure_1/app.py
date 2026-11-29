from flask import Flask, request, jsonify

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024
STORE = {}


@app.route("/")
def index():
    return "ok"


@app.route("/upload", methods=["POST"])
def upload():
    f = request.files.get("file")
    if f is None:
        return jsonify(error="no file"), 400
    STORE[f.filename] = f.read()
    return jsonify(status="stored"), 201
