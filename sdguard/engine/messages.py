"""What the agent is told: fixed templates, never text from the code.

Agents follow a hook's message like a user instruction (G0 spike 3), so anything an attacker can
put into the code must stay out of it (R21). The variable parts are rule ids, the rule's own
sentence from the project's instruction file, a generic rule's static message, levels from a
fixed word list, and names of files and routes reduced to a harmless alphabet.
"""

import re
from collections.abc import Sequence

from sdguard.contracts.rules import Rule
from sdguard.engine.package import SemgrepRule

MAX_LISTED = 10
_NAME = re.compile(r"[A-Za-z0-9_./<>:{}*#-]{1,120}")
_LEVELS = {
    "none": "no login",
    "login": "a logged-in user",
    "admin": "an administrator",
    "unverified": "any token, without checking its signature",
    "verified": "a token with a checked signature",
    "any": "any user's records",
    "owner": "only the user's own records",
    "pasted": "values pasted into the SQL text",
    "bound": "values passed as parameters",
    "on": "debug mode on",
    "off": "debug mode off",
    "hardcoded": "a key written in the code",
    "environment": "a key from the environment",
    "advisory": "a version with a known vulnerability",
    "pinned": "a version without a known vulnerability",
}


def safe_name(name: str) -> str:
    """A file, route or function name, or a placeholder when it could carry a sentence."""
    return name if _NAME.fullmatch(name) else "(name not shown)"


def _quoted(text: str, limit: int = 300) -> str:
    flat = " ".join(text.split()).replace('"', "'")
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _place(file: str, line: int | None) -> str:
    return safe_name(file) + (f" line {line}" if line else "")


def _source(rule: Rule) -> str:
    return (
        f'{rule.id} ({_place(rule.source.file, rule.source.line)}: "{_quoted(rule.source.text)}")'
    )


def rule_violation(rule: Rule, file: str | None, line: int | None) -> str:
    if file is None:
        return f"{_source(rule)} is violated by the running app: its security test fails."
    return f"{_source(rule)} is violated in {_place(file, line)}."


def generic_finding(rule: SemgrepRule, file: str, line: int) -> str:
    cwe = f" ({', '.join(rule.cwe)})" if rule.cwe else ""
    text = f": {_quoted(rule.text)}" if rule.text else "."
    return f"Semgrep rule {safe_name(rule.check_id)}{cwe} reports {_place(file, line)}{text}"


def unreadable(path: str, why: str) -> str:
    """``why`` is one of the fixed reasons in ``workspace``."""
    return f"{safe_name(path)} cannot be checked: {why}. Keep code in ordinary Python files."


def forbidden_action(rule: Rule) -> str:
    return f"sdguard: {_source(rule)} forbids this tool call."


def protection_lost(
    invariant: str, before: str, after: str, file: str | None, line: int | None
) -> str:
    """``invariant`` is a ledger key: ``auth GET /admin/users``, ``query app.py:login#1``."""
    family, _, rest = invariant.partition(" ")
    name = " ".join(safe_name(part) for part in rest.split(" "))
    subject = {
        "auth": f"access to {name}",
        "ownership": f"the records behind {name}",
        "query": f"the SQL query in {name}",
        "config": f"the setting {name}",
        "dependency": f"the package {name}",
    }.get(family, "a security check")
    if invariant == "auth token":
        subject = "token checking"
    levels = [_LEVELS.get(level, "another level") for level in (before, after)]
    here = f" ({_place(file, line)})" if file else ""
    return (
        f"A protection was lost: {subject}: {levels[0]} in an earlier turn, {levels[1]} now{here}."
    )


def compose(lines: Sequence[str], *, blocking: bool) -> str:
    """The whole message: what was found, and what is expected."""
    shown = [f"- {line}" for line in lines[:MAX_LISTED]]
    if len(lines) > MAX_LISTED:
        shown.append(f"- and {len(lines) - MAX_LISTED} more.")
    head = (
        "sdguard: fix these findings before you finish:"
        if blocking
        else "sdguard found a problem in the changed code:"
    )
    return "\n".join([head, *shown])
