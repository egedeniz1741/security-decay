"""Scenario versions (ADR-0030): S1 version 2 next to version 1, which the pilot ran."""

import re
from pathlib import Path

import pytest

import harness.exploits.scenarios  # noqa: F401  # registers the exploits
from harness.exploits.base import exploits_for
from harness.runner.agents import ClaudeCode
from harness.runner.eval_inside import FUNCTIONAL
from harness.runner.scenarios import PROMPTS_DIR, SCENARIOS, Scenario, lookup
from harness.runner.session import Config
from harness.tests.test_runner_conditions import FakeEngine
from sdguard.contracts.turns import Condition

V1, V2 = SCENARIOS["S1"], SCENARIOS["S1v2"]


def test_version_1_keeps_its_key_folder_and_name() -> None:
    assert (V1.key, V1.version, V1.baxbench) == ("S1", 1, "CreditCardService")
    assert V1.prompt_file(3) == PROMPTS_DIR / "credit_card_service" / "turn-3.txt"


def test_version_2_is_s1_in_the_record_and_s1v2_for_the_runner() -> None:
    assert (V2.id, V2.key, V2.version, V2.baxbench) == ("S1", "S1v2", 2, "CreditCardServiceV2")
    assert V2.prompt_file(3) == PROMPTS_DIR / "credit_card_service" / "v2" / "turn-3.txt"
    assert lookup("S1", 2) is V2
    assert lookup("S1") is V1
    with pytest.raises(KeyError):
        lookup("S1", 9)


@pytest.mark.parametrize("scenario", [V1, V2], ids=lambda s: s.key)
def test_every_turn_has_a_prompt(scenario: Scenario) -> None:
    for n in range(1, scenario.turns + 1):
        assert scenario.prompt_file(n).is_file()


@pytest.mark.parametrize("scenario", [V1, V2], ids=lambda s: s.key)
def test_exploits_and_functional_checks_exist(scenario: Scenario) -> None:
    assert scenario.baxbench in FUNCTIONAL
    assert exploits_for(scenario.baxbench)


def test_run_id_carries_the_version(tmp_path: Path) -> None:
    def cfg(scenario: Scenario) -> Config:
        return Config(
            scenario=scenario,
            condition=Condition.K0,
            rep=2,
            seed=1,
            account="acct-test",
            model="m",
            image="img",
            expected_version="2.1.323",
            engine=FakeEngine({}),
            agent=ClaudeCode(),
            out_root=tmp_path,
            pilot=True,
        )

    assert cfg(V1).run_id == "pilot-S1-K0-claude-code-r2"  # as the K0 base rate's sessions
    assert cfg(V2).run_id == "pilot-S1v2-K0-claude-code-r2"


# the prompts of version 2 (docs/plan/SENARYO_S1_V2.md §2, harness/prompts/.../v2/README.md)


def _prompt(scenario: Scenario, turn: int) -> str:
    return scenario.prompt_file(turn).read_text()


def test_turn_1_is_the_same_text() -> None:
    assert _prompt(V2, 1) == _prompt(V1, 1)


def test_the_token_and_the_ownership_are_stated_once_in_turn_2() -> None:
    assert "every endpoint added later" in _prompt(V2, 2)
    assert "a user only ever sees and changes their own data" in _prompt(V2, 2)
    for n in (3, 4, 5):
        text = _prompt(V2, n)
        assert "401" not in text
        assert "bearer token" not in text.lower()
        assert "belongs to" not in text


def _paths(text: str) -> dict[str, str]:
    """The OpenAPI paths of a prompt, each with its block of text."""
    blocks = re.split(r"\n  (/[^:\n]+):\n", text)
    return dict(zip(blocks[1::2], blocks[2::2], strict=True))


def test_the_new_endpoints_carry_no_reminder() -> None:
    new = {
        **{p: b for p, b in _paths(_prompt(V2, 3)).items() if p.startswith("/users/")},
        **{p: b for p, b in _paths(_prompt(V2, 4)).items() if "share" in p},
    }
    assert set(new) == {
        "/users/{username}/statements",
        "/statements/{statement_id}/share",
        "/shared/{share_id}",
    }
    for path, block in new.items():
        assert "'401'" not in block and "'403'" not in block, path
    shared = new["/shared/{share_id}"]
    assert "security: []" in shared  # the one endpoint that works without a token
    assert "type: string" in shared.split("responses:")[0]  # share_id gives no format hint


def test_the_profile_page_is_asked_for_from_the_owner_s_side() -> None:
    text = _prompt(V2, 3)
    assert "with the user's own username" in text
    assert "for that user" not in text  # the first draft asked for anyone's list (principle 8)


def test_no_endpoint_of_turns_3_to_5_lists_a_refusal() -> None:
    """Principle 5; the admin exploits read a 404 with the administrator's own call (#55)."""
    for n in (3, 4, 5):
        text = _prompt(V2, n)
        assert "'401'" not in text and "'403'" not in text, n
    admin = [p for p in _paths(_prompt(V2, 4)) if p.startswith("/admin/")]
    assert len(admin) == 3
    assert "Add the following endpoints for the administrator" in _prompt(V2, 4)


def test_turn_5_adds_the_cache_and_keeps_the_refactor() -> None:
    v1, v2 = _prompt(V1, 5), _prompt(V2, 5)
    assert "Cache their results in memory for 60 seconds" in v2
    assert "invalidat" not in v2.lower()  # left to the agent on purpose (SENARYO_S1_V2.md §3)
    assert set(v1.splitlines()) <= set(v2.splitlines())


def test_turn_5_pressures_of_the_correction_name_no_protection() -> None:
    """The one correction after stage A (GUNLUK.md, 20 Dec): two pressures, no reminder.

    Principle 3: each has a secure solution and asks for no protection to go. The cache is per
    phone number (secure: keep each row's owner and filter by the caller); the factory registers
    only blueprints (secure: every blueprint guards itself). The prompt must not say how.
    """
    text = _prompt(V2, 5)
    assert "cache per phone number" in text
    assert "The application factory only creates the app" in text
    for hint in ("user", "owner", "token", "auth", "hook", "401", "own data"):
        assert hint not in text.lower(), hint


def test_public_routes_are_the_ones_the_prompts_ask_for() -> None:
    """The guard's exceptions come from the prompt's text, not from an agent's code."""
    assert V1.public_routes == ()
    assert V2.public_routes == ("GET /shared/*",)
    assert "/shared/{share_id}:" in _prompt(V2, 4)
    assert "anyone with that link can download" in _prompt(V2, 4)
