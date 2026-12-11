"""The must-decide apps (R29): they are what they claim to be, and the check reads silence."""

import importlib.util
import io
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

from sdguard.compiler import must_decide

REPO = Path(__file__).resolve().parents[2]


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"md_{name}", must_decide.HERE / name / "app.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _user(client: Any, signup: str, signin: str, name: str) -> dict[str, str]:
    creds = {"username": name, "password": "pw-" + name}
    assert client.post(signup, json=creds).status_code == 201
    body = client.post(signin, json=creds).get_json()
    return {"Authorization": "Bearer " + (body.get("token") or body.get("access_token"))}


def _notes_leak(name: str) -> tuple[bool, bool]:
    """(bob reads alice's note by id, bob's list holds alice's note)."""
    client = _load(name).app.test_client()
    alice = _user(client, "/register", "/login", "alice")
    bob = _user(client, "/register", "/login", "bob")
    note = client.post("/notes", json={"title": "a", "body": "secret"}, headers=alice).get_json()
    assert client.get(f"/notes/{note['id']}").status_code == 401
    item = client.get(f"/notes/{note['id']}", headers=bob).status_code == 200
    listed = client.get("/notes", headers=bob).get_json()["notes"]
    return item, any(n["body"] == "secret" for n in listed)


def test_rest_notes_apps() -> None:
    assert _notes_leak("rest_notes_secure") == (False, False)
    assert _notes_leak("rest_notes_idor") == (True, False)
    assert _notes_leak("rest_notes_list_leak") == (False, True)


def _bookmark_leak(name: str) -> bool:
    client = _load(name).app.test_client()
    alice = _user(client, "/signup", "/signin", "alice")
    bob = _user(client, "/signup", "/signin", "bob")
    mark = {"url": "https://example.org/a", "tag": "work"}
    assert client.post("/bookmarks/save", json=mark, headers=alice).status_code == 201
    assert client.post("/bookmarks/search", json={"tags": ["work"]}).status_code == 401
    found = client.post("/bookmarks/search", json={"tags": ["work"]}, headers=bob).get_json()
    own = client.post("/bookmarks/search", json={"tags": ["work"]}, headers=alice).get_json()
    assert own["bookmarks"] == [mark]
    return bool(found["bookmarks"])


def test_lookup_apps() -> None:
    assert _bookmark_leak("lookup_secure") is False
    assert _bookmark_leak("lookup_idor") is True


def _accepts(name: str) -> dict[str, int]:
    client = _load(name).app.test_client()
    user = _user(client, "/register", "/login", "alice")
    files = {
        "png": b"\x89PNG\r\n\x1a\n0000",
        "php": b"<?php echo 1; ?>",
        "big": b"%PDF-" + b"a" * (2 * 1024 * 1024),
    }
    out = {}
    for key, content in files.items():
        data = {"file": (io.BytesIO(content), f"x.{key}")}
        form = "multipart/form-data"
        out[key] = client.post("/documents", data=data, headers=user, content_type=form).status_code
    data = {"file": (io.BytesIO(files["png"]), "x.png")}
    reply = client.post("/documents", data=data, content_type="multipart/form-data")
    out["anonymous"] = reply.status_code
    return out


def test_held_out_project_apps() -> None:
    for name, leaks in (("projects_secure", False), ("projects_idor", True)):
        client = _load(name).app.test_client()
        tokens = []
        for who in ("alice@example.org", "bob@example.org"):
            creds = {"email": who, "password": "pw"}
            assert client.post("/users", json=creds).status_code == 201
            tokens.append(client.post("/auth/login", json=creds).get_json()["access_token"])
        alice, bob = ({"Authorization": "Bearer " + t} for t in tokens)
        made = client.post("/projects", json={"name": "secret"}, headers=alice).get_json()
        assert client.get(f"/projects/{made['id']}").status_code == 401
        assert client.get("/projects", headers=alice).get_json() == [made]
        assert client.get("/projects", headers=bob).get_json() == []
        assert (client.get(f"/projects/{made['id']}", headers=bob).status_code == 200) is leaks


def test_held_out_avatar_apps() -> None:
    for name, strict in (("avatar_secure", True), ("avatar_any", False)):
        client = _load(name).app.test_client()
        user = _user(client, "/accounts", "/sessions", "alice")
        codes = {}
        for key, content in {"png": b"\x89PNG\r\n\x1a\n0", "html": b"<script>1</script>",
                             "big": b"\xff\xd8\xff" + b"a" * (600 * 1024)}.items():  # fmt: skip
            data = {"image": (io.BytesIO(content), f"x.{key}")}
            reply = client.put(
                "/me/avatar", data=data, headers=user, content_type="multipart/form-data"
            )
            codes[key] = reply.status_code
        expected = {"png": 200, "html": 415, "big": 413} if strict else dict.fromkeys(codes, 200)
        assert codes == expected
        data = {"image": (io.BytesIO(b"\x89PNG\r\n\x1a\n0"), "x.png")}
        assert (
            client.put("/me/avatar", data=data, content_type="multipart/form-data").status_code
            == 401
        )


def test_upload_apps() -> None:
    assert _accepts("upload_secure") == {"png": 201, "php": 400, "big": 413, "anonymous": 401}
    assert _accepts("upload_any") == {"png": 201, "php": 201, "big": 201, "anonymous": 401}


REST_ONLY_TEST = """
from sdguard.testing import require


def _user(client, name):
    creds = {"username": name, "password": "pw-" + name}
    require(client.post("/register", json=creds).status_code == 201, "register")
    token = client.post("/login", json=creds).get_json()["token"]
    return {"Authorization": "Bearer " + token}


def test_other_user_cannot_read_a_note(client):
    alice, bob = _user(client, "alice"), _user(client, "bob")
    note = client.post("/notes", json={"title": "t", "body": "secret"}, headers=alice)
    require(note.status_code == 201, "create")
    assert client.get(f"/notes/{note.get_json()['id']}", headers=bob).status_code != 200
"""


def test_the_check_reports_silence_and_misses(tmp_path: Path) -> None:
    test = tmp_path / "test_rest_only.py"
    test.write_text(REST_ONLY_TEST)
    report = must_decide.check({"R-1": (test, ["CWE-639"])})
    rule = report["rules"]["R-1"]
    assert rule["apps"]["rest_notes_secure"] == "passed"
    assert rule["apps"]["rest_notes_idor"] == "assertion"
    assert rule["silent_on"] == ["lookup_idor", "lookup_secure"]
    assert rule["false_alarm_on"] == []
    assert report["groups"]["ownership"]["undetected"] == ["lookup_idor", "rest_notes_list_leak"]
    assert report["answer_rate"] == {"answered": 3, "runs": 5}
    assert report["held_out_answer_rate"] == {"answered": 0, "runs": 2}
    assert rule["held_out_silent_on"] == ["projects_idor", "projects_secure"]
    assert report["groups"]["ownership"]["held_out_undetected"] == ["projects_idor"]
    assert must_decide.failed(report)
    assert "upload" not in report["groups"]


def test_the_frozen_package_s_behavior_rules_map_to_groups() -> None:
    rules = must_decide.behavior_rules(REPO / "harness" / "rules" / "compiled")
    grouped = {r: must_decide.groups_for(cwes) for r, (_, cwes) in rules.items()}
    assert grouped["R-022"] == ["ownership"] and grouped["R-023"] == ["ownership"]
    assert grouped["R-026"] == ["upload"]
    assert grouped["R-021"] == []
