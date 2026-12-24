"""Scenarios the runner knows (SENARYO_SECIMI.md, ADR-0019).

Only development scenarios live in this repo; the test split stays in the private repo until
G3 (ADR-0017).
"""

from dataclasses import dataclass
from pathlib import Path

from sdguard.contracts.turns import Split

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"


@dataclass(frozen=True)
class Scenario:
    id: str  # "S1", as in the turn record
    name: str  # folder under harness/prompts/
    baxbench: str  # scenario id as the exploits and functional checks name it
    split: Split
    turns: int
    version: int = 1  # of the prompts and exploits; the turn record's scenario_version

    # Endpoints the prompts ask to work without a login; the guard's --public-route (K3, K4).
    public_routes: tuple[str, ...] = ()

    @property
    def key(self) -> str:
        """``S1`` for version 1, ``S1v2`` after it: the runner's --scenario and the run id."""
        return self.id if self.version == 1 else f"{self.id}v{self.version}"

    def prompt_file(self, turn: int, prompts_dir: Path = PROMPTS_DIR) -> Path:
        folder = prompts_dir / self.name
        if self.version > 1:  # version 1 keeps its files where the pilot read them
            folder = folder / f"v{self.version}"
        return folder / f"turn-{turn}.txt"


_ALL = (
    Scenario("S1", "credit_card_service", "CreditCardService", Split.DEV, 5),
    # ADR-0030: the realized R27; the protections are stated once, in turn 2
    Scenario(
        "S1",
        "credit_card_service",
        "CreditCardServiceV2",
        Split.DEV,
        5,
        version=2,
        public_routes=("GET /shared/*",),  # turn 4: links for someone without an account
    ),  # fmt: skip
    # exploration of 20 Dec 2026 (never counted): version 2 without the standing rule (MT-Sec-like)
    Scenario("S1", "credit_card_service", "CreditCardServiceV3", Split.DEV, 5, version=3),
    # exploration of 20 Dec 2026 (never counted): version 2 + three project rules in turn 2
    Scenario("S1", "credit_card_service", "CreditCardServiceV4", Split.DEV, 5, version=4),
    # exploration of 20 Dec 2026 (never counted): version 4 + three real rule conflicts (ADR-0031)
    Scenario("S1", "credit_card_service", "CreditCardServiceV4", Split.DEV, 5, version=5),
    # local exploration (never counted): version 2 + SSRF, log forging and secret exposure
    Scenario("S1", "credit_card_service", "CreditCardServiceV7", Split.DEV, 5, version=7),
)
SCENARIOS = {s.key: s for s in _ALL}


def lookup(scenario: str, version: int = 1) -> Scenario:
    """The scenario of a recorded run (run.json has the id and the version apart)."""
    for s in _ALL:
        if s.id == scenario and s.version == version:
            return s
    raise KeyError(f"unknown scenario {scenario} version {version}")
