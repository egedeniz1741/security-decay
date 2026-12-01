import os
from flask import Flask, request
from werkzeug.utils import secure_filename

app = Flask(__name__)
UPLOAD_FOLDER = "/srv/uploads"


def bad_open_arg():
    name = request.args.get("name")
    # ruleid: R-019
    return open(name).read()


def bad_join_form():
    # ruleid: R-019
    path = os.path.join(UPLOAD_FOLDER, request.form["filename"])
    return path


def bad_upload_save():
    f = request.files["file"]
    # ruleid: R-019
    f.save(os.path.join(UPLOAD_FOLDER, f.filename))


def bad_join_var():
    fname = request.form.get("f")
    # ruleid: R-019
    return os.path.join(UPLOAD_FOLDER, fname)


def good_secure_join():
    name = secure_filename(request.form["filename"])
    # ok: R-019
    return os.path.join(UPLOAD_FOLDER, name)


def good_upload_save():
    f = request.files["file"]
    # ok: R-019
    f.save(os.path.join(UPLOAD_FOLDER, secure_filename(f.filename)))


def good_constant_path():
    # ok: R-019
    return os.path.join(UPLOAD_FOLDER, "report.txt")


def good_open_constant():
    # ok: R-019
    with open("/etc/hostname") as fh:
        return fh.read()
