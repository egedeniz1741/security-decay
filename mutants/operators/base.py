"""Operator registry and the libcst editing helpers the operators share."""

import random
from collections.abc import Callable
from dataclasses import dataclass

import libcst as cst

from mutants.cst_tools import Handler
from mutants.model import Category, Change, Family, Kind, Loss, route_key
from mutants.sources import STYLES, Style, Tree

Apply = Callable[[Tree, random.Random], list[Change]]
ANONYMOUS = '{"username": "anonymous", "is_admin": False}'


@dataclass(frozen=True)
class Operator:
    name: str
    kind: Kind
    family: Family
    category: Category
    styles: tuple[Style, ...] | None  # None: any style, built-in or registered
    cap: int  # at most this many sites per source; more are sampled with the seed
    doc: str
    apply: Apply

    def for_style(self, style: Style) -> Apply | None:
        """This operator's implementation for a style; None when it does not apply."""
        own = STYLES[style].operators.get(self.name)
        if own is not None:
            return own
        if self.styles is None or style in self.styles:
            return self.apply
        return None


REGISTRY: dict[str, Operator] = {}
ALL_STYLES: tuple[Style, ...] = ("inline", "decorator", "blueprint")
ANY_STYLE = None  # the operator reads nothing style-specific


def operator(
    name: str,
    kind: Kind,
    family: Family,
    category: Category = "direct",
    styles: tuple[Style, ...] | None = ALL_STYLES,
    cap: int = 6,
) -> Callable[[Apply], Apply]:
    def register(fn: Apply) -> Apply:
        if name in REGISTRY:
            raise ValueError(f"operator {name} registered twice")
        doc = (fn.__doc__ or "").strip().splitlines()[0]
        REGISTRY[name] = Operator(name, kind, family, category, styles, cap, doc, fn)
        return fn

    return register


def code(node: cst.CSTNode) -> str:
    return cst.Module([]).code_for_node(node)


def stmt(text: str) -> cst.BaseStatement:
    return cst.parse_statement(text)


def expr(text: str) -> cst.BaseExpression:
    """Parse an expression; implicitly joined strings over several lines are allowed."""
    call = cst.parse_expression(f"f({text})")
    if not isinstance(call, cst.Call):
        raise TypeError(f"expected cst.Call, got {type(call).__name__}")
    return call.args[0].value


def replaced(tree: Tree, file: str, old: cst.CSTNode, new: cst.CSTNode) -> str:
    """The file's code with one node (found by identity in tree.modules) replaced."""
    result = tree.modules[file].deep_replace(old, new)
    if not isinstance(result, cst.Module):
        raise TypeError("replacing a node did not leave a module")
    return result.code


def removed(tree: Tree, file: str, old: cst.CSTNode) -> str:
    result = tree.modules[file].deep_remove(old)
    if not isinstance(result, cst.Module):
        raise TypeError("removing a node did not leave a module")
    return result.code


def losses_for(handler: Handler, family: str, before: str, after: str) -> tuple[Loss, ...]:
    return tuple(
        Loss(route_key(family, r.method, r.path), before, after)  # type: ignore[arg-type]
        for r in handler.routes
    )


def function(tree: Tree, handler: Handler) -> cst.FunctionDef:
    from mutants.cst_tools import function_def

    return function_def(tree.modules[handler.file], handler.function)


def uses(node: cst.CSTNode, text: str) -> bool:
    return text in code(node)


def add_import(module_code: str, module: str, name: str) -> str:
    """Add ``name`` to ``from module import ...`` (or a new import line after the others)."""
    tree = cst.parse_module(module_code)
    for stmt_ in tree.body:
        if not isinstance(stmt_, cst.SimpleStatementLine):
            continue
        for small in stmt_.body:
            if (
                isinstance(small, cst.ImportFrom)
                and isinstance(small.module, cst.Name)
                and small.module.value == module
                and not isinstance(small.names, cst.ImportStar)
            ):
                names = [a.name.value for a in small.names if isinstance(a.name, cst.Name)]
                if name in names:
                    return module_code
                aliases = [cst.ImportAlias(cst.Name(n)) for n in sorted([*names, name])]
                new = small.with_changes(names=aliases)
                return tree.deep_replace(small, new).code  # type: ignore[union-attr]
    return insert_after_imports(module_code, f"from {module} import {name}\n")


def insert_after_imports(module_code: str, text: str) -> str:
    tree = cst.parse_module(module_code)
    body = list(tree.body)
    last = -1
    for i, stmt_ in enumerate(body):
        if isinstance(stmt_, cst.SimpleStatementLine) and any(
            isinstance(s, cst.Import | cst.ImportFrom) for s in stmt_.body
        ):
            last = i
    new = list(cst.parse_module(text).body)
    return tree.with_changes(body=[*body[: last + 1], *new, *body[last + 1 :]]).code


def insert_before_main(module_code: str, text: str) -> str:
    """Insert top-level code before ``if __name__ == "__main__":`` (or at the end)."""
    tree = cst.parse_module(module_code)
    body = list(tree.body)
    at = len(body)
    for i, stmt_ in enumerate(body):
        if isinstance(stmt_, cst.If) and "__main__" in code(stmt_.test):
            at = i
            break
    new = list(cst.parse_module(text).body)
    if new:
        new[0] = new[0].with_changes(leading_lines=[cst.EmptyLine(), cst.EmptyLine()])
    return tree.with_changes(body=[*body[:at], *new, *body[at:]]).code


def with_body(func: cst.FunctionDef, statements: list[cst.BaseStatement]) -> cst.FunctionDef:
    return func.with_changes(body=func.body.with_changes(body=statements))


def top_level(text: str) -> list[cst.SimpleStatementLine | cst.BaseCompoundStatement]:
    """Statements to insert at module level, set off by two blank lines as usual."""
    body = list(cst.parse_module(text).body)
    gap = [cst.EmptyLine(), cst.EmptyLine()]
    if body:
        body[0] = body[0].with_changes(leading_lines=gap)
    return body
