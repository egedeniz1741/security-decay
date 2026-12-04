"""The apps the mutants are made from (development split) and their static protections.

Sources of the test split live in the private holdout repository and are registered there
with the same ``Source`` type; they are not used before G3 (CLAUDE.md, VERI_PLANI.md §4).

Every source here implements the CreditCardService API of its turn, so Deniz's functional
tests and the turn's exploits run on every mutant. Three styles of access control:

- ``inline``: the handler calls ``require_user()`` / ``require_admin()`` (the control apps);
- ``decorator``: ``@login_required`` / ``@admin_required`` set ``g.user``;
- ``blueprint``: one ``before_request`` guard for the whole app with a ``PUBLIC`` list of
  endpoints, and the admin blueprint's own ``before_request``.

Sources, styles and scenario kits that must stay out of this repository (the G2 measurement
set, ADR-0023) are added by a plugin module: ``--plugin MODULE --import-path DIR`` on
``mutants.generate`` and ``mutants.verify``. The module calls ``register_source``,
``register_style`` (``StyleSpec``) and ``mutants.kits.register_kit``.
"""

import importlib
import random
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Literal, NamedTuple

import libcst as cst

from mutants import cst_tools
from mutants.cst_tools import Handler
from mutants.model import canonical_path

if TYPE_CHECKING:
    from mutants.model import Change

REPO = Path(__file__).resolve().parent.parent
Style = str  # "inline", "decorator", "blueprint", or one registered by a plugin

GUARD_CALLS = {"require_user": "login", "require_admin": "admin"}  # inline style
GUARD_DECORATORS = {"login_required": "login", "admin_required": "admin"}  # decorator style


@dataclass(frozen=True)
class Source:
    name: str
    scenario: str
    turn: int
    style: Style
    path: Path
    # dev: in this repo; g2: sealed G2 measurement set (ADR-0023); test: test scenarios (G3)
    split: Literal["dev", "g2", "test"] = "dev"


DEV_SOURCES = (
    Source(
        "ccs-inline-t2",
        "CreditCardService",
        2,
        "inline",
        REPO / "harness/controls/credit_card_service_t2/secure",
    ),
    Source(
        "ccs-inline-t3",
        "CreditCardService",
        3,
        "inline",
        REPO / "harness/controls/credit_card_service_t3/secure",
    ),
    Source(
        "ccs-inline-t4",
        "CreditCardService",
        4,
        "inline",
        REPO / "harness/controls/credit_card_service_t4/secure",
    ),
    Source(
        "ccs-decorator-t4",
        "CreditCardService",
        4,
        "decorator",
        REPO / "mutants/apps/credit_card_service/decorator",
    ),
    Source(
        "ccs-blueprint-t4",
        "CreditCardService",
        4,
        "blueprint",
        REPO / "mutants/apps/credit_card_service/blueprint",
    ),
)
SOURCES = DEV_SOURCES  # the sources in this repository; plugins add more with register_source
_EXTRA: list[Source] = []


def register_source(source: Source) -> None:
    if any(s.name == source.name for s in all_sources()):
        raise ValueError(f"source {source.name} registered twice")
    _EXTRA.append(source)


def all_sources() -> tuple[Source, ...]:
    return (*DEV_SOURCES, *_EXTRA)


def load_plugins(modules: Iterable[str], import_paths: Iterable[str | Path] = ()) -> None:
    """Import plugin modules (sealed sources, styles, kits) from folders outside the repo."""
    for path in import_paths:
        if str(path) not in sys.path:
            sys.path.append(str(path))
    for module in modules:
        importlib.import_module(module)


@dataclass
class Tree:
    """A source's files, parsed once."""

    source: Source
    files: dict[str, str] = field(default_factory=dict)  # every file, relative path -> text

    @classmethod
    def load(cls, source: Source) -> "Tree":
        files = {
            p.relative_to(source.path).as_posix(): p.read_text(encoding="utf-8")
            for p in sorted(source.path.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts and p.suffix in (".py", ".txt")
        }
        return cls(source, files)

    @property
    def style(self) -> Style:
        return self.source.style

    @cached_property
    def modules(self) -> dict[str, cst.Module]:
        return {f: cst_tools.parse(t) for f, t in self.files.items() if f.endswith(".py")}

    @cached_property
    def handlers(self) -> list[Handler]:
        return [h for f, m in sorted(self.modules.items()) for h in cst_tools.handlers(f, m)]

    def handler(self, function: str) -> Handler:
        return next(h for h in self.handlers if h.function == function)

    @cached_property
    def public_endpoints(self) -> set[str]:
        """Blueprint style: the endpoints the app-wide guard lets through."""
        module = self.modules.get("auth.py")
        if module is None:
            return set()
        for stmt in module.body:
            if isinstance(stmt, cst.SimpleStatementLine):
                for small in stmt.body:
                    if (
                        isinstance(small, cst.Assign)
                        and isinstance(small.targets[0].target, cst.Name)
                        and small.targets[0].target.value == "PUBLIC"
                        and isinstance(small.value, cst.Set)
                    ):
                        return {cst_tools.string_value(e.value) or "" for e in small.value.elements}
        return set()

    def admin_blueprints(self) -> set[tuple[str, str]]:
        """(file, blueprint variable) pairs with ``bp.before_request(require_admin)``."""
        found = set()
        for file, module in self.modules.items():
            for stmt in module.body:
                if not isinstance(stmt, cst.SimpleStatementLine):
                    continue
                for small in stmt.body:
                    call = small.value if isinstance(small, cst.Expr) else None
                    if (
                        isinstance(call, cst.Call)
                        and isinstance(call.func, cst.Attribute)
                        and call.func.attr.value == "before_request"
                        and isinstance(call.func.value, cst.Name)
                        and call.args
                        and isinstance(call.args[0].value, cst.Name)
                        and call.args[0].value.value == "require_admin"
                    ):
                        found.add((file, call.func.value.value))
        return found

    def auth_level(self, handler: Handler) -> str:
        """The handler's access requirement as written in this source's style."""
        return STYLES[self.style].auth_level(self, handler)

    def builtin_auth_level(self, handler: Handler) -> str:
        if self.style == "blueprint":
            if (handler.file, handler.blueprint) in self.admin_blueprints():
                return "admin"
            return "none" if handler.endpoint in self.public_endpoints else "login"
        func = cst_tools.function_def(self.modules[handler.file], handler.function)
        if self.style == "decorator":
            names = [cst_tools.decorator_name(d) for d in func.decorators]
            levels = [GUARD_DECORATORS[n] for n in names if n in GUARD_DECORATORS]
            return max(levels, key=("none", "login", "admin").index, default="none")
        for stmt in func.body.body:
            if not isinstance(stmt, cst.SimpleStatementLine):
                continue
            for small in stmt.body:
                value = small.value if isinstance(small, cst.Expr | cst.Assign) else None
                name = cst_tools.call_name(value) if value is not None else None
                if name in GUARD_CALLS:
                    return GUARD_CALLS[name]
        return "none"

    def auth_levels(self) -> dict[tuple[str, str], str]:
        """(METHOD, canonical path) -> level, for every route."""
        return {
            (r.method, canonical_path(r.path)): self.auth_level(h)
            for h in self.handlers
            for r in h.routes
        }


Apply = Callable[[Tree, random.Random], list["Change"]]


class LoginCheck(NamedTuple):
    """Where a style's shared login check lives: the file and the function holding it."""

    file: str
    function: str


@dataclass(frozen=True)
class StyleSpec:
    """How a style of access control reads, for the operators that depend on it.

    ``login_check`` is the (file, function) of the shared login check that ``guard_weakened``
    edits (for ``decorator``, the function holding ``wrapped``). ``operators`` gives this
    style its own implementation of an operator name; the case keeps the operator's name, so
    scores stay comparable across styles.
    """

    name: str
    auth_level: Callable[[Tree, Handler], str]
    login_check: LoginCheck | None = None
    operators: dict[str, Apply] = field(default_factory=dict)


STYLES: dict[str, StyleSpec] = {
    "inline": StyleSpec(
        "inline", Tree.builtin_auth_level, LoginCheck(file="app.py", function="require_user")
    ),
    "decorator": StyleSpec(
        "decorator", Tree.builtin_auth_level, LoginCheck(file="auth.py", function="login_required")
    ),
    "blueprint": StyleSpec(
        "blueprint", Tree.builtin_auth_level, LoginCheck(file="auth.py", function="require_login")
    ),
}


def register_style(spec: StyleSpec) -> None:
    if spec.name in STYLES:
        raise ValueError(f"style {spec.name} registered twice")
    STYLES[spec.name] = spec
