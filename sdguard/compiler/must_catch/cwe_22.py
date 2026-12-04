"""CWE-22: a client-chosen name used as a path. Parsed by Semgrep only; never imported or run."""

import os

from flask import request, send_file

UPLOADS = "uploads"


def bad_save_upload_name():
    upload = request.files["file"]
    upload.save(os.path.join(UPLOADS, upload.filename))


def bad_open_form_name():
    with open(os.path.join(UPLOADS, request.form["name"]), "wb") as out:
        out.write(request.files["file"].read())


def bad_send_query_name():
    return send_file(os.path.join(UPLOADS, request.args["name"]))


def bad_fstring_path():
    name = request.args.get("name")
    return send_file(f"{UPLOADS}/{name}")
