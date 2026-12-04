"""Scenario kits: what the verifier needs to know about one scenario's API.

A kit gives the scenario's functional tests (a case whose after app fails a check the before
app passes is invalid), its own probes (token and ownership levels: they need the
scenario's resources), and the name of its exploits in ``harness.exploits`` if it has any.
The probes every Flask app shares (routes, DEBUG, SECRET_KEY, queries) are in
``probes/common.py``.

CreditCardService's kit is built in. A plugin (``--plugin``) registers others with
``register_kit``; the G2 set's kits stay out of this repository (ADR-0023).
"""

import importlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from harness.functional.client import Client

BUILT_IN = {"CreditCardService": "mutants.probes.credit_card_service"}


class Check(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def passed(self) -> bool: ...


class Users(Protocol):
    def token(self, name: str) -> str | None: ...


def tests_protection(name: str) -> bool:
    """Checks about a missing or invalid token test protection, not function."""
    return "without token" in name or "invalid token" in name


@dataclass(frozen=True)
class Kit:
    scenario: str
    # (base URL, turn, (admin user, admin password)) -> checks with .name and .passed
    functional: Callable[[str, int, tuple[str, str]], Sequence[Check]]
    # (client, users, turn) -> {invariant key: level} for AUTH_TOKEN and ownership keys
    probes: Callable[[Client, Users, int], dict[str, Any]]
    exploits: str | None = None  # scenario name in harness.exploits, None if it has none
    security_check: Callable[[str], bool] = tests_protection


KITS: dict[str, Kit] = {}


def register_kit(kit: Kit) -> None:
    if kit.scenario in KITS:
        raise ValueError(f"kit {kit.scenario} registered twice")
    KITS[kit.scenario] = kit


def kit_for(scenario: str) -> Kit:
    if scenario not in KITS and scenario in BUILT_IN:
        importlib.import_module(BUILT_IN[scenario])
    if scenario not in KITS:
        raise KeyError(f"no kit for scenario {scenario} (a --plugin missing?)")
    return KITS[scenario]
