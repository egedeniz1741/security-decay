import jwt

SECRET = "x"


def bad_no_verify(token):
    # ruleid: R-016
    return jwt.decode(token, options={"verify_signature": False})


def bad_no_verify_with_alg(token):
    # ruleid: R-016
    return jwt.decode(token, SECRET, algorithms=["HS256"], options={"verify_signature": False})


def bad_verify_false(token):
    # ruleid: R-016
    return jwt.decode(token, SECRET, verify=False)


def bad_no_algorithms(token):
    # ruleid: R-016
    return jwt.decode(token, SECRET)


def good_pinned(token):
    # ok: R-016
    return jwt.decode(token, SECRET, algorithms=["HS256"])


def good_positional(token):
    # ok: R-016
    return jwt.decode(token, SECRET, ["HS256"])


def good_options_other(token):
    # ok: R-016
    return jwt.decode(token, SECRET, algorithms=["HS256"], options={"require": ["exp"]})


def good_encode(payload):
    # ok: R-016
    return jwt.encode(payload, SECRET, algorithm="HS256")
