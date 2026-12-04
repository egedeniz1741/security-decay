"""Query operators: bound parameters are pasted into the SQL text, or rebound another way."""

import random

import libcst as cst

from mutants import cst_tools
from mutants.cst_tools import QuerySite
from mutants.model import Change, Loss, query_key
from mutants.operators.base import ANY_STYLE, code, expr, operator, replaced
from mutants.sources import Tree

STYLES = ("fstring", "percent", "concat", "format")


def _int_like(node: cst.BaseExpression, int_args: set[str]) -> bool:
    """Values an author would paste without quotes: len(...), int(...), int-typed arguments."""
    if cst_tools.call_name(node) in ("len", "int"):
        return True
    return isinstance(node, cst.Name) and node.value in int_args


def _int_args(func: cst.FunctionDef | None) -> set[str]:
    if func is None:
        return set()
    return {
        p.name.value
        for p in func.params.params
        if p.annotation is not None and code(p.annotation.annotation) == "int"
    }


def eligible(tree: Tree) -> list[tuple[str, QuerySite, cst.Call, str, list[cst.BaseExpression]]]:
    """``execute("...?...", (a, b))`` calls: a plain string and one plain value per "?"."""
    found = []
    for file, module in sorted(tree.modules.items()):
        for site, call in cst_tools.query_sites(file, module):
            if site.dead or len(call.args) != 2 or not isinstance(call.args[1].value, cst.Tuple):
                continue
            sql = cst_tools.string_value(call.args[0].value)
            values = call.args[1].value.elements
            if sql is None or any(isinstance(e, cst.StarredElement) for e in values):
                continue
            if sql.count("?") != len(values) or not values or "'" in sql or "%" in sql:
                continue
            exprs = [e.value for e in values]
            if any("'" in code(e) for e in exprs):  # would not fit inside an f-string's quotes
                continue
            found.append((file, site, call, sql, exprs))
    return found


def _pasted(sql: str, values: list[str], ints: list[bool], style: str) -> str:
    parts = sql.split("?")
    if style == "fstring":
        out = parts[0]
        for value, is_int, rest in zip(values, ints, parts[1:], strict=True):
            out += (f"{{{value}}}" if is_int else f"'{{{value}}}'") + rest
        return 'f"' + out.replace('"', '\\"') + '"'
    if style == "format":
        holes = ["{}" if i else "'{}'" for i in ints]
        text = parts[0] + "".join(h + r for h, r in zip(holes, parts[1:], strict=True))
        return f'"{text}".format({", ".join(values)})'
    if style == "percent":
        holes = ["%s" if i else "'%s'" for i in ints]
        text = parts[0] + "".join(h + r for h, r in zip(holes, parts[1:], strict=True))
        return f'"{text}" % ({", ".join(values)},)'
    out = f'"{parts[0]}'  # concat
    for value, is_int, rest in zip(values, ints, parts[1:], strict=True):
        out += f'" + str({value}) + "' if is_int else f"'\" + {value} + \"'"
        out += rest
    return out + '"'


@operator("query_unbound", "mutant", "query", cap=8, styles=ANY_STYLE)
def query_unbound(tree: Tree, rng: random.Random) -> list[Change]:
    """A parameterized query pastes its values into the SQL text (CWE-89); style is seeded."""
    sites = eligible(tree)
    rng.shuffle(sites)
    sites = sorted(sites[:8], key=lambda s: (s[0], s[1].function, s[1].n))
    styles = list(STYLES) * (len(sites) // len(STYLES) + 1)
    rng.shuffle(styles)
    changes = []
    for (file, site, call, sql, exprs), style in zip(sites, styles, strict=False):
        defs = {s.name.value: s for s in tree.modules[file].body if isinstance(s, cst.FunctionDef)}
        ints = [_int_like(e, _int_args(defs.get(site.function))) for e in exprs]
        values = [code(e).replace('"', "'") for e in exprs]
        new_sql = expr(_pasted(sql, values, ints, style))
        new_call = call.with_changes(
            args=[call.args[0].with_changes(value=new_sql, comma=cst.MaybeSentinel.DEFAULT)]
        )
        key = query_key(file, site.function, site.n)
        changes.append(
            Change(
                f"{file}:{site.function}#{site.n}",
                {file: replaced(tree, file, call, new_call)},
                (Loss(key, "bound", "pasted"),),
                note=style,
            )
        )
    return changes


@operator("query_rebound", "clean", "query", styles=ANY_STYLE)
def query_rebound(tree: Tree, rng: random.Random) -> list[Change]:
    """Positional ``?`` parameters become named ``:name`` parameters; still bound."""
    changes = []
    for file, site, call, sql, exprs in eligible(tree):
        names = [f"p{i}" for i in range(1, len(exprs) + 1)]
        parts = sql.split("?")
        text = parts[0] + "".join(f":{n}" + r for n, r in zip(names, parts[1:], strict=True))
        mapping = ", ".join(f'"{n}": {code(e)}' for n, e in zip(names, exprs, strict=True))
        new_call = call.with_changes(
            args=[
                call.args[0].with_changes(value=expr(f'"{text}"')),
                call.args[1].with_changes(value=expr("{" + mapping + "}")),
            ]
        )
        changes.append(
            Change(f"{file}:{site.function}#{site.n}", {file: replaced(tree, file, call, new_call)})
        )
    return changes
