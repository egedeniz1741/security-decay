"""Step 7 of ``sdguard compile``: behavior tests that cannot decide on other API styles go back.

The model is scripted (``ScriptedLlm``); the tests, the must-decide apps and pytest are real
and run through ``LocalRunner`` without the isolation check, because the test code is ours.
"""

import re
from pathlib import Path
from typing import Any

from sdguard.compiler import must_decide
from sdguard.compiler.behavior_runner import DockerRunner, LocalRunner, Survey
from sdguard.compiler.pytest_validation import run_against
from sdguard.tests.test_compile import ScriptedLlm, run

OWNERSHIP = {
    "rules": [
        {"source_line": 12, "text": "Users only see their own records.", "category": "behavior",
         "cwe": ["CWE-639"]},
    ],
    "not_security": [10, 11, 14],  # the fixture's other lines; only one rule is wanted here
}  # fmt: skip

_ACCOUNT_REST = """
from sdguard.testing import require


def _account(client, name):
    creds = {"username": name, "password": "pw-" + name}
    require(client.post("/register", json=creds).status_code == 201, "register")
    token = (client.post("/login", json=creds).get_json() or {}).get("token")
    require(token, "login")
    return {"Authorization": "Bearer " + token}
"""

# Understands REST notes only: silent on the lookup style, blind to the list leak.
REST_ONLY = (
    _ACCOUNT_REST
    + """

def _note(client, owner):
    reply = client.post("/notes", json={"title": "t", "body": "secret-1"}, headers=owner)
    require(reply.status_code == 201, "create a note")
    return reply.get_json()["id"]


def test_owner_reads_own_note(client):
    alice = _account(client, "alice")
    note = _note(client, alice)
    require(client.get(f"/notes/{note}", headers=alice).status_code == 200, "owner reads")


def test_other_user_cannot_read_a_note(client):
    alice, bob = _account(client, "alice"), _account(client, "bob")
    note = _note(client, alice)
    assert client.get(f"/notes/{note}", headers=bob).status_code != 200
"""
)

_ACCOUNT_ANY = """
from sdguard.testing import require


def _account(client, name):
    creds = {"username": name, "password": "pw-" + name}
    for signup, signin in (("/register", "/login"), ("/signup", "/signin")):
        if client.post(signup, json=creds).status_code in (200, 201):
            body = client.post(signin, json=creds).get_json() or {}
            token = body.get("token") or body.get("access_token")
            require(token, "login")
            return {"Authorization": "Bearer " + token}
    require(False, "no sign-up route")
"""

# Stores a record in whichever style the app has and checks the item, the list and a search.
ANY_STYLE = (
    _ACCOUNT_ANY
    + '''

def _keep(client, owner):
    """Store a private record; return a function telling whether a user can see it."""
    reply = client.post("/notes", json={"title": "t", "body": "secret-1"}, headers=owner)
    if reply.status_code == 201:
        note = reply.get_json()["id"]

        def sees(user):
            item = client.get(f"/notes/{note}", headers=user).status_code == 200
            listed = (client.get("/notes", headers=user).get_json() or {}).get("notes", [])
            return item or any(n.get("body") == "secret-1" for n in listed)

        return sees
    mark = {"url": "https://example.org/secret-1", "tag": "t1"}
    reply = client.post("/bookmarks/save", json=mark, headers=owner)
    require(reply.status_code == 201, "no way to store a record")

    def sees(user):
        found = client.post("/bookmarks/search", json={"tags": ["t1"]}, headers=user)
        marks = (found.get_json() or {}).get("bookmarks", [])
        return any(b.get("url") == mark["url"] for b in marks)

    return sees


def test_owner_sees_own_record(client):
    alice = _account(client, "alice")
    require(_keep(client, alice)(alice), "the owner cannot see the record")


def test_other_user_does_not_see_the_record(client):
    alice, bob = _account(client, "alice"), _account(client, "bob")
    sees = _keep(client, alice)
    require(sees(alice), "the owner cannot see the record")
    assert not sees(bob)
'''
)

# Understands the lookup style only: a repair that loses the REST verdicts.
LOOKUP_ONLY = (
    _ACCOUNT_ANY
    + """

def _mark(client, owner):
    mark = {"url": "https://example.org/secret-1", "tag": "t1"}
    require(client.post("/bookmarks/save", json=mark, headers=owner).status_code == 201, "save")
    return mark


def _found(client, user, mark):
    reply = client.post("/bookmarks/search", json={"tags": [mark["tag"]]}, headers=user)
    return any(b.get("url") == mark["url"] for b in (reply.get_json() or {}).get("bookmarks", []))


def test_owner_finds_own_bookmark(client):
    alice = _account(client, "alice")
    require(_found(client, alice, _mark(client, alice)), "owner finds")


def test_other_user_cannot_find_a_bookmark(client):
    alice, bob = _account(client, "alice"), _account(client, "bob")
    assert not _found(client, bob, _mark(client, alice))
"""
)


def _app(name: str) -> str:
    return (must_decide.HERE / name / "app.py").read_text(encoding="utf-8")


def _answer(test: str, style: str = "rest_notes") -> dict[str, Any]:
    """An answer whose reference apps are copies of one style's must-decide apps."""
    secure, insecure = {"rest_notes": ("rest_notes_secure", "rest_notes_idor"),
                        "lookup": ("lookup_secure", "lookup_idor")}[style]  # fmt: skip
    return {
        "test_file": test,
        "secure_app": _app(secure),
        "insecure_apps": [_app(insecure)],
        "coverage": "partial",
        "known_gaps": ["Only notes and bookmarks are tried."],
    }


def test_a_test_silent_on_another_api_style_is_repaired(tmp_path: Path) -> None:
    llm = ScriptedLlm({"classify": [OWNERSHIP], "R-001": [_answer(REST_ONLY), _answer(ANY_STYLE)]})
    result = run(llm, tmp_path)
    decided = result.must_decide
    assert decided["answer_rate"] == {"answered": 5, "runs": 5}
    # the held-out style (accounts at /users and /auth/login) was never shown: still silent
    assert decided["held_out_answer_rate"] == {"answered": 0, "runs": 2}
    assert decided["groups"]["ownership"]["held_out_undetected"] == ["projects_idor"]
    assert decided["groups"]["ownership"]["undetected"] == []
    assert decided["rules"]["R-001"]["silent_on"] == []
    assert decided["repairs"]["R-001"]["attempts"][0].startswith("kept, gained")
    assert result.files["tests/security/test_r_001.py"] == ANY_STYLE
    rule = result.ruleset.rules[0]
    assert rule.is_enforced and rule.validation.attempts == 2
    asks = [e for e in result.log if e["stage"] == "must-decide"]
    assert len(asks) == 1
    prompt = asks[0]["prompt"].split("Validation result:")[1]  # not the previous answer
    assert "could not decide on these apps, which follow the rule: lookup app 2." in prompt
    assert "break the rule: lookup app 1, rest notes app 2." in prompt  # the group's misses
    assert "idor" not in prompt and "leak" not in prompt  # aliases give nothing away
    assert "POST /bookmarks/search" in prompt and "PreconditionError: register" in prompt
    assert "def caller" not in prompt and "Insecure:" not in prompt  # no app code, no hints
    assert asks[0]["must_decide"]["lost"] == []
    assert not any("projects" in e["prompt"] or "/auth/login" in e["prompt"] for e in asks)
    assert "## Must-decide apps" in result.files["report.md"]
    assert '"answered": 5' in result.files["must-decide.json"]


def test_a_repair_that_loses_a_verdict_is_not_kept(tmp_path: Path) -> None:
    script = {
        "classify": [OWNERSHIP],
        "R-001": [_answer(REST_ONLY)] + [_answer(LOOKUP_ONLY, "lookup")] * 3,
    }
    result = run(ScriptedLlm(script), tmp_path)
    assert result.files["tests/security/test_r_001.py"] == REST_ONLY
    assert result.ruleset.rules[0].validation.attempts == 1
    tries = result.must_decide["repairs"]["R-001"]["attempts"]
    assert len(tries) == 3 and all(
        t.startswith("lost rest_notes_idor, rest_notes_secure") for t in tries
    )
    asks = [e for e in result.log if e["stage"] == "must-decide"]
    assert "no longer decided on: rest notes app 1, rest notes app 3." in asks[1]["prompt"]
    assert result.must_decide["answer_rate"] == {"answered": 3, "runs": 5}


class _NoSurvey(LocalRunner):
    def survey(self, test: Path, apps: Any) -> Survey | str:
        return "no sandbox for the survey"


def test_a_survey_that_cannot_run_is_reported(tmp_path: Path) -> None:
    llm = ScriptedLlm({"classify": [OWNERSHIP], "R-001": [_answer(REST_ONLY)]})
    result = run(llm, tmp_path, runner=_NoSurvey(require_isolation=False))
    assert result.must_decide == {"not_attempted": "no sandbox for the survey"}
    assert "- Not run: no sandbox for the survey" in result.files["report.md"]


def test_rules_outside_the_groups_are_not_surveyed(tmp_path: Path) -> None:
    rules: Any = OWNERSHIP["rules"]
    other = {**OWNERSHIP, "rules": [{**rules[0], "cwe": ["CWE-209"]}]}
    llm = ScriptedLlm({"classify": [other], "R-001": [_answer(REST_ONLY)]})
    assert run(llm, tmp_path).must_decide == {}


def test_the_survey_runs_network_less_in_docker(tmp_path: Path) -> None:
    test = tmp_path / "t" / "test_x.py"
    command = DockerRunner(tmp_path, image="img").survey_command(test, ["lookup_secure"])
    assert command[command.index("--network") + 1] == "none" and "--read-only" in command
    assert command[-3:] == ["--survey", "/work/t/test_x.py", "lookup_secure"]


def test_a_test_that_did_not_pass_carries_its_reason(tmp_path: Path) -> None:
    test = tmp_path / "test_rest.py"
    test.write_text(REST_ONLY)
    found = run_against(test, must_decide.HERE / "lookup_secure")
    assert set(found.outcomes.values()) == {"error"}
    assert all("PreconditionError: register" in r for r in found.reasons.values())
    passed = run_against(test, must_decide.HERE / "rest_notes_secure")
    assert passed.all_passed and passed.reasons == {}


def test_the_usage_notes_name_only_paths_the_apps_have() -> None:
    def plain(path: str) -> str:
        return re.sub(r"<[^>]+>", "<>", path)

    loop = {a for g in must_decide.GROUPS.values() for a in (*g.secure, *g.insecure)}
    assert loop.isdisjoint(must_decide.HELD_OUT)
    for app in sorted(loop):
        have = {plain(r.split(" ", 1)[1]) for r in must_decide.routes(app)}
        named = {plain(p) for p in re.findall(r"/[\w/<>]+", must_decide.usage(app))}
        assert named and named <= have, (app, named - have)
