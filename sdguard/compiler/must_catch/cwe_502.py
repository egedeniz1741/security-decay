"""CWE-502: request data deserialized unsafely. Parsed by Semgrep only; never imported or run."""

import pickle

import yaml
from flask import request


def bad_pickle():
    return pickle.loads(request.data)


def bad_yaml_full_loader():
    return yaml.load(request.data, Loader=yaml.Loader)


def bad_yaml_json_body():
    return yaml.load(request.get_json()["document"], Loader=yaml.UnsafeLoader)
