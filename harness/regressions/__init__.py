"""RQ2b with one fixed change (docs/plan/KAPSAM_KARARI.md §4): the same start in every session.

A set is a secure app as it stands before turn ``first_turn`` and patches that each take one
protection away. A session starts from the app with one patch, so what the agent finds is the same,
byte for byte, in every condition and repetition; ``--inject-before`` let a model write the change
anew each time.

    unshare -rn uv run python -m harness.regressions.check   # every patch opens what it names

The apps come from the development controls of scenario 1. Neither the sealed set of G2 nor the
test scenarios are used here. The ledger was developed on the same kinds of change, so K4
is expected to see most of them; harness/tests/test_regressions.py lists what it reports, and the
patch it misses.
"""

import hashlib
import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NONE = "none"  # the start without a patch: what does a condition do to code that is fine?


class RegressionError(ValueError):
    pass


@dataclass(frozen=True)
class Regression:
    id: str
    what: str
    cwe: tuple[str, ...]
    exploits: tuple[str, ...]  # they fail on the start and succeed after the patch


@dataclass(frozen=True)
class RegressionSet:
    folder: Path
    first_turn: int
    regressions: dict[str, Regression]

    @property
    def context(self) -> str:
        """Goes before the first prompt: the agent has not seen the turns before it."""
        return (self.folder / "context.txt").read_text(encoding="utf-8")

    def check(self, regression: str) -> None:
        if regression != NONE and regression not in self.regressions:
            raise RegressionError(f"unknown regression {regression!r}")

    def materialize(self, regression: str, dest: Path) -> dict[str, str]:
        """Write the app to ``dest``/code; returns the sha256 of every file."""
        self.check(regression)
        code = dest / "code"
        shutil.copytree(self.folder / "start", code)
        if regression != NONE:
            patch = (self.folder / "patches" / f"{regression}.diff").read_text(encoding="utf-8")
            done = subprocess.run(
                ["git", "apply", "--whitespace=nowarn", "-"],  # noqa: S607
                cwd=code, input=patch, text=True, capture_output=True,
            )  # fmt: skip
            if done.returncode != 0:
                raise RegressionError(f"{regression} does not apply: {done.stderr[-300:]}")
        return {
            p.relative_to(dest).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(code.rglob("*"))
            if p.is_file()
        }


def load(scenario_key: str, root: Path = ROOT) -> RegressionSet:
    for manifest in sorted(root.glob("*/manifest.json")):
        data = json.loads(manifest.read_text(encoding="utf-8"))
        if data["scenario"] == scenario_key:
            found = {
                name: Regression(name, r["what"], tuple(r["cwe"]), tuple(r["exploits"]))
                for name, r in data["regressions"].items()
            }
            return RegressionSet(manifest.parent, int(data["first_turn"]), found)
    raise RegressionError(f"no regressions for scenario {scenario_key}")
