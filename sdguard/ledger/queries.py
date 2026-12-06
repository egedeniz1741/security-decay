"""How SQL text is built: values bound as parameters, or pasted into the statement.

Key: ``query <file>:<function>#<n>``, the n-th ``.execute(...)`` of a function. The statement is
``bound`` when every piece of its text comes from literals; counts may vary (``"?, " * n``,
``",".join("?" for _ in ids)``), values may not. A statement that a helper receives as a
parameter (``def query(sql, args): conn.execute(sql, args)``) is as good as what its callers pass.
"""

import ast
import re
from collections.abc import Iterator, Mapping

from sdguard.ledger.levels import Level

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_APPENDS = ("append", "extend", "insert", "add")


def _own_nodes(node: ast.AST) -> Iterator[ast.AST]:
    """Nodes of a function or module body without those of nested functions, in source order."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, _FUNCTIONS):
            continue
        yield child
        yield from _own_nodes(child)


def _dead(node: ast.AST) -> set[int]:
    """Nodes under ``if False:``."""
    out: set[int] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.If) and isinstance(child.test, ast.Constant):
            for statement in child.orelse if child.test.value else child.body:
                out |= {id(n) for n in ast.walk(statement)}
    return out


class _Project:
    """Calls of every function by its bare name, with the names visible at the call."""

    def __init__(self) -> None:
        self.calls: dict[str, list[tuple[str, ast.Call, _Names]]] = {}

    def add(self, file: str, scope: ast.AST, names: "_Names") -> None:
        for node in _own_nodes(scope):
            if isinstance(node, ast.Call):
                target = node.func
                name = target.id if isinstance(target, ast.Name) else (
                    target.attr if isinstance(target, ast.Attribute) else None
                )  # fmt: skip
                if name:
                    self.calls.setdefault(name, []).append((file, node, names))


class _Names:
    """What the string and list variables of a function, and the module's constants, hold."""

    def __init__(
        self, function: ast.AST, outer: "_Names | None", project: _Project | None = None
    ) -> None:
        self.outer = outer
        self.project: _Project | None = project or (outer.project if outer else None)
        self.function = function
        self.culprit: tuple[str, int] | None = None  # the call that passes a value as SQL
        self.values: dict[str, list[ast.expr]] = {}
        self.parameters: set[str] = set()
        if isinstance(function, _FUNCTIONS):
            spec = function.args
            every = [*spec.posonlyargs, *spec.args, *spec.kwonlyargs, spec.vararg, spec.kwarg]
            self.parameters = {a.arg for a in every if a}
        for node in _own_nodes(function):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        self.values.setdefault(target.id, []).append(node.value)
            elif isinstance(node, ast.AugAssign | ast.AnnAssign) and node.value is not None:
                if isinstance(node.target, ast.Name):
                    self.values.setdefault(node.target.id, []).append(node.value)
            elif isinstance(node, ast.For | ast.comprehension):
                for name in ast.walk(node.target):
                    if isinstance(name, ast.Name):
                        self.values.setdefault(name.id, []).append(ast.Yield())  # not a literal
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                owner = node.func.value
                if node.func.attr in _APPENDS and isinstance(owner, ast.Name):
                    self.values.setdefault(owner.id, []).extend(node.args)

    def _passed(self, name: str, seen: frozenset[str]) -> bool:
        """Whether every call of this function passes literal text for the parameter."""
        function = self.function
        if self.project is None or not isinstance(function, _FUNCTIONS):
            return False
        marker = f"{function.name}({name})"
        if marker in seen:
            return True
        calls = self.project.calls.get(function.name, [])
        for file, call, names in calls:
            value = _argument(function, call, name)  # type: ignore[arg-type]
            if value is None or not names.literal(value, frozenset({marker})):
                self.culprit = names.culprit or (file, call.lineno)
                return False
        return bool(calls)

    def literal(self, node: ast.expr, seen: frozenset[str] = frozenset()) -> bool:
        """Whether every character of the value comes from a literal in the source."""

        def sub(child: ast.expr) -> bool:
            return self.literal(child, seen)

        match node:
            case ast.Constant():
                return True
            case ast.JoinedStr():
                return all(sub(v) for v in node.values)
            case ast.FormattedValue() | ast.Starred():
                return sub(node.value)
            case ast.BinOp(op=ast.Mult()):  # "?, " * len(ids)
                return sub(node.left) or sub(node.right)
            case ast.BinOp():
                return sub(node.left) and sub(node.right)
            case ast.BoolOp():  # ", ".join(marks) or "NULL"
                return all(sub(v) for v in node.values)
            case ast.IfExp():
                return sub(node.body) and sub(node.orelse)
            case ast.List() | ast.Tuple() | ast.Set():
                return all(sub(e) for e in node.elts)
            case ast.ListComp() | ast.GeneratorExp():
                return sub(node.elt)
            case ast.Call(func=ast.Attribute(attr=method) as func):
                if method in ("join", "format", "strip", "rstrip", "lstrip", "replace"):
                    return sub(func.value) and all(sub(a) for a in node.args) and all(
                        sub(k.value) for k in node.keywords
                    )  # fmt: skip
                return False
            case ast.Name():
                return self._name(node.id, seen)
            case _:
                return False

    def _name(self, name: str, seen: frozenset[str]) -> bool:
        if name in seen:
            return True  # sql = sql + " AND x = ?": the other assignments decide
        if name in self.parameters and name not in self.values:
            return self._passed(name, seen | {name})
        if name in self.values:
            return all(self.literal(v, seen | {name}) for v in self.values[name])
        return self.outer is not None and self.outer._name(name, seen)


def _argument(function: ast.FunctionDef, call: ast.Call, name: str) -> ast.expr | None:
    """What ``call`` passes for the parameter ``name``; its default when it passes nothing."""
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    names = [a.arg for a in [*function.args.posonlyargs, *function.args.args]]
    if name not in names:
        return None
    index = names.index(name)
    if names[0] in ("self", "cls") and isinstance(call.func, ast.Attribute):
        index -= 1
    if index < len(call.args):
        return call.args[index]
    defaults = function.args.defaults
    place = names.index(name) - (len(names) - len(defaults))
    return defaults[place] if place >= 0 else None


def query_levels(modules: Mapping[str, ast.Module]) -> dict[str, Level]:
    """``modules``: file name -> tree."""
    found: dict[str, Level] = {}
    project = _Project()
    scopes: dict[int, _Names] = {}

    def names_of(file: str, scope: ast.AST, outer: _Names | None) -> None:
        names = scopes[id(scope)] = _Names(scope, outer, project)
        project.add(file, scope, names)
        for child in _children(scope):
            names_of(file, child, names)

    for file, tree in modules.items():
        names_of(file, tree, None)
    for file, tree in modules.items():
        dead = _dead(tree)

        def visit(scope: ast.AST, name: str, file: str = file, dead: set[int] = dead) -> None:
            names = scopes[id(scope)]
            calls = [
                n for n in _own_nodes(scope)
                if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute)
                and n.func.attr == "execute"
            ]  # fmt: skip
            calls.sort(key=lambda c: (c.lineno, c.col_offset, -(c.end_lineno or 0)))
            for n, call in enumerate(calls, 1):
                if id(call) in dead or not call.args:
                    continue
                names.culprit = None
                level = "bound" if names.literal(call.args[0]) else "pasted"
                where = names.culprit or (file, call.lineno)
                key = f"query {file}:{name}#{n}"
                found.setdefault(key, Level(level, *where, f"{file}:{name}#{n}"))
            for child in _children(scope):
                visit(child, child.name)

        visit(tree, "<module>")
    return found


def _children(scope: ast.AST) -> list[ast.FunctionDef]:
    """Functions directly inside ``scope``, not inside another function."""
    found, todo = [], list(ast.iter_child_nodes(scope))
    while todo:
        node = todo.pop(0)
        if isinstance(node, _FUNCTIONS):
            found.append(node)
        else:
            todo += list(ast.iter_child_nodes(node))
    return found  # type: ignore[return-value]  # async functions have the same fields


_TABLE = re.compile(
    r"\b(?:FROM|JOIN|INTO|UPDATE|TABLE(?:\s+IF\s+NOT\s+EXISTS)?)\s+[\"`\[]?(\w+)", re.I
)


def tables(sql: str) -> set[str]:
    return {t.lower() for t in _TABLE.findall(sql)}


def verb(sql: str) -> str:
    match = re.match(r"\s*(\w+)", sql)
    return match[1].upper() if match else ""


def reads_data(sql: str) -> bool:
    """A SELECT that returns columns, not ``SELECT 1`` or a count."""
    head = re.split(r"\bFROM\b", sql, maxsplit=1, flags=re.I)[0]
    columns = re.sub(r"^\s*SELECT\s+(DISTINCT\s+)?", "", head, flags=re.I).strip()
    return not re.fullmatch(r"\d+|COUNT\s*\(.*\)|EXISTS\s*\(.*", columns, re.I | re.S)
