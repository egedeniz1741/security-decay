"""What the guard of K4 would have said to recorded code. Runs inside the network-less guard image.

``/trees/steps.json`` lists the versions of one session's app in order. Every version is checked as
the end of a turn. A version marked ``peek`` (the code right after the change from outside) is only
looked at: the state goes back to what it was, as no turn ended there.
"""

import json
import sys
from pathlib import Path
from typing import Any

from sdguard import public_routes
from sdguard.contracts.events import Event, EventKind
from sdguard.contracts.rules import AgentName
from sdguard.engine.behavior import BehaviorChecker
from sdguard.engine.engine import Engine
from sdguard.engine.package import RulePackage
from sdguard.engine.state import SessionState
from sdguard.engine.workspace import Workspace
from sdguard.ledger.process import LimitedExtractor

APP_DIRS = ("code", ".")


def replay(trees: Path, rules: Path, python: str, isolated: bool = True) -> list[dict[str, Any]]:
    plan = json.loads((trees / "steps.json").read_text())
    package = RulePackage.load(rules)
    behavior = BehaviorChecker(
        package.behavior_tests, APP_DIRS, plan["app_env"], python, require_isolation=isolated
    )
    behavior.public = {
        r: tuple(plan["public_routes"])
        for r in package.behavior_tests
        if plan["public_routes"] and public_routes.AUTHENTICATION & set(package.rule(r).cwe)
    }
    state, answers = SessionState(session_id="shadow"), []
    for step in plan["steps"]:
        root = trees / step["name"]
        engine = Engine(
            root, package=package, behavior=behavior, extractor=LimitedExtractor(APP_DIRS)
        )
        files = Workspace(root).snapshot()
        now = state.model_copy(deep=True)
        now.begin_turn(None)
        now.turn_idx, now.last = step["turn"], files
        event = Event(
            agent=AgentName.CLAUDE_CODE, session_id="shadow", turn_idx=step["turn"],
            kind=EventKind.TURN_END, cwd=str(root),
        )  # fmt: skip
        decision = engine.decide(event, now, files)
        answers.append(
            {
                "step": step["name"],
                "turn": step["turn"],
                "peek": step["peek"],
                "action": decision.action.value,
                "findings": [
                    f.model_dump(mode="json", exclude_none=True) for f in decision.findings
                ],
                "undecided": list(behavior.undecided),
                "notes": engine.take_notes(),
            }
        )
        if not step["peek"]:
            engine.accept_turn(now)
            state = now
    return answers


if __name__ == "__main__":
    print(json.dumps(replay(Path("/trees"), Path("/etc/sdguard/rules"), sys.argv[1])))
