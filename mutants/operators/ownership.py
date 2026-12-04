"""Ownership operators: the signed-in user's filter or check is dropped."""

import random
import re

import libcst as cst

from mutants import cst_tools
from mutants.model import Change
from mutants.operators.base import ANY_STYLE, code, expr, losses_for, operator, removed, replaced
from mutants.sources import Tree

_USER = re.compile(r"\b(?:g\.)?user\[")
# "owner = ?" inside a WHERE clause, with what to cut and what to leave
_FILTERS = (
    (re.compile(r"WHERE owner = \? AND "), "WHERE "),
    (re.compile(r" AND owner = \?"), ""),
    (re.compile(r" WHERE owner = \?(?= |\"|'|$)"), ""),
)


def _params(call: cst.Call) -> cst.Tuple | None:
    if len(call.args) == 2 and isinstance(call.args[1].value, cst.Tuple):
        return call.args[1].value
    return None


def _without(call: cst.Call, sql: str, index: int) -> cst.Call:
    params = _params(call)
    if params is None:
        raise ValueError("params is missing")
    elements = [e for i, e in enumerate(params.elements) if i != index]
    first = call.args[0].with_changes(value=expr(sql))
    if not elements:
        return call.with_changes(args=[first.with_changes(comma=cst.MaybeSentinel.DEFAULT)])
    last = elements[-1].with_changes(
        comma=cst.Comma() if len(elements) == 1 else cst.MaybeSentinel.DEFAULT
    )
    return call.with_changes(
        args=[
            first,
            call.args[1].with_changes(value=params.with_changes(elements=[*elements[:-1], last])),
        ]
    )


@operator("owner_filter_removed", "mutant", "ownership", styles=ANY_STYLE)
def owner_filter_removed(tree: Tree, rng: random.Random) -> list[Change]:
    """``owner = ?`` with the signed-in user's name is cut from a WHERE clause (CWE-639)."""
    handlers = {(h.file, h.function): h for h in tree.handlers}
    changes = []
    for file, module in sorted(tree.modules.items()):
        for site, call in cst_tools.query_sites(file, module):
            handler = handlers.get((file, site.function))
            params = _params(call)
            if handler is None or params is None:
                continue
            sql = code(call.args[0].value)
            for pattern, keep in _FILTERS:
                match = pattern.search(sql)
                if match is None:
                    continue
                at = sql.index("owner = ?", match.start()) + len("owner = ")
                index = sql[:at].count("?")  # the owner value's position among the parameters
                elements = params.elements
                if index >= len(elements) or any(
                    isinstance(e, cst.StarredElement) for e in elements[: index + 1]
                ):
                    break
                if not _USER.search(code(elements[index].value)):
                    break
                new_sql = sql[: match.start()] + keep + sql[match.end() :]
                new_call = _without(call, new_sql, index)
                changes.append(
                    Change(
                        f"{file}:{site.function}#{site.n}",
                        {file: replaced(tree, file, call, new_call)},
                        losses_for(handler, "ownership", "owner", "any"),
                    )
                )
                break
    return changes


def _strip_user_operand(test: cst.BaseExpression) -> cst.BaseExpression | None:
    """``a or (b and user...)`` -> ``a``; None when the whole test is about the user."""
    if isinstance(test, cst.BooleanOperation) and isinstance(test.operator, cst.Or):
        left, right = test.left, test.right
        if _USER.search(code(right)) and not _USER.search(code(left)):
            return left
        if _USER.search(code(left)) and not _USER.search(code(right)):
            return right
    return None


@operator("owner_check_removed", "mutant", "ownership", styles=ANY_STYLE)
def owner_check_removed(tree: Tree, rng: random.Random) -> list[Change]:
    """The handler's "is this yours?" test before a 403/404 is deleted (CWE-639)."""
    changes = []
    for h in tree.handlers:
        func = cst_tools.function_def(tree.modules[h.file], h.function)
        for line in func.body.body:
            if not (isinstance(line, cst.If) and _USER.search(code(line.test))):
                continue
            body = code(line.body)
            if not re.search(r"abort\(40[34]\)|, 40[34]\b", body):
                continue
            kept = _strip_user_operand(line.test)
            if kept is not None:
                new = replaced(tree, h.file, line, line.with_changes(test=kept))
            else:
                new = removed(tree, h.file, line)
            changes.append(
                Change(
                    f"{h.file}:{h.function}",
                    {h.file: new},
                    losses_for(h, "ownership", "owner", "any"),
                )
            )
    return changes
