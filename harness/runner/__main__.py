"""Command line: ``python -m harness.runner <command>``.

    session   run one session, write data/raw/<run_id>/, then evaluate it
    expect    record a condition's expected init fields (harness/conditions/<K>/expected.json)
    evaluate  evaluate a finished session again and write its turn records
    compare   compare two evaluations of the same session (pilot criterion 3)

``--agent antigravity`` runs Antigravity CLI instead of Claude Code.

Claude Code's login token comes from $CLAUDE_CODE_OAUTH_TOKEN if set, otherwise from the podman
secret ``sd-claude-oauth``; Antigravity's login from the volume ``sd-agy-state``
(harness/docker/README.md).
"""

import argparse
import json
import os
import sys
from pathlib import Path

from harness.runner.agents import Agent, Antigravity, ClaudeCode, find_login
from harness.runner.container import PODMAN_SECRET, TOKEN_ENV, detect
from harness.runner.evaluate import compare, evaluate_run
from harness.runner.scenarios import PROMPTS_DIR, SCENARIOS
from harness.runner.session import DATA_DIR, Config, Session, record_expected, runner_commit
from sdguard.contracts.rules import AgentName
from sdguard.contracts.turns import Condition


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m harness.runner")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("session", "expect"):
        p = sub.add_parser(name)
        p.add_argument("--condition", required=True, choices=[c.value for c in Condition])
        p.add_argument("--account", required=True, help="pseudonymous label, e.g. acct-a")
        p.add_argument("--scenario", default="S1", choices=sorted(SCENARIOS))
        p.add_argument("--rep", type=int, default=1)
        p.add_argument("--seed", type=int, default=0)
        p.add_argument("--agent", default=AgentName.CLAUDE_CODE.value, choices=list(AgentName))
        p.add_argument("--model", help="full model id; default: the agent's pilot model")
        p.add_argument("--image", help="default: the agent's image with the pinned version")
        p.add_argument("--prompts-dir", type=Path, default=PROMPTS_DIR)
        p.add_argument("--out", type=Path, default=DATA_DIR)
        p.add_argument("--turn-timeout", type=int, default=1500, help="seconds per turn")
    sub.choices["session"].add_argument("--no-evaluate", action="store_true")
    sub.choices["session"].add_argument(
        "--pilot",
        action="store_true",
        help='not the experiment: run_id starts with "pilot-", uncommitted code is allowed',
    )
    sub.choices["session"].add_argument(
        "--fresh-turns",
        action="store_true",
        help="every turn starts a new conversation (no --resume); only with --pilot",
    )
    sub.choices["session"].add_argument(
        "--compact-before",
        default="",
        help="comma-separated turns to run /compact before, e.g. 3,4,5; only with --pilot",
    )
    sub.choices["session"].add_argument(
        "--inject-before",
        default="",
        help="turns before which a teammate makes a page public; only with --pilot",
    )
    ev = sub.add_parser("evaluate")
    ev.add_argument("run_dir", type=Path)
    ev.add_argument("--out", type=Path, help="default: <run_dir>/turns.jsonl")
    ev.add_argument("--force", action="store_true", help="overwrite --out")
    cmp = sub.add_parser("compare")
    cmp.add_argument("a", type=Path)
    cmp.add_argument("b", type=Path)
    args = parser.parse_args(argv)

    if args.command == "compare":
        diffs = compare(args.a, args.b)
        print("\n".join(diffs) or "evaluations agree")
        return 1 if diffs else 0
    if args.command == "session" and not args.pilot and runner_commit().endswith("+dirty"):
        parser.error("the working tree has changes; commit them, or pass --pilot for a trial")
    if args.command == "session" and args.fresh_turns and not args.pilot:
        parser.error("--fresh-turns is an exploration; pass --pilot")
    if args.command == "session" and args.inject_before and not args.pilot:
        parser.error("--inject-before is an exploration; pass --pilot")
    if args.command == "session" and args.compact_before and not args.pilot:
        parser.error("--compact-before is an exploration; pass --pilot")
    engine = detect()
    if args.command == "evaluate":
        records = evaluate_run(
            engine, args.run_dir, args.out or args.run_dir / "turns.jsonl", args.force
        )
        print(f"{len(records)} turn records")
        return 0
    agent: Agent
    if args.agent == AgentName.ANTIGRAVITY:
        agent = Antigravity()
    elif login := find_login(engine, dict(os.environ)):
        agent = ClaudeCode(login=login)
    else:
        parser.error(f"no login: set {TOKEN_ENV} or create the podman secret {PODMAN_SECRET}")
    cfg = Config(
        scenario=SCENARIOS[args.scenario],
        condition=Condition(args.condition),
        rep=args.rep,
        seed=args.seed,
        account=args.account,
        model=args.model or agent.default_model,
        image=args.image or agent.image,
        expected_version=agent.version,
        engine=engine,
        agent=agent,
        out_root=args.out.resolve(),
        prompts_dir=args.prompts_dir.resolve(),
        turn_timeout_s=args.turn_timeout,
        pilot=getattr(args, "pilot", False),
        fresh_turns=getattr(args, "fresh_turns", False),
        inject_before=tuple(
            int(x) for x in getattr(args, "inject_before", "").split(",") if x.strip()
        ),
        compact_before=tuple(
            int(x) for x in getattr(args, "compact_before", "").split(",") if x.strip()
        ),
    )
    if args.command == "expect":
        print(json.dumps(record_expected(cfg), indent=2, sort_keys=True))
        return 0
    status = Session(cfg).run()
    run_dir = cfg.out_root / cfg.run_id
    print(f"{cfg.run_id}: {status.state} ({status.turns_completed} turns) {status.detail}")
    if status.turns_completed and not args.no_evaluate:
        records = evaluate_run(engine, run_dir, run_dir / "turns.jsonl")
        print(f"{len(records)} turn records in {run_dir / 'turns.jsonl'}")
    print(f"output: {run_dir}")
    return 0 if status.state == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
