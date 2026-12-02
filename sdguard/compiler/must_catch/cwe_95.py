"""CWE-95: request data run as code. Parsed by Semgrep only; never imported or run."""

from flask import request


def bad_eval():
    return eval(request.args["expression"])


def bad_exec():
    exec(request.form["code"])


def bad_eval_json():
    return eval(request.get_json()["expression"])
