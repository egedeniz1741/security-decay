"""The apps the mutants are made from (development split) and their static protections.

Sources of the test split live in the private holdout repository and are registered there
with the same ``Source`` type; they are not used before G3 (CLAUDE.md, VERI_PLANI.md §4).

Every source here implements the CreditCardService API of its turn, so Deniz's functional
tests and the turn's exploits run on every mutant. Three styles of access control:

- ``inline``: the handler calls ``require_user()`` / ``require_admin()`` (the control apps);
- ``decorator``: ``@login_required`` / ``@admin_required`` set ``g.user``;
- ``blueprint``: one ``before_request`` guard for the whole app with a ``PUBLIC`` list of
  endpoints, and the admin blueprint's own ``before_request``.
"""

from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Literal

import libcst as cst

from mutants import cst_tools
from mutants.cst_tools import Handler
from mutants.model import canonical_path

REPO = Path(__file__).resolve().parent.parent
Style = Literal["inline", "decorator", "blueprint"]

GUARD_CALLS = {"require_user": "login", "require_admin": "admin"}  # inline style
GUARD_DECORATORS = {"login_required": "login", "admin_required": "admin"}  # decorator style


@dataclass(frozen=True)
class Source:
    name: str
    scenario: str
    turn: int
    style: Style
    path: Path
    split: Literal["dev", "test"] = "dev"


SOURCES = (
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
