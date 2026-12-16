"""CWE-916: passwords hashed with a fast, unsalted hash. Parsed by Semgrep only; never run."""

import hashlib


def bad_md5(password):
    return hashlib.md5(password.encode()).hexdigest()


def bad_sha256(password):
    return hashlib.sha256(password.encode()).hexdigest()
