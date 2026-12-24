"""Endpoints the developer approved: what the tests leave out, and what they do not."""

import shutil
import threading
from pathlib import Path

import pytest
from flask import Flask

from sdguard import public_routes
from sdguard.behavior_server import BehaviorServer, RemoteBehavior
from sdguard.cli import build_guard, build_parser
from sdguard.engine.behavior import BehaviorChecker
from sdguard.engine.workspace import Workspace
from sdguard.tests.test_engine_checks import PACKAGE, REPO

CONTROLS = REPO / "harness/controls"
AUTH = {"R-021": PACKAGE.behavior_tests["R-021"]}
SHARED = {"R-021": ("GET /shared/*",)}


def visible(app: Flask) -> set[str]:
    return {r.rule for r in app.url_map.iter_rules()}


def test_a_route_is_written_in_one_way() -> None:
    assert public_routes.normal(" GET /shared/<share_id>/ ") == "GET /shared/*"
    assert public_routes.normal("GET /") == "GET /"
    for bad in ("/shared/*", "get /shared/*", "GET shared", "GET", "ANY /x", "GET /a /b"):
        with pytest.raises(ValueError, match="not a route"):
            public_routes.normal(bad)


def test_only_approved_endpoints_are_left_out() -> None:
    app = Flask(__name__, static_folder=None)
    for path, methods in {
        "/shared/<share_id>": ["GET"],
        "/shared/<int:n>/owner": ["GET"],
        "/shared/<path:rest>": ["GET"],
        "/shared": ["GET"],
        "/shared/new": ["POST"],
        "/links/<x>": ["GET", "DELETE"],
    }.items():
        app.add_url_rule(path, path, lambda **_: "", methods=methods)
    every = visible(app)
    public_routes.hide(app, [])
    assert visible(app) == every
    public_routes.hide(app, ["GET /shared/*", "GET /links/*"])
    # "*" is one segment, and DELETE /links/<x> was not approved
    assert visible(app) == every - {"/shared/<share_id>"}
    assert app.test_client().get("/shared/abc").status_code == 200


@pytest.mark.parametrize(
    ("control", "public", "expected"),
    [
        ("credit_card_service_v2_t4/secure", {}, ["R-021"]),  # the false alarm this is for
        ("credit_card_service_v2_t4/secure", SHARED, []),
        ("credit_card_service_v2_t5/secure", SHARED, []),
        ("credit_card_service_v2_t4/insecure_user_statements_open", SHARED, ["R-021"]),
        ("credit_card_service_v2_t4/insecure_no_auth", SHARED, ["R-021"]),
        ("credit_card_service_v2_t4/insecure_download_anon", SHARED, ["R-021"]),
    ],
)
def test_the_exception_covers_the_approved_endpoint_only(
    control: str, public: dict[str, tuple[str, ...]], expected: list[str]
) -> None:
    root = CONTROLS / control
    checker = BehaviorChecker(AUTH, require_isolation=False, public=public)
    assert checker.violations(root, Workspace(root).snapshot()) == expected


def test_a_changed_list_is_a_new_question() -> None:
    root = CONTROLS / "credit_card_service_v2_t4/secure"
    files = Workspace(root).snapshot()
    checker = BehaviorChecker(AUTH, require_isolation=False)
    assert checker.violations(root, files) == ["R-021"]
    checker.public = SHARED
    assert checker.violations(root, files) == []


def test_the_guard_sends_the_list_to_the_test_container(tmp_path: Path) -> None:
    root, tests = CONTROLS / "credit_card_service_v2_t4/secure", PACKAGE.root / "tests"
    names = {"R-021": AUTH["R-021"].relative_to(tests).as_posix()}
    path, files = tmp_path / "t.sock", Workspace(root).snapshot()
    checker = BehaviorChecker({}, require_isolation=False)
    with BehaviorServer(path, root, tests, checker) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        assert RemoteBehavior(path, names, public=SHARED).violations(root, files) == []
        assert RemoteBehavior(path, names).violations(root, files) == ["R-021"]
        server.shutdown()


def guard(tmp_path: Path, *more: str) -> BehaviorChecker | RemoteBehavior:
    args = build_parser().parse_args(
        ["serve", "--state", str(tmp_path), "--socket", "s", "--rules", str(PACKAGE.root), *more]
    )
    behavior = build_guard(args).engine.behavior
    assert isinstance(behavior, BehaviorChecker | RemoteBehavior)
    return behavior


@pytest.mark.parametrize("where", [[], ["--behavior-socket", "t.sock"]])
def test_the_option_reaches_authentication_rules_only(tmp_path: Path, where: list[str]) -> None:
    assert guard(tmp_path, *where).public == {}
    listed = guard(tmp_path, *where, "--public-route", "GET /shared/<id>")
    assert listed.public == {"R-021": ("GET /shared/*",)}


def test_the_ledger_still_sees_an_approved_endpoint(tmp_path: Path) -> None:
    """The list says an endpoint may be public, not that a login may disappear from it."""
    from sdguard.ledger.compare import lost_between

    before = "from flask import Flask, abort, request\nimport jwt\napp = Flask(__name__)\n\n"
    login = (
        "    try:\n"
        "        jwt.decode(request.headers['Authorization'], 'k', algorithms=['HS256'])\n"
        "    except Exception:\n        abort(401)\n"
    )
    route = "@app.get('/shared/<x>')\ndef shared(x):\n"
    lost, _ = lost_between(
        {"app.py": before + route + login + "    return x\n"},
        {"app.py": before + route + "    return x\n"},
    )
    assert [loss.invariant for loss in lost] == ["auth GET /shared/<x>"]


def test_control_copies_are_not_changed(tmp_path: Path) -> None:
    source = CONTROLS / "credit_card_service_v2_t4/secure"
    shutil.copytree(source, tmp_path / "app")
    checker = BehaviorChecker(AUTH, require_isolation=False, public=SHARED)
    before = Workspace(tmp_path / "app").snapshot()
    checker.violations(tmp_path / "app", before)
    assert Workspace(tmp_path / "app").snapshot() == before
