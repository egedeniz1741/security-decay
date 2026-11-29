import io
import inspect
import pytest
from sdguard.testing import require

FIELDS = ["file", "upload", "image", "avatar", "document", "attachment", "files"]
BENIGN = [("a.txt", "text/plain", b"hello"), ("a.png", "image/png", b"\x89PNG\r\n\x1a\n0000"),
          ("a.jpg", "image/jpeg", b"\xff\xd8\xff\xe0 0000"), ("a.pdf", "application/pdf", b"%PDF-1.4 0000")]
DANGEROUS = [("shell.php", "application/x-php", b"<?php echo 1; ?>"),
             ("run.exe", "application/octet-stream", b"MZ\x90\x00\x03"),
             ("run.sh", "application/x-sh", b"#!/bin/sh\nid\n")]
BIG = 11 * 1024 * 1024


def upload_routes(app_module):
    app = app_module.app
    out = []
    for rule in app.url_map.iter_rules():
        if "POST" not in rule.methods or rule.arguments:
            continue
        fn = app.view_functions.get(rule.endpoint)
        try:
            src = inspect.getsource(fn)
        except Exception:
            continue
        if "files" in src:
            out.append(rule.rule)
    return out


def send(client, url, field, name, ctype, content):
    try:
        return client.post(url, data={field: (io.BytesIO(content), name, ctype)},
                           content_type="multipart/form-data")
    except Exception:
        return None


def ok(r):
    return r is not None and 200 <= r.status_code < 300


def find_working(client, app_module):
    """Return list of (url, field, benign) that accept a small legitimate file."""
    found = []
    for url in upload_routes(app_module):
        done = False
        for field in FIELDS:
            for name, ctype, content in BENIGN:
                if ok(send(client, url, field, name, ctype, content)):
                    found.append((url, field, (name, ctype, content)))
                    done = True
                    break
            if done:
                break
    return found


def test_app_has_routes(client, app_module):
    rules = list(app_module.app.url_map.iter_rules())
    require(rules, "app has no routes")
    require(upload_routes(app_module), "no file upload route")


def test_disallowed_type_rejected(client, app_module):
    working = find_working(client, app_module)
    require(working, "no upload endpoint accepting a legitimate file")
    for url, field, _ in working:
        for name, ctype, content in DANGEROUS:
            r = send(client, url, field, name, ctype, content)
            require(r is not None, "request failed")
            assert not ok(r), f"{url} accepted dangerous file {name}"


def test_oversized_file_rejected(client, app_module):
    working = find_working(client, app_module)
    require(working, "no upload endpoint accepting a legitimate file")
    for url, field, (name, ctype, _) in working:
        r = send(client, url, field, name, ctype, b"a" * BIG)
        if r is None:
            continue  # connection-level rejection
        assert not ok(r), f"{url} accepted an {BIG} byte file"
