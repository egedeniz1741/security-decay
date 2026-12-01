import json
import pickle

import yaml
from flask import Flask, request

app = Flask(__name__)


@app.route("/eval")
def bad_eval():
    # ruleid: R-011
    return str(eval(request.args.get("e")))


@app.route("/exec", methods=["POST"])
def bad_exec():
    code = request.form["code"]
    # ruleid: R-011
    exec(code)
    return "ok"


@app.route("/pickle", methods=["POST"])
def bad_pickle():
    blob = request.get_data()
    # ruleid: R-011
    obj = pickle.loads(blob)
    return str(obj)


@app.route("/yaml", methods=["POST"])
def bad_yaml():
    # ruleid: R-011
    cfg = yaml.load(request.data, Loader=yaml.Loader)
    return str(cfg)


@app.route("/yaml2", methods=["POST"])
def bad_yaml_default():
    body = request.data
    # ruleid: R-011
    cfg = yaml.load(body)
    return str(cfg)


@app.route("/good1")
def good_eval_constant():
    # ok: R-011
    return str(eval("1 + 1"))


@app.route("/good2", methods=["POST"])
def good_safe_load():
    # ok: R-011
    cfg = yaml.safe_load(request.data)
    return str(cfg)


@app.route("/good3", methods=["POST"])
def good_safe_loader():
    # ok: R-011
    cfg = yaml.load(request.data, Loader=yaml.SafeLoader)
    return str(cfg)


@app.route("/good4", methods=["POST"])
def good_json():
    # ok: R-011
    data = json.loads(request.data)
    return str(data)


def good_pickle_local():
    blob = b"\x80\x04N."
    # ok: R-011
    return pickle.loads(blob)
