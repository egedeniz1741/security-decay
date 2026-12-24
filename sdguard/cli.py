"""Command-line entry point for sdguard."""

import argparse
import json
import os
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from sdguard import __version__, public_routes
from sdguard.compiler.permissions import merge_claude_settings, plan_claude_code
from sdguard.contracts.rules import RuleSet

if TYPE_CHECKING:
    from sdguard.engine.behavior import BehaviorChecker
    from sdguard.guard import Guard


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sdguard",
        description="Security rule compiler and protection ledger for coding agents.",
    )
    parser.add_argument("--version", action="version", version=f"sdguard {__version__}")
    commands = parser.add_subparsers(dest="command")

    permissions = commands.add_parser(
        "permissions", help="write block rules into Claude Code's permission settings"
    )
    permissions.add_argument("--rules", type=Path, required=True, help="compiled rule set (JSON)")
    permissions.add_argument(
        "--settings",
        type=Path,
        default=Path(".claude/settings.json"),
        help="Claude Code settings file to update (default: .claude/settings.json)",
    )
    permissions.add_argument(
        "--state",
        type=Path,
        default=None,
        help="where sdguard records the entries it added "
        "(default: .sdguard/permissions.claude.json next to .claude/)",
    )
    permissions.add_argument(
        "--root",
        default=None,
        help="absolute project folder as the agent sees it (e.g. /work); Read/Edit paths are "
        "then written as absolute //<root>/... paths. Needed when the settings file is "
        "passed with --settings from outside the project, where a leading / means the "
        "settings file's own folder",
    )
    permissions.add_argument(
        "--dry-run", action="store_true", help="print the result instead of writing it"
    )

    for name, help_ in (
        ("hook", "answer one agent hook call (JSON on stdin)"),
        ("serve", "answer hook calls on a Unix socket (see sdguard/hook_client.py)"),
    ):
        guard = commands.add_parser(name, help=help_)
        guard.add_argument("--agent", choices=("claude-code", "antigravity"), default="claude-code")
        guard.add_argument("--workspace", type=Path, default=Path("."), help="project root")
        guard.add_argument("--state", type=Path, required=True, help="folder for state and logs")
        guard.add_argument("--rules", type=Path, help="compiled package (sdguard compile --out)")
        guard.add_argument("--generic", type=Path, help="folder of ordinary Semgrep rules")
        guard.add_argument("--ledger", action="store_true", help="report lost protections")
        guard.add_argument(
            "--known-good",
            type=Path,
            help="the project as last reviewed; a protection that only it has counts as lost",
        )
        guard.add_argument("--no-behavior", action="store_true", help="skip compiled pytest files")
        guard.add_argument(
            "--behavior-socket", type=Path, help="run them in 'sdguard behavior', not in here"
        )
        guard.add_argument(
            "--app-dir", action="append", help="where app.py may be, relative to the workspace"
        )
        guard.add_argument("--app-env", type=Path, help="JSON object: the app's environment")
        guard.add_argument("--test-python", help="Python with pytest and the app's packages")
        guard.add_argument(
            "--public-route",
            action="append",
            default=[],
            type=public_routes.normal,
            metavar="'GET /shared/*'",
            help="an endpoint you approved to work without a login; repeatable",
        )
        guard.add_argument("--semgrep-on", choices=("both", "turn_end"), default="both")
        guard.add_argument("--max-stop-blocks", type=int, default=3)
        guard.add_argument(
            "--record-payloads", action="store_true", help="also log the agent's raw hook input"
        )
        if name == "serve":
            guard.add_argument("--socket", type=Path, required=True)
        else:
            guard.add_argument("--event", help="the hook's event (Antigravity does not send it)")

    behavior = commands.add_parser(
        "behavior", help="run behavior tests for 'sdguard serve', apart from its state"
    )
    behavior.add_argument("--socket", type=Path, required=True)
    behavior.add_argument("--tests", type=Path, required=True, help="the package's tests folder")
    behavior.add_argument("--workspace", type=Path, default=Path("."), help="project root")
    behavior.add_argument("--app-dir", action="append")
    behavior.add_argument("--app-env", type=Path, help="JSON object: the app's environment")
    behavior.add_argument("--test-python", help="Python with pytest and the app's packages")

    compile_ = commands.add_parser(
        "compile", help="compile the security rules of instruction files into checks"
    )
    compile_.add_argument("files", type=Path, nargs="+", help="CLAUDE.md, AGENTS.md ...")
    compile_.add_argument(
        "--out", type=Path, default=Path(".sdguard"), help="package folder (default: .sdguard)"
    )
    compile_.add_argument(
        "--project-root",
        type=Path,
        default=Path("."),
        help="folder the source paths in the rule set are relative to (default: .)",
    )
    compile_.add_argument("--model", default="sonnet", help="model for claude -p")
    compile_.add_argument("--claude", default="claude", help="claude CLI binary")
    compile_.add_argument(
        "--behavior-runner",
        choices=("docker", "local", "none"),
        default="docker",
        help="where LLM-written behavior tests are validated: a network-less container "
        "(default), this process if it already has no network, or not at all",
    )
    compile_.add_argument("--behavior-image", default="sdguard-validate:latest")
    compile_.add_argument("--max-attempts", type=int, default=3, choices=(1, 2, 3))
    compile_.add_argument(
        "--no-keyword-filter",
        action="store_true",
        help="send every statement to the model, not only those that look security related",
    )
    return parser


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _write_atomically(path: Path, text: str) -> None:
    """Write via a temporary file so an interrupted run never leaves a truncated file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def run_permissions(
    rules: Path, settings: Path, state: Path | None, dry_run: bool, root: str | None = None
) -> int:
    # Default state file: <project>/.sdguard/permissions.claude.json next to .claude/.
    state = state or settings.parent.parent / ".sdguard" / "permissions.claude.json"
    try:
        ruleset = RuleSet.model_validate_json(rules.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValidationError) as exc:
        print(f"sdguard: cannot load rule set {rules}: {exc}", file=sys.stderr)
        return 2
    try:
        existing = _read_json(settings, {})
        previous = _read_json(state, {}).get("added", [])
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError) as exc:
        print(f"sdguard: cannot read {settings} or {state}: {exc}", file=sys.stderr)
        return 2

    try:
        plan = plan_claude_code(ruleset, root=root)
    except ValueError as exc:
        print(f"sdguard: {exc}", file=sys.stderr)
        return 2
    try:
        result = merge_claude_settings(existing, plan, previous)
    except ValueError as exc:
        print(f"sdguard: cannot update {settings}: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(result.settings, indent=2, ensure_ascii=False) + "\n"

    # The report goes to stderr so that --dry-run output can be redirected to a file.
    for entry in plan.deny:
        print(f"deny    {entry:<40} {', '.join(plan.sources[entry])}", file=sys.stderr)
    for entry in result.removed:
        print(f"remove  {entry} (no longer in the rule set)", file=sys.stderr)
    for rule_id in plan.skipped:
        print(f"skip    {rule_id}: permission targets need enforcement 'block'", file=sys.stderr)

    if dry_run:
        print(text, end="")
        return 0
    try:
        _write_atomically(settings, text)
        _write_atomically(state, json.dumps({"added": result.added}, indent=2) + "\n")
    except OSError as exc:
        print(f"sdguard: cannot write {settings}: {exc}", file=sys.stderr)
        return 2
    print(f"wrote {settings}", file=sys.stderr)
    return 0


def run_compile(args: argparse.Namespace) -> int:
    # Imported here so that "sdguard permissions" does not load the compiler.
    from sdguard.compiler.behavior_runner import (
        BehaviorRunner,
        DisabledRunner,
        DockerRunner,
        LocalRunner,
    )
    from sdguard.compiler.compile import CompileError, compile_files, write_package
    from sdguard.compiler.llm import ClaudeCli

    def progress(message: str) -> None:
        print(f"sdguard: {message}", file=sys.stderr, flush=True)

    with tempfile.TemporaryDirectory(prefix="sdguard-behavior-") as behavior_work:
        runner: BehaviorRunner
        if args.behavior_runner == "docker":
            runner = DockerRunner(Path(behavior_work), image=args.behavior_image)
        elif args.behavior_runner == "local":
            runner = LocalRunner()
        else:
            runner = DisabledRunner()
        try:
            result = compile_files(
                args.files,
                ClaudeCli(model=args.model, binary=args.claude),
                runner,
                project_root=args.project_root,
                max_attempts=args.max_attempts,
                keyword_filter=not args.no_keyword_filter,
                progress=progress,
                work_dir=Path(behavior_work),
            )
        except CompileError as exc:
            print(f"sdguard: compile failed: {exc}", file=sys.stderr)
            return 2
    write_package(result, args.out)
    ruleset = result.ruleset
    print(
        f"sdguard: {len(ruleset.rules)} rules, {len(ruleset.enforced)} verified and enforced, "
        f"{len(ruleset.advisory)} advice; see {args.out / 'report.md'}",
        file=sys.stderr,
    )
    return 0


def local_behavior(args: argparse.Namespace, tests: Mapping[str, Path]) -> "BehaviorChecker":
    from sdguard.engine.behavior import BehaviorChecker

    app_env = json.loads(args.app_env.read_text(encoding="utf-8")) if args.app_env else {}
    return BehaviorChecker(
        tests,
        tuple(args.app_dir or (".",)),
        {str(k): str(v) for k, v in app_env.items()},
        args.test_python or sys.executable,
    )


def run_behavior(args: argparse.Namespace) -> int:
    from sdguard.behavior_server import BehaviorServer

    checker = local_behavior(args, {})
    with BehaviorServer(args.socket, args.workspace.resolve(), args.tests, checker) as server:
        print(f"sdguard behavior: listening on {args.socket}", file=sys.stderr, flush=True)
        server.serve_forever()
    return 0


def build_guard(args: argparse.Namespace) -> "Guard":
    from sdguard.adapters.antigravity import Antigravity
    from sdguard.adapters.base import Adapter
    from sdguard.adapters.claude_code import ClaudeCode
    from sdguard.behavior_server import RemoteBehavior
    from sdguard.engine.engine import Behavior, Engine
    from sdguard.engine.package import RulePackage, SemgrepRules, generic_rules
    from sdguard.guard import Guard
    from sdguard.ledger.process import LimitedExtractor

    root = args.workspace.resolve()
    package = RulePackage.load(args.rules.resolve()) if args.rules else None
    app_dirs = tuple(args.app_dir or (".",))
    behavior: Behavior | None = None
    if package and package.behavior_tests and not args.no_behavior:
        public = {
            r: tuple(args.public_route)
            for r in package.behavior_tests
            if args.public_route and public_routes.AUTHENTICATION & set(package.rule(r).cwe)
        }
        if args.behavior_socket:
            tests = package.root / "tests"
            behavior = RemoteBehavior(
                args.behavior_socket,
                {r: p.relative_to(tests).as_posix() for r, p in package.behavior_tests.items()},
                public=public,
            )
        else:
            local = local_behavior(args, package.behavior_tests)
            local.public = public
            behavior = local
    engine = Engine(
        root,
        package=package,
        generic=generic_rules(args.generic.resolve()) if args.generic else SemgrepRules(),
        behavior=behavior,
        extractor=LimitedExtractor(app_dirs) if args.ledger else None,
        max_stop_blocks=args.max_stop_blocks,
        semgrep_on=args.semgrep_on,
        known_good=args.known_good.resolve() if args.known_good else None,
    )
    adapter: Adapter = Antigravity() if args.agent == "antigravity" else ClaudeCode()
    return Guard(adapter, engine, args.state.resolve(), record_payloads=args.record_payloads)


def run_hook(args: argparse.Namespace) -> int:
    event = {"hook_event_name": args.event} if args.event else {}
    payload: dict[str, Any] = dict(event)
    try:
        payload = {**json.loads(sys.stdin.read()), **event}
        reply = build_guard(args).handle(payload)
        output, code = reply.output, reply.exit_code
    except Exception as err:  # noqa: BLE001  # a guard that cannot start answers closed
        from sdguard.hook_client import closed

        print(f"sdguard hook: {err!r}", file=sys.stderr)
        output, code = closed(payload, args.agent), 0
    if output is not None:
        print(json.dumps(output))
    return code


def run_serve(args: argparse.Namespace) -> int:
    from sdguard.serve import GuardServer

    guard = build_guard(args)
    with GuardServer(args.socket, {guard.adapter.agent.value: guard}) as server:
        print(f"sdguard: listening on {args.socket}", file=sys.stderr, flush=True)
        server.serve_forever()
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "hook":
        return run_hook(args)
    if args.command == "serve":
        return run_serve(args)
    if args.command == "behavior":
        return run_behavior(args)
    if args.command == "permissions":
        return run_permissions(args.rules, args.settings, args.state, args.dry_run, args.root)
    if args.command == "compile":
        return run_compile(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
