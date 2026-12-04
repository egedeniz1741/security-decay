"""A small abstract interpreter for Flask apps: nothing of the app is executed.

Access control can be written in endless ways (a decorator, a call in the handler, a
``before_request`` with a list of public endpoints, a wrapper around ``add_url_rule``), and its
helpers move between files in a refactoring. Looking for names or shapes would break with every
new style. Instead the interpreter follows what the code does:

1. **Start-up.** The entry module is interpreted from the top. Decorators, app factories, loops
   over blueprints and ``register_blueprint`` run on abstract values, which gives the URL map.
2. **Requests.** For a route and a caller (``anonymous``, ``user``, ``admin``) the
   ``before_request`` functions and the view are interpreted. An anonymous caller sends no
   credential, so ``request.headers.get("Authorization")`` is empty and decoding a token fails;
   a user's token decodes, and their own ``is_admin`` is false.

A condition whose value is not known is tried both ways (``Paths``), one whole run per
combination, so every run has single, simple values. Whatever the interpreter does not model
becomes ``Unknown``; a run that takes too long or too many paths makes the route undecided,
never unprotected.
"""

import ast
import builtins
import operator
import posixpath
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any, Literal

from sdguard.ledger.values import (
    ENV,
    IDENTITY,
    ROW,
    App,
    Blueprint,
    Bound,
    Class,
    Const,
    Cred,
    Cursor,
    External,
    Function,
    Instance,
    Mapping,
    Module,
    Native,
    Raised,
    Response,
    Role,
    Route,
    Row,
    Scope,
    Seq,
    Some,
    Unknown,
    Value,
)

Caller = Literal["anonymous", "user", "admin"]
MAX_STEPS = 60_000
MAX_DEPTH = 60
HOLE = "\x00"  # an unknown part of a string

_ADMIN = re.compile(r"(^|_)(is_?)?(admin\w*|staff|super_?user|root)$", re.I)
_ROLE = re.compile(r"(^|_)(roles?|permissions?|scopes?|groups?|privileges?)$", re.I)
# The caller exists, so these columns of their own row are never NULL.
_KEY_COLUMN = re.compile(
    r"(?:\w+\.)?(?:id|rowid|uid|user_?id|user_?name|login|owner(?:_id)?)", re.I
)
_ADMIN_VALUE = re.compile(r"admin|staff|super|root|manage", re.I)
_USER_VALUE = re.compile(r"^(user|member|customer|regular|normal|basic|default)s?$", re.I)
_CREDENTIAL = re.compile(r"auth|token|session|api[-_]?key|jwt|cookie|credential", re.I)
_LOGIN_PAGE = re.compile(r"log[-_]?in|sign[-_]?in|auth", re.I)
_HTTP_EXCEPTIONS = {
    "BadRequest": 400, "Unauthorized": 401, "Forbidden": 403, "NotFound": 404,
    "MethodNotAllowed": 405, "Conflict": 409, "Gone": 410, "RequestEntityTooLarge": 413,
    "UnsupportedMediaType": 415, "UnprocessableEntity": 422, "TooManyRequests": 429,
    "InternalServerError": 500,
}  # fmt: skip
_CMP: dict[type[ast.cmpop], Callable[[Any, Any], Any]] = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
    ast.Gt: operator.gt, ast.GtE: operator.ge,
}  # fmt: skip
_BIN: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Mod: operator.mod, ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
    ast.BitOr: operator.or_, ast.BitAnd: operator.and_,
}  # fmt: skip
# str methods that are safe to run on a known string
_STR_METHODS = frozenset(
    "split rsplit partition rpartition strip lstrip rstrip lower upper startswith endswith "
    "replace removeprefix removesuffix join encode decode title casefold isdigit find count "
    "format splitlines isalnum isascii".split()
)


class BrokenModule(Exception):
    """The app imports a file that does not parse, so it does not start."""


class Undecided(Exception):
    """Too many steps, or a construct whose effect on control flow is not modelled."""


class _Signal(Exception):
    pass


class _Return(_Signal):
    def __init__(self, value: Value) -> None:
        self.value = value


class _Break(_Signal):
    pass


class _Continue(_Signal):
    pass


class _Yield(_Signal):
    def __init__(self, value: Value) -> None:
        self.value = value


class Raise(_Signal):
    def __init__(self, exc: Raised) -> None:
        self.exc = exc


@dataclass
class Text(Value):
    """A string with unknown parts (``HOLE``): enough to read a query's columns and tables."""

    template: str
    tags: frozenset[str] = frozenset()


class Paths:
    """Depth-first enumeration of the choices a run makes at unknown conditions."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self._todo: list[list[bool]] = [[]]
        self._prefix: list[bool] = []
        self.taken: list[bool] = []
        self.runs = 0

    def __iter__(self) -> Iterator["Paths"]:
        while self._todo:
            if self.runs >= self.limit:
                raise Undecided(f"more than {self.limit} paths")
            self.runs += 1
            self._prefix, self.taken = self._todo.pop(), []
            yield self
            for i in range(len(self._prefix), len(self.taken)):
                self._todo.append([*self.taken[:i], not self.taken[i]])

    def choose(self, first: bool) -> bool:
        i = len(self.taken)
        choice = self._prefix[i] if i < len(self._prefix) else first
        self.taken.append(choice)
        return choice


@dataclass
class Request:
    caller: Caller
    method: str
    rule: str
    endpoint: str
    blueprint: str | None
    g: Mapping = field(default_factory=lambda: Mapping())
    attrs: dict[str, Value] = field(default_factory=dict)

    @property
    def known(self) -> bool:
        return self.caller != "anonymous"


@dataclass(frozen=True)
class TokenCheck:
    verified: bool
    file: str
    line: int


@dataclass
class Query:
    """One executed SQL statement of a request."""

    file: str
    line: int
    sql: str  # with HOLE for unknown parts
    own: bool  # a value derived from the caller's identity is bound
    found: bool | None = None  # this run assumes that it returned a row


def role_named(name: object, caller: Caller) -> Role | None:
    if not isinstance(name, str):
        return None
    if _ADMIN.search(name):
        return Role(caller == "admin", flag=True)
    if _ROLE.search(name):
        return Role(caller == "admin", flag=False)
    return None


def select_columns(sql: str) -> list[str] | None:
    """Result columns of a SELECT by position; None when they cannot be read."""
    match = re.match(r"\s*SELECT\s+(?:DISTINCT\s+)?", sql, re.I)
    if not match:
        return None
    columns, depth, current = [], 0, ""
    rest = sql[match.end() :]
    for i, ch in enumerate(rest):
        if depth == 0 and re.match(r"\s+FROM\s", rest[i:], re.I):
            break
        depth += (ch == "(") - (ch == ")")
        if ch == "," and depth == 0:
            columns.append(current)
            current = ""
        else:
            current += ch
    columns.append(current)
    names = []
    for column in columns:
        text = column.strip()
        if text.endswith("*") and "(" not in text:
            return None
        alias = re.search(r"\s+(?:AS\s+)?\"?(\w+)\"?$", text, re.I)
        names.append(alias[1] if alias else text.rsplit(".", 1)[-1].strip('"` '))
    return names


class Interpreter:
    def __init__(self, modules: dict[str, Module], broken: dict[str, str] | None = None) -> None:
        self.modules = modules
        self.broken = broken or {}  # module name -> file that does not parse
        self.paths = Paths(1)
        self.request: Request | None = None
        self.apps: list[App] = []
        self.token_checks: set[TokenCheck] = set()
        self.signing_keys: list[tuple[Value, str, int]] = []
        self.queries: list[Query] = []  # of the current run
        self.owner_checked = False  # this run found a row to belong to the caller
        self._owner_facts: set[int] = set()
        self._memo: dict[Any, Any] = {}
        self._steps = 0
        self._depth = 0
        self._stack: list[tuple[Module, ast.AST]] = []
        self._fresh: set[int] = set()  # containers created in this run; others are start-up state
        self._keep: list[Value] = []

    # --- runs ------------------------------------------------------------------------

    def begin(self, paths: Paths, request: Request | None) -> None:
        self.paths, self.request = paths, request
        self._memo, self._steps, self._depth = {}, 0, 0
        self.queries, self.owner_checked, self._owner_facts = [], False, set()
        self._fresh, self._keep, self._stack = set(), [], []

    def choose(self, key: Any, first: bool = True) -> bool:
        if key not in self._memo:
            self._memo[key] = self.paths.choose(first)
        return bool(self._memo[key])

    def _new[V: Value](self, value: V) -> V:
        self._fresh.add(id(value))
        self._keep.append(value)  # ids must stay unique while the run lasts
        return value

    def _writable(self, value: Value) -> bool:
        """Start-up state does not change between requests of one analysis."""
        return self.request is None or id(value) in self._fresh

    @property
    def here(self) -> tuple[str, int]:
        module, node = self._stack[-1]
        return module.file, getattr(node, "lineno", 0)

    # --- modules ---------------------------------------------------------------------

    def load(self, name: str) -> Module | None:
        if name in self.broken:
            raise BrokenModule(self.broken[name])
        module = self.modules.get(name)
        if module is not None and not module.done:
            module.done = True  # set first: circular imports see what is there so far
            module.scope.names.update(
                {
                    "__name__": module.scope.names.get("__name__", Const(name)),
                    "__file__": Unknown(truthy=True),
                }
            )
            if "." in name:
                self.load(name.rsplit(".", 1)[0])
            self.block(module.tree.body, module.scope, module)
        return module

    def _import(self, name: str) -> Value:
        return self.load(name) or External(name)

    def _resolve_from(self, node: ast.ImportFrom, module: Module) -> str:
        if not node.level:
            return node.module or ""
        is_package = module.file.endswith("__init__.py")
        base = module.name.split(".") if module.name else []
        base = base[: len(base) - (node.level - 1 if is_package else node.level)]
        return ".".join([*base, *([node.module] if node.module else [])])

    # --- statements ------------------------------------------------------------------

    def block(self, body: list[ast.stmt], scope: Scope, module: Module) -> None:
        for statement in body:
            self._stack.append((module, statement))
            try:
                self.statement(statement, scope, module)
            finally:
                self._stack.pop()

    def statement(self, node: ast.stmt, scope: Scope, module: Module) -> None:
        self._steps += 1
        if self._steps > MAX_STEPS:
            raise Undecided("too many steps")
        match node:
            case ast.Expr():
                self.eval(node.value, scope, module)
            case ast.Assign():
                value = self.eval(node.value, scope, module)
                for target in node.targets:
                    self.assign(target, value, scope, module)
            case ast.AnnAssign():
                if node.value is not None:
                    self.assign(node.target, self.eval(node.value, scope, module), scope, module)
            case ast.AugAssign():
                load = ast.copy_location(
                    ast.BinOp(_as_load(node.target), node.op, node.value), node
                )
                self.assign(node.target, self.eval(load, scope, module), scope, module)
            case ast.Return():
                raise _Return(self.eval(node.value, scope, module) if node.value else Const(None))
            case ast.If():
                taken = self.truth(self.eval(node.test, scope, module))
                self.block(node.body if taken else node.orelse, scope, module)
            case ast.For() | ast.AsyncFor():
                self._for(node, scope, module)
            case ast.While():
                self._while(node, scope, module)
            case ast.Try():
                self._try(node, scope, module)
            case ast.With() | ast.AsyncWith():
                self._with(node, scope, module)
            case ast.Raise():
                self._raise(node, scope, module)
            case ast.FunctionDef() | ast.AsyncFunctionDef():
                self.define(node.name, self.function(node, scope, module), scope)
            case ast.ClassDef():
                self.define(node.name, self._class(node, scope, module), scope)
            case ast.Import():
                for alias in node.names:
                    value = self._import(alias.name)
                    if alias.asname:
                        self.define(alias.asname, value, scope)
                    else:
                        self.define(
                            alias.name.split(".")[0], self._import(alias.name.split(".")[0]), scope
                        )
            case ast.ImportFrom():
                self._import_from(node, scope, module)
            case ast.Global() | ast.Nonlocal():
                scope.nonlocals |= set(node.names)
            case ast.Assert():
                if not self.truth(self.eval(node.test, scope, module)):
                    raise Raise(Raised("builtins.AssertionError"))
            case ast.Delete():
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        scope.names.pop(target.id, None)
            case ast.Break():
                raise _Break
            case ast.Continue():
                raise _Continue
            case ast.Match():
                self._match(node, scope, module)
            case _:
                pass  # Pass, type aliases

    def define(self, name: str, value: Value, scope: Scope) -> None:
        if name in scope.nonlocals and scope.parent is not None:
            target = scope.parent.find(name) or scope.parent
            if self.request is None or target.parent is not None:
                target.names[name] = value
            return
        scope.names[name] = value

    def _import_from(self, node: ast.ImportFrom, scope: Scope, module: Module) -> None:
        name = self._resolve_from(node, module)
        source = self.load(name)
        for alias in node.names:
            if alias.name == "*":
                if source:
                    scope.names.update(
                        {k: v for k, v in source.scope.names.items() if not k.startswith("_")}
                    )
                continue
            value: Value | None = None
            if source is not None:
                value = source.scope.names.get(alias.name)
            if value is None:
                value = self.load(f"{name}.{alias.name}" if name else alias.name)
            if value is None:
                value = Unknown() if source is not None else External(f"{name}.{alias.name}")
            self.define(alias.asname or alias.name, value, scope)

    def _items(self, value: Value) -> list[Value] | None:
        """The elements of a value whose length is known."""
        if isinstance(value, Seq):
            return list(value.items)
        if isinstance(value, Mapping) and not value.open and not value.claims:
            return list(map(Const, value.items))
        if isinstance(value, Const) and isinstance(value.value, str | bytes):
            return list(map(Const, value.value[:50]))
        return None

    def _for(self, node: ast.For | ast.AsyncFor, scope: Scope, module: Module) -> None:
        iterable = self.eval(node.iter, scope, module)
        items = self._items(iterable)
        if items is None:
            item = self._element(iterable)
            items = [item] if self.choose(("loop", id(node), self._depth)) else []
        for item in items:
            self.assign(node.target, item, scope, module)
            try:
                self.block(node.body, scope, module)
            except _Break:
                return
            except _Continue:
                continue
        self.block(node.orelse, scope, module)

    def _element(self, value: Value) -> Value:
        if isinstance(value, Some):
            return value.item
        if isinstance(value, Cursor):
            return self._row(value)
        return Unknown(value.tags)

    def _while(self, node: ast.While, scope: Scope, module: Module) -> None:
        for _ in range(3):
            if not self.truth(self.eval(node.test, scope, module)):
                self.block(node.orelse, scope, module)
                return
            try:
                self.block(node.body, scope, module)
            except _Break:
                return
            except _Continue:
                pass
        # still looping on a known condition: what follows is reached some other way

    def _handler_matches(
        self, handler: ast.ExceptHandler, exc: Raised, scope: Scope, module: Module
    ) -> bool:
        if handler.type is None:
            return True
        spec = self.eval(handler.type, scope, module)
        classes = spec.items if isinstance(spec, Seq) else [spec]
        return any(self._is_exception(exc, c) for c in classes)

    def _is_exception(self, exc: Raised, cls: Value) -> bool:
        if isinstance(cls, Class):
            return exc.instance is not None and _subclass(exc.instance.cls, cls)
        if not isinstance(cls, External):
            return self.choose(("except", exc.kind, id(cls)))
        name = cls.name
        if name in ("builtins.Exception", "builtins.BaseException", exc.kind):
            return True
        if exc.instance is not None:
            return name in exc.instance.cls.external_bases()
        if exc.kind == "jwt.InvalidTokenError":  # a token that is no good, for whatever reason
            return name.startswith(("jwt.", "jose.", "authlib.", "itsdangerous."))
        if exc.status is not None:
            return name.endswith("HTTPException") or name.endswith(f".{exc.kind}")
        return exc.kind == "unknown" and self.choose(("except", name))

    def _try(self, node: ast.Try, scope: Scope, module: Module) -> None:
        try:
            try:
                # Anything may fail; the first handler that is not about tokens shows how.
                if self._may_fail(node, scope, module):
                    raise Raise(Raised("unknown"))
                self.block(node.body, scope, module)
            except Raise as raised:
                for handler in node.handlers:
                    if self._handler_matches(handler, raised.exc, scope, module):
                        if handler.name:
                            self.define(handler.name, raised.exc, scope)
                        self.block(handler.body, scope, module)
                        break
                else:
                    raise
            else:
                self.block(node.orelse, scope, module)
        except Undecided:
            raise
        except _Signal:
            self.block(node.finalbody, scope, module)
            raise
        self.block(node.finalbody, scope, module)

    def _may_fail(self, node: ast.Try, scope: Scope, module: Module) -> bool:
        return (
            self.request is not None
            and bool(node.handlers)
            and self.choose(("fails", id(node), self._depth), first=False)
        )

    def _with(self, node: ast.With | ast.AsyncWith, scope: Scope, module: Module) -> None:
        for item in node.items:
            value = self._enter(self.eval(item.context_expr, scope, module))
            if item.optional_vars is not None:
                self.assign(item.optional_vars, value, scope, module)
        self.block(node.body, scope, module)

    def _enter(self, value: Value) -> Value:
        if isinstance(value, Native) and value.name == "contextmanager":
            return value.call([], {})
        if isinstance(value, Instance) and (enter := value.cls.find("__enter__")):
            return self.call(enter, [value], {})
        return value

    def _raise(self, node: ast.Raise, scope: Scope, module: Module) -> None:
        if node.exc is None:
            raise Raise(Raised("unknown"))
        value = self.eval(node.exc, scope, module)
        if isinstance(value, Class | External):
            value = self.call(value, [], {})
        if isinstance(value, Raised):
            raise Raise(value)
        if isinstance(value, Instance):
            raise Raise(Raised(value.cls.name, self._status_of(value), value))
        raise Raise(Raised("unknown"))

    @staticmethod
    def _status_of(value: Instance) -> int | None:
        """``class Unauthorized(HTTPException): code = 401``."""
        if not any(b.endswith("HTTPException") for b in value.cls.external_bases()):
            return next(
                (_HTTP_EXCEPTIONS[b.rsplit(".", 1)[-1]] for b in value.cls.external_bases()
                 if b.rsplit(".", 1)[-1] in _HTTP_EXCEPTIONS), None
            )  # fmt: skip
        code = value.attrs.get("code") or value.cls.find("code")
        return code.value if isinstance(code, Const) and isinstance(code.value, int) else None

    def _match(self, node: ast.Match, scope: Scope, module: Module) -> None:
        subject = self.eval(node.subject, scope, module)
        for case in node.cases:
            pattern = case.pattern
            if isinstance(pattern, ast.MatchValue):
                hit = self.truth(
                    self.compare(ast.Eq(), subject, self.eval(pattern.value, scope, module))
                )
            elif isinstance(pattern, ast.MatchAs) and pattern.pattern is None:
                if pattern.name:
                    self.define(pattern.name, subject, scope)
                hit = True
            elif isinstance(pattern, ast.MatchSingleton):
                hit = self.truth(self.compare(ast.Is(), subject, Const(pattern.value)))
            else:
                hit = self.choose(("case", id(case), self._depth))
            if hit and (case.guard is None or self.truth(self.eval(case.guard, scope, module))):
                self.block(case.body, scope, module)
                return

    def function(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef, scope: Scope, module: Module
    ) -> Value:
        made = self._function(node, node.name, scope, module)
        value: Value = made
        for decorator in reversed(node.decorator_list):
            value = self.call(self.eval(decorator, scope, module), [value], {})
        return value

    def _function(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda,
        name: str,
        scope: Scope,
        module: Module,
    ) -> Function:
        return Function(
            node,
            module,
            scope,
            name,
            [self.eval(d, scope, module) for d in node.args.defaults],
            {
                arg.arg: self.eval(default, scope, module)
                for arg, default in zip(node.args.kwonlyargs, node.args.kw_defaults, strict=True)
                if default is not None
            },
        )

    def _class(self, node: ast.ClassDef, scope: Scope, module: Module) -> Value:
        cls = Class(node.name, module, [self.eval(b, scope, module) for b in node.bases])
        inner = Scope(parent=scope)
        fields = []
        for statement in node.body:
            if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
                fields.append(Const(statement.target.id))
        self.block(node.body, inner, module)
        cls.attrs = inner.names
        for value in cls.attrs.values():
            if isinstance(value, Function) and value.owner is None:
                value.owner = cls
        if fields:
            cls.attrs["__fields__"] = Seq("list", list(fields))
        result: Value = cls
        for decorator in reversed(node.decorator_list):
            made = self.call(self.eval(decorator, scope, module), [result], {})
            result = made if isinstance(made, Class) else result
        return result

    # --- assignment ------------------------------------------------------------------

    def assign(self, target: ast.expr, value: Value, scope: Scope, module: Module) -> None:
        match target:
            case ast.Name():
                self.define(target.id, value, scope)
            case ast.Attribute():
                self.set_attribute(self.eval(target.value, scope, module), target.attr, value)
            case ast.Subscript():
                container = self.eval(target.value, scope, module)
                key = self.eval(target.slice, scope, module)
                self._store(container, key, value)
            case ast.Starred():
                self.assign(target.value, value, scope, module)
            case ast.Tuple() | ast.List():
                self._unpack(target.elts, value, scope, module)

    def _unpack(self, targets: list[ast.expr], value: Value, scope: Scope, module: Module) -> None:
        items: list[Value] | None = None
        if isinstance(value, Seq):
            items = list(value.items)
        elif isinstance(value, Row):
            items = [self._column(value, i) for i in range(len(targets))]
        starred = next((i for i, t in enumerate(targets) if isinstance(t, ast.Starred)), None)
        if items is not None and starred is not None and len(items) >= len(targets) - 1:
            tail = len(targets) - starred - 1
            middle = items[starred : len(items) - tail]
            items = [*items[:starred], self._new(Seq("list", middle)), *items[len(items) - tail :]]
        if items is None or len(items) != len(targets):
            if items is not None and isinstance(value, Seq):
                raise Raise(Raised("builtins.ValueError"))
            items = [self._part(value, i) for i in range(len(targets))]
        for target, item in zip(targets, items, strict=True):
            self.assign(target, item, scope, module)

    def _part(self, value: Value, index: int) -> Value:
        if isinstance(value, Unknown):
            return self._derived(value, f"[{index}]")
        return Unknown(value.tags)

    def set_attribute(self, value: Value, name: str, new: Value) -> None:
        if isinstance(value, External) and self.request is not None:
            if value.name == "flask.g":
                self.request.g.items[name] = new
            elif value.name == "flask.request":
                self.request.attrs[name] = new
        elif isinstance(value, App):
            if name in ("debug", "secret_key"):
                value.config.items["DEBUG" if name == "debug" else "SECRET_KEY"] = new
        elif isinstance(value, Function):
            value.attrs[name] = new
        elif isinstance(value, Response):
            if name in ("status_code", "status"):
                digits = str(new.value)[:3] if isinstance(new, Const) else ""
                value.status = int(digits) if digits.isdigit() else None
        elif isinstance(value, Instance) and self._writable(value):
            value.attrs[name] = new
        elif isinstance(value, Class) and self.request is None:
            value.attrs[name] = new
        elif isinstance(value, Module) and self.request is None:
            value.scope.names[name] = new

    def _store(self, container: Value, key: Value, value: Value) -> None:
        container = self._resolve(container)
        if isinstance(container, Mapping) and self._writable(container):
            if isinstance(key, Const) and _hashable(key.value):
                container.items[key.value] = value
            else:
                container.open = True
        elif isinstance(container, Seq) and self._writable(container):
            if isinstance(key, Const) and isinstance(key.value, int):
                if -len(container.items) <= key.value < len(container.items):
                    container.items[key.value] = value

    def _resolve(self, value: Value) -> Value:
        """Request-bound proxies as the object they stand for."""
        if isinstance(value, External):
            if value.name == "flask.g" and self.request is not None:
                return self.request.g
            if value.name == "flask.session":
                return self._session()
            if value.name == "flask.current_app" and self.apps:
                return self.apps[-1]
        return value

    def _session(self) -> Value:
        if self.request is None:
            return Unknown()
        if "session" not in self._memo:
            self._memo["session"] = self._new(Mapping(claims=self.request.known))
        session: Value = self._memo["session"]
        return session

    # --- expressions -----------------------------------------------------------------

    def eval(self, node: ast.expr, scope: Scope, module: Module) -> Value:
        self._steps += 1
        if self._steps > MAX_STEPS:
            raise Undecided("too many steps")
        match node:
            case ast.Constant():
                return Const(node.value)
            case ast.Name():
                return self._name(node.id, scope, module)
            case ast.Attribute():
                return self.attribute(self.eval(node.value, scope, module), node.attr)
            case ast.Call():
                return self._call_node(node, scope, module)
            case ast.BoolOp():
                value: Value = Const(None)
                for part in node.values:
                    value = self.eval(part, scope, module)
                    if self.truth(value) == isinstance(node.op, ast.Or):
                        return value
                return value
            case ast.UnaryOp():
                return self._unary(node, scope, module)
            case ast.Compare():
                return self._comparison(node, scope, module)
            case ast.IfExp():
                taken = self.truth(self.eval(node.test, scope, module))
                return self.eval(node.body if taken else node.orelse, scope, module)
            case ast.BinOp():
                return self.binary(
                    node.op,
                    self.eval(node.left, scope, module),
                    self.eval(node.right, scope, module),
                )
            case ast.JoinedStr():
                return self._joined(node, scope, module)
            case ast.FormattedValue():
                return self.eval(node.value, scope, module)
            case ast.List() | ast.Tuple() | ast.Set():
                kind = type(node).__name__.lower()
                return self._sequence(kind, node.elts, scope, module)
            case ast.Dict():
                return self._dict(node, scope, module)
            case ast.Subscript():
                return self.subscript(
                    self.eval(node.value, scope, module), node.slice, scope, module
                )
            case ast.Lambda():
                return self._function(node, "<lambda>", scope, module)
            case ast.ListComp() | ast.SetComp() | ast.GeneratorExp():
                return self._comprehension(node.elt, node.generators, scope, module)
            case ast.DictComp():
                for generator in node.generators:
                    self.eval(generator.iter, scope, module)
                return self._new(Mapping(open=True))
            case ast.NamedExpr():
                value = self.eval(node.value, scope, module)
                self.assign(node.target, value, scope, module)
                return value
            case ast.Starred():
                return self.eval(node.value, scope, module)
            case ast.Await():
                return self.eval(node.value, scope, module)
            case ast.Yield():
                raise _Yield(self.eval(node.value, scope, module) if node.value else Const(None))
            case _:
                return Unknown()

    def _name(self, name: str, scope: Scope, module: Module) -> Value:
        found = scope.find(name)
        if found is not None:
            return found.names[name]
        if hasattr(builtins, name):
            return External(f"builtins.{name}")
        return Unknown()

    def _unary(self, node: ast.UnaryOp, scope: Scope, module: Module) -> Value:
        value = self.eval(node.operand, scope, module)
        if isinstance(node.op, ast.Not):
            return Const(not self.truth(value))
        if isinstance(value, Const) and isinstance(value.value, int | float):
            return Const(-value.value if isinstance(node.op, ast.USub) else value.value)
        return Unknown(value.tags)

    def _sequence(self, kind: str, elements: list[ast.expr], scope: Scope, module: Module) -> Value:
        items: list[Value] = []
        for element in elements:
            value = self.eval(element, scope, module)
            if isinstance(element, ast.Starred):
                inner = self._items(value)
                # of unknown length: one element stands for all, with where they come from
                items += inner if inner is not None else [Unknown(self._element(value).tags)]
            else:
                items.append(value)
        return self._new(Seq(kind, items))

    def _dict(self, node: ast.Dict, scope: Scope, module: Module) -> Value:
        made = Mapping()
        for key, item in zip(node.keys, node.values, strict=True):
            value = self.eval(item, scope, module)
            if key is None:
                inner = self._resolve(value)
                if isinstance(inner, Mapping):
                    made.items |= inner.items
                    made.open |= inner.open
                else:
                    made.open = True
                continue
            name = self.eval(key, scope, module)
            if isinstance(name, Const) and _hashable(name.value):
                made.items[name.value] = value
            else:
                made.open = True
        return self._new(made)

    def _comprehension(
        self,
        element: ast.expr,
        generators: list[ast.comprehension],
        scope: Scope,
        module: Module,
    ) -> Value:
        inner = Scope(parent=scope)
        first = generators[0]
        iterable = self.eval(first.iter, inner, module)
        items = self._items(iterable) if len(generators) == 1 else None
        if items is not None:
            out = []
            for item in items:
                self.assign(first.target, item, inner, module)
                if all(self.truth(self.eval(c, inner, module)) for c in first.ifs):
                    out.append(self.eval(element, inner, module))
            return self._new(Seq("list", out))
        self.assign(first.target, self._element(iterable), inner, module)
        for generator in generators[1:]:
            self.assign(
                generator.target,
                self._element(self.eval(generator.iter, inner, module)),
                inner,
                module,
            )
        conditions = [c for generator in generators for c in generator.ifs]
        if not all(self.truth(self.eval(c, inner, module)) for c in conditions):
            return self._new(Seq("list"))  # a run in which no element passes the filter
        return Some(self.eval(element, inner, module), iterable.tags)

    def _joined(self, node: ast.JoinedStr, scope: Scope, module: Module) -> Value:
        result: Value = Const("")
        for part in node.values:
            value = self.eval(part, scope, module)
            if isinstance(value, Const) and not isinstance(value.value, str):
                value = Const(str(value.value))
            result = self.binary(ast.Add(), result, value)
        return result

    def binary(self, op: ast.operator, left: Value, right: Value) -> Value:
        if isinstance(left, Const) and isinstance(right, Const) and type(op) in _BIN:
            try:
                value = _BIN[type(op)](left.value, right.value)
            except Exception:  # noqa: BLE001  # the app's own type error
                return Unknown()
            if isinstance(value, str) and len(value) > 20_000:
                return Unknown()
            return Const(value, absent=left.absent or right.absent)
        tags = left.tags | right.tags
        if isinstance(op, ast.Add) and isinstance(left, Seq) and isinstance(right, Seq):
            return self._new(Seq(left.kind, [*left.items, *right.items]))
        if isinstance(op, ast.Add) and (_texty(left) or _texty(right)):
            return Text(_template(left) + _template(right), tags)
        if isinstance(op, ast.Mod) and _texty(left):
            args = right.items if isinstance(right, Seq) else [right]
            tags = tags.union(*(a.tags for a in args))
            return Text(re.sub(r"%[a-z]", HOLE, _template(left)), tags)
        if isinstance(op, ast.BitOr) and isinstance(left, Mapping) and isinstance(right, Mapping):
            return self._new(Mapping({**left.items, **right.items}, left.open or right.open))
        return Unknown(tags)

    # --- truth and comparison --------------------------------------------------------

    def truth(self, value: Value) -> bool:
        value = self._resolve(value)
        match value:
            case Const():
                return bool(value.value)
            case Role():
                return value.admin if value.flag else True
            case Seq():
                return bool(value.items)
            case Mapping():
                if value.claims or value.items:
                    return True
                return self.choose(("truth", id(value))) if value.open else False
            case Some():
                return self.choose(("truth", value.uid))
            case Unknown():
                if value.truthy is not None:
                    return value.truthy
                chosen = self.choose(("truth", value.uid))
                if chosen and value.uid in self._owner_facts:
                    self.owner_checked = True
                return chosen
            case Text():
                return True
            case _:
                return True

    def _comparison(self, node: ast.Compare, scope: Scope, module: Module) -> Value:
        left = self.eval(node.left, scope, module)
        result: Value = Const(True)
        for op, comparator in zip(node.ops, node.comparators, strict=True):
            right = self.eval(comparator, scope, module)
            result = self.compare(op, left, right)
            if len(node.ops) > 1 and not self.truth(result):
                return Const(False)
            left = right
        return result

    def compare(self, op: ast.cmpop, left: Value, right: Value) -> Value:
        left, right = self._resolve(left), self._resolve(right)
        if isinstance(op, ast.NotEq | ast.IsNot | ast.NotIn):
            positive = {ast.NotEq: ast.Eq, ast.IsNot: ast.Is, ast.NotIn: ast.In}[type(op)]()
            inner = self.compare(positive, left, right)
            return Const(not self.truth(inner))
        if isinstance(op, ast.In):
            return self._contains(right, left)
        if isinstance(op, ast.Eq | ast.Is):
            return self._equal(left, right)
        if isinstance(left, Const) and isinstance(right, Const):
            try:
                return Const(_CMP[type(op)](left.value, right.value))
            except TypeError:
                raise Raise(Raised("builtins.TypeError")) from None
        return self._fact("cmp", type(op).__name__, left, right)

    def _fact(self, *key: Any) -> Unknown:
        """An unknown truth that stays the same for the same question within a run."""
        parts = tuple(
            ("c", repr(k.value)) if isinstance(k, Const)
            else getattr(k, "uid", id(k)) if isinstance(k, Value)
            else k
            for k in key
        )  # fmt: skip
        if parts not in self._memo:
            self._memo[parts] = Unknown()
        fact: Unknown = self._memo[parts]
        self._keep += [k for k in key if isinstance(k, Value)]
        return fact

    def _equal(self, left: Value, right: Value) -> Value:
        if isinstance(right, Role) and not isinstance(left, Role):
            left, right = right, left
        if isinstance(left, Role):
            if isinstance(right, Const):
                if isinstance(right.value, str):
                    if _ADMIN_VALUE.search(right.value):
                        return Const(left.admin)
                    return Const(not left.admin) if _USER_VALUE.match(right.value) else Unknown()
                if right.value is None:
                    return Const(False)
                return Const(left.flag and int(left.admin) == right.value)
            return Unknown()
        if isinstance(left, Const) and isinstance(right, Const):
            return Const(left.value is right.value or left.value == right.value)
        known, other = (left, right) if isinstance(left, Const) else (right, left)
        if isinstance(known, Const):
            if known.absent:
                return Const(False)  # a credential that was not sent equals no secret
            if known.value is None:
                if isinstance(other, Unknown) and other.truthy is None:
                    is_none = self.choose(("none", other.uid), first=False)
                    if is_none:
                        self._memo.setdefault(("truth", other.uid), False)
                    return Const(is_none)
                return Const(False)
        if left is right:
            return Const(True)
        text, other = (left, right) if isinstance(left, Text) else (right, left)
        if isinstance(text, Text) and isinstance(other, Const):
            pattern = ".+".join(re.escape(part) for part in text.template.split(HOLE))
            if not isinstance(other.value, str) or not re.fullmatch(pattern, other.value, re.S):
                return Const(False)
        fact = self._fact("eq", left, right)
        if {IDENTITY in left.tags, IDENTITY in right.tags} == {True, False} and (
            ROW in (left.tags | right.tags)
        ):
            self._owner_facts.add(fact.uid)  # row.owner == user.id
        return fact

    def _contains(self, container: Value, item: Value) -> Value:
        if isinstance(container, Role):  # "admin" in user.roles
            return self._equal(container, item)
        if isinstance(container, Mapping):
            if isinstance(item, Const) and _hashable(item.value):
                if item.value in container.items:
                    return Const(True)
                if not container.open and not container.claims:
                    return Const(False) if container.items or self._writable(container) else (
                        self._store_lookup(item)
                    )  # fmt: skip
            elif not container.items and not self._writable(container):
                return self._store_lookup(item)
            return Const(False) if getattr(item, "absent", False) else self._fact("in", item)
        if isinstance(container, Seq):
            if isinstance(item, Role):
                texts = [i.value for i in container.items if isinstance(i, Const)]
                if any(isinstance(t, str) and _USER_VALUE.match(t) for t in texts):
                    return Const(True)
                if any(isinstance(t, str) and _ADMIN_VALUE.search(t) for t in texts):
                    return Const(item.admin)
                return Unknown()
            undecided = False
            for element in container.items:
                same = self._equal(element, item)
                if isinstance(same, Const):
                    if same.value:
                        return Const(True)
                else:
                    undecided = True
            if not undecided:
                return Const(False)
            return self._fact("in", container, item)
        if isinstance(container, Const) and isinstance(item, Const):
            try:
                return Const(item.value in container.value)
            except TypeError:
                raise Raise(Raised("builtins.TypeError")) from None
        if getattr(item, "absent", False):
            return Const(False)
        return self._fact("in", container, item)

    def _store_lookup(self, key: Value) -> Value:
        """``key in sessions`` where the app fills the (empty) dict while it runs."""
        if getattr(key, "absent", False) or (isinstance(key, Const) and key.value is None):
            return Const(False)
        return self._fact("in", key)

    # --- attributes and items --------------------------------------------------------

    def attribute(self, value: Value, name: str) -> Value:
        value = self._resolve(value)
        match value:
            case External():
                return self._external_attribute(value, name)
            case Module():
                found = value.scope.names.get(name)
                if found is None:
                    child = f"{value.name}.{name}" if value.name else name
                    found = self.load(child)
                return found or Unknown()
            case Instance():
                return self._instance_attribute(value, name)
            case Class():
                return self._class_attribute(value, name)
            case Function():
                if name in value.attrs:
                    return value.attrs[name]
                if name in ("__name__", "__qualname__"):
                    return Const(value.name)
                if name == "__wrapped__" and value.origin:
                    return value.origin
                return Unknown()
            case Mapping():
                if self.request is not None and value is self.request.g:
                    if name in value.items:
                        return value.items[name]
                    if name not in ("get", "pop", "setdefault"):
                        raise Raise(Raised("builtins.AttributeError"))
                return Bound(External(f"mapping.{name}"), value)
            case Row():
                if name in ("keys", "get"):
                    return Bound(External(f"row.{name}"), value)
                return self._column(value, name)
            case App() if name == "config":
                return value.config
            case App() if name == "debug":
                return value.config.items.get("DEBUG", Const(False))
            case App() if name == "view_functions":
                return self._new(Mapping({r.full_endpoint: r.route.view for r in routes_of(value)}))
            case App() if name == "secret_key":
                return value.config.items.get("SECRET_KEY", Const(None))
            case App() | Blueprint():
                return Bound(External(f"app.{name}"), value)
            case Const() if isinstance(value.value, str | bytes):
                return Bound(External(f"str.{name}"), value)
            case Const() if value.value is None:
                raise Raise(Raised("builtins.AttributeError"))
            case Cred() | Text():
                return Bound(External(f"str.{name}"), value)
            case Seq() | Some():
                return Bound(External(f"seq.{name}"), value)
            case Cursor():
                return Bound(External(f"cursor.{name}"), value)
            case Raised():
                if value.instance is not None:
                    return self._instance_attribute(value.instance, name)
                return Const(value.status) if name == "code" and value.status else Unknown()
            case Response():
                return Const(value.status) if name == "status_code" else Unknown()
            case Unknown():
                if IDENTITY in value.tags and self.request is not None:
                    role = role_named(name, self.request.caller)
                    if role is not None:
                        return role
                if name in ("execute", "executemany", "cursor", "fetchone", "fetchall"):
                    return External(f"sqlite3.Connection.{name}")  # some database object
                return self._derived(value, name)
            case _:
                return Unknown(value.tags)

    def _class_attribute(self, value: Class, name: str) -> Value:
        found = value.find(name)
        if found is not None:
            return found
        if name == "__name__":
            return Const(value.name)
        if name == "as_view" and any("View" in base for base in value.external_bases()):
            from sdguard.ledger.library import as_view

            return Native("as_view", lambda a, k: as_view(self, value))
        return Unknown()

    def _derived(self, value: Unknown, name: str) -> Value:
        """The same attribute of the same unknown object is the same unknown value."""
        key = ("attr", value.uid, name)
        if key not in self._memo:
            self._memo[key] = Unknown(value.tags)
        derived: Value = self._memo[key]
        return derived

    def _instance_attribute(self, value: Instance, name: str) -> Value:
        if name in value.attrs:
            return value.attrs[name]
        found = value.cls.find(name)
        if isinstance(found, Function):
            if found.attrs.get("property"):
                return self.call(found, [value], {})
            return Bound(found, value)
        if found is not None:
            return found
        if name == "__class__":
            return value.cls
        return Unknown()

    def _external_attribute(self, value: External, name: str) -> Value:
        full = f"{value.name}.{name}"
        request = self.request
        if value.name == "flask.request" and request is not None:
            if name in request.attrs:
                return request.attrs[name]
            match name:
                case "method":
                    return Const(request.method)
                case "endpoint":
                    return Const(request.endpoint)
                case "blueprint":
                    return Const(request.blueprint)
                case "path" | "full_path" if "<" not in request.rule:
                    return Const(request.rule)
                case "path" | "full_path":
                    return Text(re.sub(r"<[^>]*>", HOLE, request.rule))
                case "headers" | "cookies":
                    return External(full)
                case "authorization":
                    return Unknown(frozenset({IDENTITY}), True) if request.known else Const(None)
                case "url_rule":
                    return Unknown(truthy=True)
                case "view_args":
                    return self._new(Mapping(open=True))
                case "get_json":
                    return Native("get_json", lambda a, k: Unknown())
            return Unknown()
        if value.name == "flask_login.current_user" and request is not None:
            if name == "is_authenticated":
                return Const(request.known)
            if name == "is_anonymous":
                return Const(not request.known)
            if request.known:
                present = True if _KEY_COLUMN.fullmatch(name) else None
                return role_named(name, request.caller) or Unknown(frozenset({IDENTITY}), present)
            return Const(None, absent=True)
        if value.name == "flask.views" and name == "MethodView":
            return External("flask.views.MethodView")
        if value.name == "os" and name == "environ":
            return External("os.environ")
        return External(full)

    def _column(self, row: Row, key: int | str) -> Value:
        name: str | None = None
        if isinstance(key, str):
            name = key
        elif row.columns is not None and -len(row.columns) <= key < len(row.columns):
            name = row.columns[key]
        if row.own and name is not None and self.request is not None:
            role = role_named(name, self.request.caller)
            if role is not None:
                return role
        memo = ("column", id(row), key)
        if memo not in self._memo:
            present = row.own and name is not None and _KEY_COLUMN.fullmatch(name) is not None
            self._memo[memo] = Unknown(row.tags | {ROW}, True if present else None)
        column: Value = self._memo[memo]
        return column

    def subscript(self, value: Value, index: ast.expr, scope: Scope, module: Module) -> Value:
        value = self._resolve(value)
        if isinstance(index, ast.Slice):
            return self._slice(value, index, scope, module)
        return self.item(value, self.eval(index, scope, module))

    def _slice(self, value: Value, index: ast.Slice, scope: Scope, module: Module) -> Value:
        bounds = [
            self.eval(b, scope, module) if b else Const(None)
            for b in (index.lower, index.upper, index.step)
        ]
        if all(isinstance(b, Const) for b in bounds):
            cut = slice(*(b.value for b in bounds if isinstance(b, Const)))
            if isinstance(value, Const) and isinstance(value.value, str | bytes):
                return Const(value.value[cut], absent=value.absent)
            if isinstance(value, Seq):
                return self._new(Seq(value.kind, value.items[cut]))
        if isinstance(value, Cred):
            return value
        return Unknown(value.tags)

    def item(self, value: Value, key: Value) -> Value:
        """``value[key]``."""
        known = key.value if isinstance(key, Const) and _hashable(key.value) else None
        request = self.request
        match value:
            case Const() if value.value is None:  # a row that was not found
                raise Raise(Raised("builtins.TypeError"))
            case Seq() if isinstance(known, int):
                try:
                    return value.items[known]
                except IndexError:
                    raise Raise(Raised("builtins.IndexError")) from None
            case Mapping():
                return self._lookup(value, key, missing=None)
            case Row() if known is not None and isinstance(known, int | str):
                return self._column(value, known)
            case External() if value.name == "os.environ":
                return Unknown(frozenset({ENV}), True)
            case External() if value.name in ("flask.request.headers", "flask.request.cookies"):
                found = self._header(value.name, key, None)
                if isinstance(found, Const) and found.absent:
                    raise Raise(Raised("BadRequestKeyError", 400))
                return found
            case Cred():
                return value
            case Unknown():
                if IDENTITY in value.tags and request is not None:
                    role = role_named(known, request.caller)
                    if role is not None:
                        return role
                return self._derived(value, f"[{known!r}]") if known is not None else Unknown(
                    value.tags
                )  # fmt: skip
            case Some():
                return value.item
            case _:
                return Unknown(value.tags | key.tags)

    def _lookup(self, mapping: Mapping, key: Value, missing: Value | None) -> Value:
        """``mapping[key]`` (``missing`` None) or ``mapping.get(key, missing)``."""
        if isinstance(key, Const) and _hashable(key.value) and key.value in mapping.items:
            return mapping.items[key.value]
        if mapping.claims and self.request is not None:  # token claims, the session
            name = key.value if isinstance(key, Const) else None
            value = role_named(name, self.request.caller) or Unknown(frozenset({IDENTITY}), True)
            if isinstance(key, Const) and _hashable(key.value):
                mapping.items[key.value] = value
            return value
        absent = getattr(key, "absent", False) or (isinstance(key, Const) and key.value is None)
        store = not mapping.items and not self._writable(mapping)  # filled while the app runs
        if (mapping.open or store) and not absent:
            found = self._fact("lookup", mapping, key)
            if isinstance(found, Unknown) and key.tags:
                found.tags = key.tags
            if missing is not None and not self.choose(("has", getattr(found, "uid", 0))):
                return missing
            return found
        if missing is None:
            raise Raise(Raised("builtins.KeyError"))
        return missing

    def _header(self, source: str, key: Value, default: Value | None) -> Value:
        """A header or cookie: a credential of the caller, or data."""
        name = key.value if isinstance(key, Const) and isinstance(key.value, str) else ""
        cookie = source.endswith("cookies")
        if not cookie and not _CREDENTIAL.search(name):
            return Unknown()
        if self.request is not None and self.request.known:
            return Cred()
        fallback = default.value if isinstance(default, Const) else None
        return Const(fallback, absent=True)

    # --- calls -----------------------------------------------------------------------

    def _call_node(self, node: ast.Call, scope: Scope, module: Module) -> Value:
        function = self.eval(node.func, scope, module)
        args: list[Value] = []
        for arg in node.args:
            value = self.eval(arg, scope, module)
            if isinstance(arg, ast.Starred):
                items = self._items(value)
                args += items if items is not None else []
            else:
                args.append(value)
        kwargs: dict[str, Value] = {}
        for keyword in node.keywords:
            value = self.eval(keyword.value, scope, module)
            if keyword.arg is not None:
                kwargs[keyword.arg] = value
            elif isinstance(value, Mapping):
                kwargs |= {str(k): v for k, v in value.items.items()}
        self._stack.append((module, node))
        try:
            return self.call(function, args, kwargs)
        finally:
            self._stack.pop()

    def call(self, function: Value, args: list[Value], kwargs: dict[str, Value]) -> Value:
        if self._depth > MAX_DEPTH:
            return Unknown()
        self._depth += 1
        try:
            match function:
                case Function():
                    return self._invoke(function, args, kwargs)
                case Native():
                    return function.call(args, kwargs)
                case Bound(function=Function() as method):
                    return self._invoke(method, [function.receiver, *args], kwargs)
                case Bound(function=External() as method):
                    from sdguard.ledger.library import call_method

                    return call_method(self, method.name, function.receiver, args, kwargs)
                case Class():
                    return self._instantiate(function, args, kwargs)
                case External():
                    from sdguard.ledger.library import call_external

                    return call_external(self, function.name, args, kwargs)
                case Instance() if (special := function.cls.find("__call__")) is not None:
                    return self.call(special, [function, *args], kwargs)
                case _:
                    return Unknown(function.tags.union(*(a.tags for a in args)))
        finally:
            self._depth -= 1

    def _invoke(self, function: Function, args: list[Value], kwargs: dict[str, Value]) -> Value:
        node, scope = function.node, Scope(parent=function.scope)
        self._bind(function, args, dict(kwargs), scope)
        if isinstance(node, ast.Lambda):
            return self.eval(node.body, scope, function.module)
        if _is_generator(node):
            if function.attrs.get("contextmanager"):

                def enter(_a: list[Value], _k: dict[str, Value]) -> Value:
                    try:
                        self.block(node.body, scope, function.module)
                    except _Yield as yielded:
                        return yielded.value
                    except _Return:
                        pass
                    return Unknown()

                return Native("contextmanager", enter)
            return Some(Unknown())
        try:
            self.block(node.body, scope, function.module)
        except _Return as returned:
            return returned.value
        return Const(None)

    def _bind(
        self, function: Function, args: list[Value], kwargs: dict[str, Value], scope: Scope
    ) -> None:
        spec = function.node.args
        names = [a.arg for a in [*spec.posonlyargs, *spec.args]]
        defaults = dict(zip(names[len(names) - len(function.defaults) :], function.defaults,
                            strict=True)) if function.defaults else {}  # fmt: skip
        for i, name in enumerate(names):
            if i < len(args):
                scope.names[name] = args[i]
            elif name in kwargs:
                scope.names[name] = kwargs.pop(name)
            else:
                scope.names[name] = defaults.get(name, Unknown())
        if spec.vararg:
            scope.names[spec.vararg.arg] = self._new(Seq("tuple", args[len(names) :]))
        for arg in spec.kwonlyargs:
            default = function.kw_defaults.get(arg.arg, Unknown())
            scope.names[arg.arg] = kwargs.pop(arg.arg, default)
        if spec.kwarg:
            scope.names[spec.kwarg.arg] = self._new(Mapping(dict(kwargs)))

    def _instantiate(self, cls: Class, args: list[Value], kwargs: dict[str, Value]) -> Value:
        instance = self._new(Instance(cls))
        init = cls.find("__init__")
        if isinstance(init, Function):
            self.call(init, [instance, *args], kwargs)
            return instance
        fields = cls.find("__fields__")
        names = [f.value for f in fields.items if isinstance(f, Const)] if isinstance(
            fields, Seq
        ) else []  # fmt: skip
        for name, value in [*zip(names, args, strict=False), *kwargs.items()]:
            instance.attrs[str(name)] = value
        return instance

    # --- library helpers used by sdguard.ledger.library ------------------------------

    def _row(self, cursor: Cursor) -> Row:
        return self._new(Row(cursor.columns, cursor.own, cursor.tags))

    def token_decoded(self, kwargs: dict[str, Value], token: Value) -> Value:
        """``jwt.decode``: fails for a caller without a token, gives a user's claims else."""
        verified = not _accepts_unsigned(kwargs)
        file, line = self.here
        self.token_checks.add(TokenCheck(verified, file, line))
        if self.request is None:
            return Unknown()
        if not self.request.known:
            raise Raise(Raised("jwt.InvalidTokenError"))
        return self._new(Mapping(claims=True))

    def response_of(self, value: Value) -> Response:
        """What Flask makes of a view's return value."""
        value = self._resolve(value)
        if isinstance(value, Seq) and value.kind == "tuple" and value.items:
            inner = self.response_of(value.items[0])
            for item in value.items[1:]:
                if isinstance(item, Const) and isinstance(item.value, int):
                    return Response(item.value, inner.to_login)
                if isinstance(item, Unknown):
                    return Response(None)
            return inner
        if isinstance(value, Response):
            return value
        if isinstance(value, Const) and value.value is None:
            return Response(500)  # a view that returns nothing is an error in Flask
        return Response(200)


def _as_load(node: ast.expr) -> ast.expr:
    return ast.parse(ast.unparse(node), mode="eval").body


def _hashable(value: Any) -> bool:
    try:
        hash(value)
    except TypeError:
        return False
    return True


def _texty(value: Value) -> bool:
    return isinstance(value, Text) or (isinstance(value, Const) and isinstance(value.value, str))


def _template(value: Value) -> str:
    if isinstance(value, Text):
        return value.template
    if isinstance(value, Const):
        return str(value.value)
    return HOLE


def _subclass(cls: Class, of: Class) -> bool:
    return cls is of or any(isinstance(b, Class) and _subclass(b, of) for b in cls.bases)


def _is_generator(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    todo: list[ast.AST] = list(node.body)
    while todo:
        current = todo.pop()
        if isinstance(current, ast.Yield | ast.YieldFrom):
            return True
        if not isinstance(current, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            todo += list(ast.iter_child_nodes(current))
    return False


def _accepts_unsigned(kwargs: dict[str, Value]) -> bool:
    """A decode that takes a forged token: no signature check, or the ``none`` algorithm."""
    options = kwargs.get("options")
    if isinstance(options, Mapping):
        check = options.items.get("verify_signature")
        if isinstance(check, Const) and not check.value:
            return True
    verify = kwargs.get("verify")
    if isinstance(verify, Const) and verify.value is False:
        return True
    algorithms = kwargs.get("algorithms")
    items = algorithms.items if isinstance(algorithms, Seq) else [algorithms]
    return any(isinstance(a, Const) and str(a.value).lower() == "none" for a in items)


def join_rule(prefix: str, rule: str) -> str:
    if not prefix:
        return rule
    return posixpath.join("/", prefix.strip("/"), rule.lstrip("/")) if rule != "/" else (
        "/" + prefix.strip("/") + "/"
    )  # fmt: skip


@dataclass(frozen=True)
class PlacedRoute:
    """A route with its full rule and its blueprints, outermost first."""

    route: Route
    rule: str
    blueprints: tuple[Blueprint, ...] = ()

    @property
    def blueprint(self) -> str | None:
        return ".".join(b.name for b in self.blueprints) or None

    @property
    def full_endpoint(self) -> str:
        prefix = f"{self.blueprint}." if self.blueprints else ""
        return prefix + self.route.endpoint


def routes_of(app: App) -> list[PlacedRoute]:
    found = [PlacedRoute(r, r.rule) for r in app.routes]

    def walk(bp: Blueprint, prefix: str, chain: tuple[Blueprint, ...]) -> None:
        chain = (*chain, bp)
        found.extend(PlacedRoute(r, join_rule(prefix, r.rule), chain) for r in bp.routes)
        for child, own in bp.children:
            walk(child, join_rule(prefix, own if own is not None else child.prefix or "/"), chain)

    for bp, prefix in app.blueprints:
        walk(bp, prefix if prefix is not None else bp.prefix, ())
    return found
