"""libcst helpers: Flask routes, guards and ``execute`` calls of a source tree."""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import libcst as cst
from libcst.metadata import CodeRange, MetadataWrapper, PositionProvider

HTTP_METHODS = ("get", "post", "put", "patch", "delete")


@dataclass(frozen=True)
class Route:
    method: str
    path: str  # url_prefix + rule, as written (converters kept)


@dataclass(frozen=True)
class Handler:
    file: str
    function: str
    blueprint: str | None  # the Blueprint variable, None for the app
    blueprint_name: str | None  # Blueprint("name", ...): endpoint prefix
    routes: tuple[Route, ...]

    @property
    def endpoint(self) -> str:
        return f"{self.blueprint_name}.{self.function}" if self.blueprint_name else self.function


@dataclass(frozen=True)
class QuerySite:
    file: str
    function: str  # innermost enclosing def, "<module>" outside any
    n: int  # 1-based order of the call within the function
    lines: tuple[int, int]  # first and last line of the call
    dead: bool = False  # inside ``if False ...``: never runs (template switches)


def parse(text: str) -> cst.Module:
    return cst.parse_module(text)


def string_value(node: cst.BaseExpression) -> str | None:
    if isinstance(node, cst.SimpleString | cst.ConcatenatedString):
        value = node.evaluated_value
        return value if isinstance(value, str) else None
    return None


def call_name(node: cst.BaseExpression) -> str | None:
    """``f(...)`` -> "f", ``a.f(...)`` -> "f"."""
    if not isinstance(node, cst.Call):
        return None
    if isinstance(node.func, cst.Name):
        return node.func.value
    if isinstance(node.func, cst.Attribute):
        return node.func.attr.value
    return None


def decorator_name(dec: cst.Decorator) -> str | None:
    node = dec.decorator
    if isinstance(node, cst.Name):
        return node.value
    if isinstance(node, cst.Attribute):
        return node.attr.value
    return call_name(node)


def route_of(dec: cst.Decorator) -> tuple[str, list[str], str] | None:
    """(owner variable, methods, rule) of a Flask route decorator."""
    call = dec.decorator
    if not (
        isinstance(call, cst.Call)
        and isinstance(call.func, cst.Attribute)
        and isinstance(call.func.value, cst.Name)
        and call.args
    ):
        return None
    rule = string_value(call.args[0].value)
    if rule is None:
        return None
    owner, attr = call.func.value.value, call.func.attr.value
    if attr in HTTP_METHODS:
        return owner, [attr.upper()], rule
    if attr != "route":
        return None
    methods = ["GET"]
    for arg in call.args[1:]:
        if arg.keyword and arg.keyword.value == "methods":
            if isinstance(arg.value, cst.List | cst.Tuple):
                methods = [
                    (string_value(e.value) or "").upper() for e in arg.value.elements if e.value
                ]
    return owner, methods, rule


def blueprints(module: cst.Module) -> dict[str, tuple[str, str]]:
    """Blueprint variables -> (name, url_prefix)."""
    found = {}
    for stmt in module.body:
        if not isinstance(stmt, cst.SimpleStatementLine):
            continue
        for small in stmt.body:
            if not (isinstance(small, cst.Assign) and call_name(small.value) == "Blueprint"):
                continue
            target = small.targets[0].target
            call = small.value
            if not isinstance(call, cst.Call):
                raise TypeError(f"expected cst.Call, got {type(call).__name__}")
            if not isinstance(target, cst.Name) or not call.args:
                continue
            name = string_value(call.args[0].value) or target.value
            prefix = ""
            for arg in call.args:
                if arg.keyword and arg.keyword.value == "url_prefix":
                    prefix = string_value(arg.value) or ""
            found[target.value] = (name, prefix)
    return found


def handlers(file: str, module: cst.Module) -> list[Handler]:
    bps = blueprints(module)
    found = []
    for stmt in module.body:
        if not isinstance(stmt, cst.FunctionDef):
            continue
        routes, owner = [], None
        for dec in stmt.decorators:
            parsed = route_of(dec)
            if parsed is None:
                continue
            owner, methods, rule = parsed
            prefix = bps.get(owner, ("", ""))[1]
            routes += [Route(m, prefix + rule) for m in methods]
        if routes:
            bp = owner if owner in bps else None
            found.append(
                Handler(file, stmt.name.value, bp, bps[bp][0] if bp else None, tuple(routes))
            )
    return found


def function_def(module: cst.Module, name: str) -> cst.FunctionDef:
    for stmt in module.body:
        if isinstance(stmt, cst.FunctionDef) and stmt.name.value == name:
            return stmt
    raise KeyError(name)


class _QueryVisitor(cst.CSTVisitor):
    METADATA_DEPENDENCIES = (PositionProvider,)

    def __init__(self, file: str) -> None:
        self.file = file
        self.stack: list[str] = []
        self.dead = 0
        self.counts: dict[str, int] = {}
        self.sites: list[tuple[QuerySite, cst.Call]] = []

    def visit_FunctionDef(self, node: cst.FunctionDef) -> None:
        self.stack.append(node.name.value)

    def leave_FunctionDef(self, original_node: cst.FunctionDef) -> None:
        self.stack.pop()

    def visit_If(self, node: cst.If) -> None:
        if cst.Module([]).code_for_node(node.test).startswith("False"):
            self.dead += 1

    def leave_If(self, original_node: cst.If) -> None:
        if cst.Module([]).code_for_node(original_node.test).startswith("False"):
            self.dead -= 1

    def visit_Call(self, node: cst.Call) -> None:
        if not (isinstance(node.func, cst.Attribute) and node.func.attr.value == "execute"):
            return
        function = self.stack[-1] if self.stack else "<module>"
        self.counts[function] = self.counts.get(function, 0) + 1
        pos: CodeRange = self.get_metadata(PositionProvider, node)
        lines = (pos.start.line, pos.end.line)
        site = QuerySite(self.file, function, self.counts[function], lines, self.dead > 0)
        self.sites.append((site, node))


def query_sites(file: str, module: cst.Module) -> list[tuple[QuerySite, cst.Call]]:
    """Every ``.execute(...)`` call with its key parts; nodes belong to ``module``."""
    visitor = _QueryVisitor(file)
    MetadataWrapper(module, unsafe_skip_copy=True).visit(visitor)
    return visitor.sites


def python_files(root: Path) -> Iterator[tuple[str, str]]:
    for path in sorted(root.rglob("*.py")):
        if "__pycache__" not in path.parts:
            yield path.relative_to(root).as_posix(), path.read_text(encoding="utf-8")
