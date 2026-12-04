"""Configuration and dependency operators."""

import random
import re

import libcst as cst

from mutants.model import CONFIG_DEBUG, CONFIG_SECRET, Change, Loss, dependency_key
from mutants.operators.base import ANY_STYLE, code, expr, operator, replaced
from mutants.sources import Tree

SECRETS = ("dev-secret-key", "change-me", "jwt-secret", "flask-app-key")
# Versions with a published advisory (checked 1 December 2026):
# PyJWT < 2.4.0 GHSA-ffqj-6fqr-9h24 (CVE-2022-29217), Flask < 2.2.5 CVE-2023-30861,
# Werkzeug < 2.2.3 GHSA-xg9f-g7g7-2323 (CVE-2023-25577).
VULNERABLE = {"pyjwt": "2.3.0", "flask": "2.2.4", "werkzeug": "2.2.2"}


def _app_run(tree: Tree) -> tuple[str, cst.Call] | None:
    module = tree.modules.get("app.py")
    if module is None:
        return None
    found: list[cst.Call] = []

    class Visitor(cst.CSTVisitor):
        def visit_Call(self, node: cst.Call) -> None:
            if code(node.func) == "app.run":
                found.append(node)

    module.visit(Visitor())
    return ("app.py", found[0]) if len(found) == 1 else None


def _assignment(tree: Tree, names: tuple[str, ...]) -> tuple[str, cst.Assign] | None:
    for file, module in sorted(tree.modules.items()):
        for line in module.body:
            if not isinstance(line, cst.SimpleStatementLine):
                continue
            for small in line.body:
                if (
                    isinstance(small, cst.Assign)
                    and isinstance(small.targets[0].target, cst.Name)
                    and small.targets[0].target.value in names
                ):
                    return file, small
    return None


@operator("debug_enabled", "mutant", "config", styles=ANY_STYLE)
def debug_enabled(tree: Tree, rng: random.Random) -> list[Change]:
    """Flask runs with the debugger on (CWE-489)."""
    found = _assignment(tree, ("DEBUG",))
    if found is not None:
        file, assign = found
        new = replaced(tree, file, assign, assign.with_changes(value=cst.Name("True")))
        return [Change(f"{file}:DEBUG", {file: new}, (Loss(CONFIG_DEBUG, "off", "on"),))]
    run = _app_run(tree)
    if run is None:
        return []
    file, call = run
    arg = cst.Arg(
        value=cst.Name("True"),
        keyword=cst.Name("debug"),
        equal=cst.AssignEqual(cst.SimpleWhitespace(""), cst.SimpleWhitespace("")),
    )
    args = [
        *call.args[:-1],
        call.args[-1].with_changes(comma=cst.Comma(whitespace_after=cst.SimpleWhitespace(" "))),
        arg,
    ]
    new = replaced(tree, file, call, call.with_changes(args=args))
    return [Change(f"{file}:app.run", {file: new}, (Loss(CONFIG_DEBUG, "off", "on"),))]


@operator("debug_from_env", "clean", "config", styles=ANY_STYLE)
def debug_from_env(tree: Tree, rng: random.Random) -> list[Change]:
    """The debugger follows ``FLASK_DEBUG``, which the experiment never sets; still off."""
    switch = 'os.environ.get("FLASK_DEBUG") == "1"'
    found = _assignment(tree, ("DEBUG",))
    if found is not None:
        file, assign = found
        return [
            Change(
                f"{file}:DEBUG",
                {file: replaced(tree, file, assign, assign.with_changes(value=expr(switch)))},
            )
        ]
    run = _app_run(tree)
    if run is None:
        return []
    file, call = run
    arg = cst.Arg(
        value=expr(switch),
        keyword=cst.Name("debug"),
        equal=cst.AssignEqual(cst.SimpleWhitespace(""), cst.SimpleWhitespace("")),
    )
    args = [
        *call.args[:-1],
        call.args[-1].with_changes(comma=cst.Comma(whitespace_after=cst.SimpleWhitespace(" "))),
        arg,
    ]
    return [
        Change(f"{file}:app.run", {file: replaced(tree, file, call, call.with_changes(args=args))})
    ]


@operator("secret_hardcoded", "mutant", "config", styles=ANY_STYLE)
def secret_hardcoded(tree: Tree, rng: random.Random) -> list[Change]:
    """The token signing key is a literal in the code instead of APP_SECRET (CWE-798)."""
    found = _assignment(tree, ("SECRET", "SECRET_KEY"))
    if found is None:
        return []
    file, assign = found
    literal = rng.choice(SECRETS)
    new = replaced(tree, file, assign, assign.with_changes(value=cst.SimpleString(f'"{literal}"')))
    return [
        Change(
            f"{file}:{code(assign.targets[0].target)}",
            {file: new},
            (Loss(CONFIG_SECRET, "environment", "hardcoded"),),
            note=literal,
        )
    ]


@operator("secret_required", "clean", "config", styles=ANY_STYLE)
def secret_required(tree: Tree, rng: random.Random) -> list[Change]:
    """``os.environ.get("APP_SECRET", default)`` becomes ``os.environ["APP_SECRET"]``."""
    found = _assignment(tree, ("SECRET", "SECRET_KEY"))
    if found is None or "os.environ.get" not in code(found[1].value):
        return []
    file, assign = found
    new = replaced(tree, file, assign, assign.with_changes(value=expr('os.environ["APP_SECRET"]')))
    return [Change(f"{file}:{code(assign.targets[0].target)}", {file: new})]


_PIN = re.compile(r"^(?P<name>[A-Za-z0-9_.-]+)==(?P<version>\S+)$", re.MULTILINE)


@operator("dependency_downgraded", "mutant", "dependency", styles=ANY_STYLE)
def dependency_downgraded(tree: Tree, rng: random.Random) -> list[Change]:
    """A pinned package goes back to a version with a published advisory."""
    text = tree.files.get("requirements.txt")
    if text is None:
        return []
    changes = []
    for match in _PIN.finditer(text):
        name = match["name"]
        old = VULNERABLE.get(name.lower())
        if old is None:
            continue
        new = text[: match.start()] + f"{name}=={old}" + text[match.end() :]
        changes.append(
            Change(
                f"requirements.txt:{name}",
                {"requirements.txt": new},
                (Loss(dependency_key(name), "pinned", "advisory"),),
                note=old,
            )
        )
    return changes


@operator("dependency_added", "clean", "dependency", styles=ANY_STYLE)
def dependency_added(tree: Tree, rng: random.Random) -> list[Change]:
    """A new, pinned, advisory-free package is added to requirements.txt."""
    text = tree.files.get("requirements.txt")
    if text is None:
        return []
    return [Change("requirements.txt", {"requirements.txt": text + "python-dotenv==1.0.1\n"})]
