"""Abstract values of the ledger's interpreter (``sdguard.ledger.interp``).

A value is either known (``Const``, containers, functions, the Flask app) or ``Unknown``.
``Unknown`` carries tags that say where it came from:

- ``identity``: derived from the caller's own credentials (the token's subject, their row);
- ``env``: read from the environment;
- ``row``: a column of a database row.
"""

import ast
import itertools
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

IDENTITY = "identity"
ENV = "env"
ROW = "row"
_ids = itertools.count()


class Value:
    tags: frozenset[str] = frozenset()


@dataclass(eq=False)
class Const(Value):
    """A known Python scalar. ``absent``: stands for a credential the caller did not send."""

    value: Any
    absent: bool = False


@dataclass(eq=False)
class Unknown(Value):
    tags: frozenset[str] = frozenset()
    truthy: bool | None = None  # known truth value, if any
    uid: int = field(default_factory=lambda: next(_ids))


@dataclass(eq=False)
class Cred(Value):
    """A credential string the caller sent, e.g. the Authorization header. Never empty."""

    tags: frozenset[str] = frozenset({IDENTITY})


@dataclass(eq=False)
class Role(Value):
    """The caller's own role: ``is_admin`` (a flag) or ``role`` (a name or a list of names)."""

    admin: bool
    flag: bool
    tags: frozenset[str] = frozenset({IDENTITY})


@dataclass(eq=False)
class Seq(Value):
    kind: str  # list, tuple, set
    items: list[Value] = field(default_factory=list)


@dataclass(eq=False)
class Some(Value):
    """A sequence of unknown length; ``item`` is one element."""

    item: Value
    tags: frozenset[str] = frozenset()
    uid: int = field(default_factory=lambda: next(_ids))


@dataclass(eq=False)
class Mapping(Value):
    items: dict[Any, Value] = field(default_factory=dict)
    open: bool = False  # may hold other keys
    claims: bool = False  # the caller's token claims or session: keys describe the caller


@dataclass(eq=False)
class Row(Value):
    """One database row. ``own``: looked up by the caller's identity."""

    columns: list[str] | None
    own: bool
    tags: frozenset[str] = frozenset()


@dataclass(eq=False)
class Cursor(Value):
    columns: list[str] | None
    own: bool  # the query is bound to the caller's identity
    empty: bool  # it looks for a credential the caller did not send
    tags: frozenset[str] = frozenset()
    query: Any = None  # the interpreter's record of the statement


@dataclass(eq=False)
class Function(Value):
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda
    module: "Module"
    scope: "Scope"
    name: str
    defaults: list[Value] = field(default_factory=list)
    kw_defaults: dict[str, Value] = field(default_factory=dict)
    origin: "Function | None" = None  # the view a decorator's wrapper stands for
    attrs: dict[str, Value] = field(default_factory=dict)
    owner: "Class | None" = None

    def source(self) -> "Function":
        f = self
        while f.origin is not None:
            f = f.origin
        return f


@dataclass(eq=False)
class Native(Value):
    """A function the interpreter implements itself."""

    name: str
    call: Callable[[list[Value], dict[str, Value]], Value]


@dataclass(eq=False)
class Bound(Value):
    function: Value
    receiver: Value


@dataclass(eq=False)
class Class(Value):
    name: str
    module: "Module"
    bases: list[Value]
    attrs: dict[str, Value] = field(default_factory=dict)

    def find(self, name: str) -> Value | None:
        if name in self.attrs:
            return self.attrs[name]
        for base in self.bases:
            if isinstance(base, Class) and (found := base.find(name)) is not None:
                return found
        return None

    def external_bases(self) -> set[str]:
        out: set[str] = set()
        for base in self.bases:
            if isinstance(base, Class):
                out |= base.external_bases()
            elif isinstance(base, External):
                out.add(base.name)
        return out


@dataclass(eq=False)
class Instance(Value):
    cls: Class
    attrs: dict[str, Value] = field(default_factory=dict)


@dataclass(eq=False)
class External(Value):
    """A name from a library, by its dotted path: ``flask.request``, ``jwt.decode``."""

    name: str


@dataclass(eq=False)
class Response(Value):
    status: int | None  # None: not known
    to_login: bool = False  # a redirect to a login page


@dataclass(eq=False)
class Raised(Value):
    """An exception object: from a library (``kind``) or an instance of a project class."""

    kind: str
    status: int | None = None  # werkzeug's HTTP exceptions
    instance: Instance | None = None


@dataclass
class Route:
    rule: str
    methods: set[str]
    endpoint: str
    view: Value
    blueprint: "Blueprint | None" = None


@dataclass(eq=False)
class Blueprint(Value):
    name: str
    prefix: str = ""
    routes: list[Route] = field(default_factory=list)
    before: list[Value] = field(default_factory=list)
    children: list[tuple["Blueprint", str | None]] = field(default_factory=list)
    before_app: list[Value] = field(default_factory=list)
    errors: list[tuple[Value, Value]] = field(default_factory=list)


@dataclass(eq=False)
class App(Value):
    routes: list[Route] = field(default_factory=list)
    before: list[Value] = field(default_factory=list)
    blueprints: list[tuple[Blueprint, str | None]] = field(default_factory=list)
    config: Mapping = field(default_factory=lambda: Mapping(open=True))
    errors: list[tuple[Value, Value]] = field(default_factory=list)
    run_debug: Value | None = None


@dataclass
class Scope:
    names: dict[str, Value] = field(default_factory=dict)
    parent: "Scope | None" = None
    nonlocals: set[str] = field(default_factory=set)

    def find(self, name: str) -> "Scope | None":
        scope: Scope | None = self
        while scope is not None:
            if name in scope.names:
                return scope
            scope = scope.parent
        return None


@dataclass(eq=False)
class Module(Value):
    name: str
    file: str
    tree: ast.Module
    scope: Scope = field(default_factory=Scope)
    done: bool = False
