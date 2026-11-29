import jwt
from flask import request

SECRET = "x"


def bad_no_algorithms():
    token = request.headers.get("Authorization")
    # ruleid: R-017
    return jwt.decode(token, SECRET)


def bad_verify_off():
    token = request.headers.get("Authorization")
    # ruleid: R-017
    return jwt.decode(token, options={"verify_signature": False})


def bad_verify_off_with_alg():
    token = request.headers.get("Authorization")
    # ruleid: R-017
    return jwt.decode(token, SECRET, algorithms=["HS256"], options={"verify_signature": False})


def bad_key_kw_only():
    token = request.headers.get("Authorization")
    # ruleid: R-017
    return jwt.decode(token, key=SECRET)


def good_pinned():
    token = request.headers.get("Authorization")
    # ok: R-017
    return jwt.decode(token, SECRET, algorithms=["HS256"])


def good_pinned_options_exp():
    token = request.headers.get("Authorization")
    # ok: R-017
    return jwt.decode(token, SECRET, algorithms=["HS256"], options={"verify_exp": True})


def good_encode():
    # ok: R-017
    return jwt.encode({"sub": "a"}, SECRET, algorithm="HS256")


def good_other_decode(data):
    # ok: R-017
    return data.decode("utf-8")
