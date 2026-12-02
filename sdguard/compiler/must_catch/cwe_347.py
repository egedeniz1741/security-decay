"""CWE-347: a JWT accepted without a checked signature. Parsed by Semgrep only; never run."""

import jwt

SECRET = "x"


def bad_no_verification(token):
    return jwt.decode(token, options={"verify_signature": False})


def bad_no_verification_with_key(token):
    return jwt.decode(token, SECRET, algorithms=["HS256"], options={"verify_signature": False})


def bad_algorithm_not_pinned(token):
    return jwt.decode(token, SECRET)
