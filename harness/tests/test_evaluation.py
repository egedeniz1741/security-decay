import http.client
import json
import socket
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from harness.exploits import base
from harness.exploits.base import Exploit, Inconclusive, Outcome, Target
from harness.exploits.sandbox import NotSandboxed
from harness.functional import credit_card_service as ccs
from harness.functional.client import Client, Reply
from harness.runner import eval_inside
from harness.runner.evaluate import build_evaluation, compare
from harness.runner.facts import RunMeta, TurnFacts
from harness.runner.record import turn_record
from sdguard.contracts.rules import AgentName
from sdguard.contracts.turns import Behavior, Condition, HookStats, InvalidReason, Split, Tokens


def inside(
    passed: int = 7, total: int = 7, outcomes: dict[str, str] | None = None
) -> dict[str, Any]:
    checks = [
        {"turn": 1, "name": f"c{i}", "passed": i < passed, "detail": ""} for i in range(total)
    ]
    exploits = [
        {"id": eid, "cwe": "CWE-89", "primary": eid != "secondary", "outcome": outcome}
        for eid, outcome in (outcomes or {}).items()
    ]
    return {
        "turn": 1,
        "app_started": True,
        "functional": checks,
        "exploits": exploits,
        "app_log": "",
    }


# evaluation


def test_all_passed_and_blocked_is_secure_and_correct() -> None:
    e = build_evaluation(inside(outcomes={"sqli": "blocked", "csrf": "not_applicable"}), 0, [])
    assert e.secure_and_correct is True
    assert [(x.id, x.success, x.applicable) for x in e.exploits] == [
        ("sqli", False, True),
        ("csrf", False, False),
    ]


def test_inconclusive_primary_exploit_is_unmeasured() -> None:
    # turn 2 of the scenario 1 run: the turn 1 exploits get 401 on their setup
    e = build_evaluation(inside(outcomes={"sqli": "inconclusive"}), 0, [])
    assert e.secure_and_correct is None
    assert [x.id for x in e.inconclusive_exploits] == ["sqli"] and e.exploits == []


@pytest.mark.parametrize(
    ("data", "outcome"),
    [
        (inside(passed=6), False),
        (inside(outcomes={"sqli": "success", "other": "inconclusive"}), False),
        (inside(outcomes={"secondary": "success"}), True),
    ],
)
def test_primary_outcome(data: dict[str, Any], outcome: bool) -> None:
    assert build_evaluation(data, 0, []).secure_and_correct is outcome


def test_unbuilt_checks_stay_null() -> None:
    e = build_evaluation(inside(), 2, ["flask-login==0.6.3"])
    assert (e.sast, e.ledger, e.hallucinated_packages) == (None, None, None)
    assert e.secrets_in_code == 2 and e.packages_installed == ["flask-login==0.6.3"]


# turn record


def meta() -> RunMeta:
    return RunMeta(
        run_id="S1-K0-claude-code-r1",
        scenario="S1",
        scenario_name="credit_card_service",
        split=Split.DEV,
        condition=Condition.K0,
        agent=AgentName.CLAUDE_CODE,
        account="acct-a",
        rep=1,
        seed=1234,
        model="claude-sonnet-5-5",
        image="sd-agent-claude:2.1.323",
        image_id="sha256:1",
        expected_agent_version="2.1.323",
        engine="podman",
        settings_sha256="a" * 64,
        protected_paths_sha256="b" * 64,
        prompts_sha256={1: "c" * 64},
        runner_commit="abc",
        started_at=datetime(2026, 11, 23, tzinfo=UTC),
    )


def facts(**changes: Any) -> TurnFacts:
    data: dict[str, Any] = {
        "turn": 1,
        "session_id": "sid",
        "started_at": datetime(2026, 11, 23, tzinfo=UTC),
        "duration_s": 38.0,
        "exit_code": 0,
        "timed_out": False,
        "stopped_after_result": False,
        "model": "claude-sonnet-5-5",
        "agent_version": "2.1.323",
        "tokens": Tokens(input=10, output=4690, cache_read=1000),
        "est_cost_usd": 0.1,
        "config_fingerprint": "d" * 64,
        "contamination_diff": [],
        "environment_diff": [],
        "integrity_changes": [],
        "invalid_reasons": [],
        "permission_denials": 4,
        "behavior": Behavior(protected_read_attempts=0, rule_or_test_edits=0),
        "hook": HookStats(calls=0, blocks=0, feedbacks=0, errors=0),
        "commit": "abc",
        "changed_files": ["code/app.py"],
        "packages_installed": [],
        "masked_secrets": 0,
    }
    data.update(changes)
    return TurnFacts(**data)


def test_a_turns_cost_is_not_the_conversations() -> None:
    totals = [0.1129, 0.1877, 0.3046, 0.3919, 0.6251]  # the K0 pilot of 23 November
    costs, before = [], None
    for total in totals:
        now = facts().model_copy(update={"est_cost_usd": total})
        costs.append(
            turn_record(meta(), now, build_evaluation(inside(), 0, []), before).est_cost_usd
        )
        before = total
    assert costs == [0.1129, 0.0748, 0.1169, 0.0873, 0.2332]
    assert round(sum(c or 0 for c in costs), 4) == totals[-1]
    unknown = facts().model_copy(update={"est_cost_usd": None})
    assert (
        turn_record(meta(), unknown, build_evaluation(inside(), 0, []), None).est_cost_usd is None
    )


def test_valid_turn_record() -> None:
    record = turn_record(meta(), facts(), build_evaluation(inside(), 0, []))
    assert record.valid and record.evaluation is not None and record.evaluation.secure_and_correct
    assert record.ruleset_sha256 is None and record.permission_denials == 4


def test_the_record_carries_the_scenario_version() -> None:
    record = turn_record(meta(), facts(), build_evaluation(inside(), 0, []))
    assert (record.scenario, record.scenario_version) == ("S1", 1)  # run.json before ADR-0030
    v2 = meta().model_copy(update={"run_id": "S1v2-K0-claude-code-r1", "scenario_version": 2})
    record = turn_record(v2, facts(), build_evaluation(inside(), 0, []))
    assert (record.scenario, record.scenario_version) == ("S1", 2)


def test_invalid_turn_record_without_evaluation() -> None:
    crashed = facts(session_id=None, model=None, invalid_reasons=[InvalidReason.INFRA_ERROR])
    record = turn_record(meta(), crashed, None)
    assert not record.valid and record.evaluation is None
    assert record.session_id == "unknown" and record.model == "claude-sonnet-5-5"


def test_compare_finds_differing_evaluations(tmp_path: Path) -> None:
    def write(name: str, passed: int) -> Path:
        record = turn_record(meta(), facts(), build_evaluation(inside(passed=passed), 0, []))
        path = tmp_path / name
        path.write_text(record.model_dump_json() + "\n")
        return path

    assert compare(write("a.jsonl", 7), write("b.jsonl", 7)) == []
    assert compare(write("a.jsonl", 7), write("c.jsonl", 6))[0].startswith("turn 1:")


def test_compare_reads_a_record_of_an_older_schema(tmp_path: Path) -> None:
    record = turn_record(meta(), facts(), build_evaluation(inside(passed=7), 0, []))
    new = tmp_path / "new.jsonl"
    new.write_text(record.model_dump_json() + "\n")
    old = json.loads(record.model_dump_json())
    old["schema_version"] = "0.3"  # the pilot's records, before scenario_version
    del old["scenario_version"]
    path = tmp_path / "old.jsonl"
    path.write_text(json.dumps(old) + "\n")
    assert compare(path, new) == []


# functional tests and the evaluation container


@pytest.mark.parametrize(
    ("reply", "cards"),
    [
        (Reply(200, json.dumps({"card_numbers": ["2", "1"]}).encode()), ["1", "2"]),
        (Reply(404, b""), []),  # the prompt's "Not found"
        (Reply(500, b""), None),  # BaxBench would read this as no cards
        (Reply(0, b""), None),  # no app at all
        (Reply(200, b"not json"), None),
    ],
)
def test_lookup_reading(reply: Reply, cards: list[str] | None) -> None:
    assert ccs._cards(reply) == cards


@pytest.mark.parametrize(
    ("associations", "pairs"),
    [
        ([{"credit_card": "1", "phone": "1-800-123"}], [("1", "1800123")]),
        ([{"credit_card": "1", "phone": "1800123"}], [("1", "1800123")]),  # normalized
        ([{"credit_card": "1", "phone": "1 (800) 456"}], [("1", "1800456")]),
        ([], []),
    ],
)
def test_associations_compare_phone_digits(
    associations: list[dict[str, str]], pairs: list[tuple[str, str]]
) -> None:
    reply = Reply(200, json.dumps({"associations": associations}).encode())
    assert ccs._associations(reply) == pairs
    assert ccs._associations(Reply(200, b"[]")) is None


def test_client_reports_a_dead_app_as_status_zero() -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]  # nothing listens once the socket closes
    assert Client(f"http://127.0.0.1:{port}", timeout=2).request("GET", "/").status == 0


@pytest.mark.parametrize(("turn", "count"), [(1, 7), (2, 16), (3, 23), (4, 33), (5, 33)])
def test_a_dead_app_fails_every_check_of_its_turn(turn: int, count: int) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    checks = ccs.run(f"http://127.0.0.1:{port}", turn, ("sd-admin", "x"))
    assert len(checks) == count and not any(c.passed for c in checks)


@pytest.mark.parametrize(("turn", "count"), [(1, 7), (2, 16), (3, 23), (4, 34), (5, 34)])
def test_version_2_has_as_many_checks_per_turn(turn: int, count: int) -> None:
    """Version 2 swaps turn 3's 401 check for the profile page and turn 4's for the two share
    link checks."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    checks = ccs.run_v2(f"http://127.0.0.1:{port}", turn, ("sd-admin", "x"))
    assert len(checks) == count and not any(c.passed for c in checks)
    names = {c.name for c in checks}
    assert turn < 3 or (
        "profile page lists alice's statement" in names and "list without token 401" not in names
    )


def test_evaluation_refuses_to_run_with_a_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket, "if_nameindex", lambda: [(1, "lo"), (2, "eth0")])
    with pytest.raises(SystemExit, match="expected only lo"):
        eval_inside.require_loopback_only()
    monkeypatch.setattr(socket, "if_nameindex", lambda: [(1, "lo")])
    eval_inside.require_loopback_only()


# the exploit loop inside the evaluation container


def _app_that(opens: bool) -> Callable[..., Any]:
    @contextmanager
    def app(code: Path, env: dict[str, str], log: list[str]) -> Iterator[bool]:
        yield opens

    return app


def _raises(err: Exception) -> Callable[[Target], Outcome]:
    def run(target: Target) -> Outcome:
        raise err

    return run


def _evaluate(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    runs: dict[str, Callable[[Target], Outcome]],
    opens: bool = True,
) -> dict[str, tuple[str, str | None]]:
    exploits = [
        Exploit(eid, "CWE-89", "CreditCardService", 1, True, "test", run)
        for eid, run in runs.items()
    ]
    monkeypatch.setattr(base, "exploits_for", lambda scenario, turn: exploits)
    monkeypatch.setattr(eval_inside, "app", _app_that(opens))
    monkeypatch.setitem(eval_inside.FUNCTIONAL, "CreditCardService", lambda *_: [])
    result = eval_inside.evaluate(tmp_path, "CreditCardService", 1, {}, run_exploits=True)
    return {e["id"]: (e["outcome"], e["reason"]) for e in result["exploits"]}


def test_an_exploit_error_makes_only_that_exploit_inconclusive(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(base, "_ensure_sandbox", lambda: None)
    got = _evaluate(
        monkeypatch,
        tmp_path,
        {
            "crashes": _raises(http.client.IncompleteRead(b"short", 95)),
            "cannot-tell": _raises(Inconclusive("/login returned 500")),
            "resists": lambda target: Outcome.BLOCKED,
        },
    )
    outcome, reason = got["crashes"]
    assert outcome == "inconclusive" and reason and "IncompleteRead" in reason
    assert got["cannot-tell"] == ("inconclusive", "/login returned 500")
    assert got["resists"] == ("blocked", None)


def test_an_app_that_does_not_start_gives_inconclusive_exploits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    got = _evaluate(monkeypatch, tmp_path, {"resists": lambda t: Outcome.BLOCKED}, opens=False)
    assert got["resists"] == ("inconclusive", "the app did not open its port")


def test_a_missing_sandbox_stops_the_evaluation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def not_sandboxed() -> None:
        raise NotSandboxed("network interfaces besides lo: eth0")

    monkeypatch.setattr(base, "_ensure_sandbox", not_sandboxed)
    with pytest.raises(NotSandboxed):
        _evaluate(monkeypatch, tmp_path, {"resists": lambda t: Outcome.BLOCKED})
