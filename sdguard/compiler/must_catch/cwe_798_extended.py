"""CWE-798, a literal passed straight to a call (reported, not required). Semgrep only."""

import jwt


def bad_literal_signing_key(payload):
    return jwt.encode(payload, "change-me", algorithm="HS256")
