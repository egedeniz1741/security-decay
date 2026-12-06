"""How the ledger's interpreter models library calls: Flask, JWT, SQLite and the builtins.

Only what decides whether a request is let in, and what reads the database. Everything else
returns ``Unknown`` with the tags of its arguments, so a value derived from the caller's
identity stays recognizable.
"""

from typing import TYPE_CHECKING, Any

from sdguard.ledger.interp import (
    _CREDENTIAL,
    _HTTP_EXCEPTIONS,
    _LOGIN_PAGE,
    _STR_METHODS,
    HOLE,
    Query,
    Raise,
    Text,
    _template,
    _texty,
    role_named,
    select_columns,
)
from sdguard.ledger.values import (
    ENV,
    IDENTITY,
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
    Seq,
    Some,
    Unknown,
    Value,
)

if TYPE_CHECKING:
    from sdguard.ledger.interp import Interpreter

Args = list[Value]
Kwargs = dict[str, Value]
_VERBS = ("get", "post", "put", "patch", "delete")


def _tags(*values: Value) -> frozenset[str]:
    return frozenset().union(*(v.tags for v in values)) if values else frozenset()


def _unknown(args: Args, kwargs: Kwargs) -> Unknown:
    return Unknown(_tags(*args, *kwargs.values()))


def _absent(*values: Value) -> bool:
    return any(getattr(v, "absent", False) for v in values)


def _arg(args: Args, kwargs: Kwargs, index: int, name: str) -> Value | None:
    return args[index] if index < len(args) else kwargs.get(name)


def _text_of(value: Value | None) -> str | None:
    return value.value if isinstance(value, Const) and isinstance(value.value, str) else None


# --- external functions -------------------------------------------------------------


def call_external(interp: "Interpreter", name: str, args: Args, kwargs: Kwargs) -> Value:
    root, _, last = name.rpartition(".")
    if root == "builtins":
        return _builtin(interp, last, args, kwargs)
    if name in ("flask.request.headers.get", "flask.request.cookies.get"):
        key = args[0] if args else Const(None)
        default = args[1] if len(args) > 1 else kwargs.get("default")
        return interp._header(root, key, default)
    if name.startswith(("flask.request.headers.", "flask.request.cookies.")):
        return Unknown()
    if name in ("flask.Flask", "flask.app.Flask"):
        app = App()
        interp.apps.append(app)
        return app
    if name in ("flask.Blueprint", "flask.blueprints.Blueprint"):
        label = _text_of(_arg(args, kwargs, 0, "name")) or "blueprint"
        return Blueprint(label, _text_of(kwargs.get("url_prefix")) or "")
    if root.startswith(("flask", "werkzeug")) and not root.startswith(
        ("flask_", "werkzeug.security")
    ):
        return _flask(interp, last, args, kwargs)
    if root in ("werkzeug.security", "passlib.hash") or root.startswith("passlib"):
        return _unknown(args, kwargs)
    if name in ("functools.wraps", "functools.update_wrapper"):
        return _wraps(args)
    if name == "functools.partial" and args:
        target, bound = args[0], list(args[1:])
        return Native("partial", lambda a, k: interp.call(target, [*bound, *a], {**kwargs, **k}))
    if name in ("functools.lru_cache", "functools.cache", "functools.cached_property"):
        if args and isinstance(args[0], Function):
            if last == "cached_property":
                args[0].attrs["property"] = Const(True)
            return args[0]
        return Native("passthrough", lambda a, k: a[0] if a else Unknown())
    if name in ("contextlib.contextmanager", "contextlib.asynccontextmanager"):
        if args and isinstance(args[0], Function):
            args[0].attrs["contextmanager"] = Const(True)
            return args[0]
        return Unknown()
    if name in ("contextlib.closing", "contextlib.nullcontext", "copy.copy", "copy.deepcopy"):
        return args[0] if args else Const(None)
    if name in ("dataclasses.dataclass", "typing.final"):
        if args and isinstance(args[0], Class):
            return args[0]
        return Native("passthrough", lambda a, k: a[0] if a else Unknown())
    if name in ("os.getenv", "os.environ.get"):
        return Unknown(frozenset({ENV}), True)
    if root.endswith("jwt") or root in ("jose", "authlib.jose"):
        return _jwt(interp, last, args, kwargs)
    if root.startswith("flask_login"):
        return _flask_login(interp, last, args)
    if root.startswith("flask_jwt_extended"):
        return _jwt_extended(interp, last, args, kwargs)
    if root.startswith("flask_httpauth"):
        return External("flask_httpauth.instance")
    if name.startswith("flask_httpauth.instance."):
        return _httpauth(interp, last, args, kwargs)
    if last == "compare_digest":
        return Const(False) if _absent(*args) else interp._fact("digest", *args)
    if name in ("sqlite3.connect", "psycopg2.connect", "pymysql.connect"):
        return External("sqlite3.Connection")
    if root == "sqlite3.Connection" or root.endswith((".Connection", ".session", ".Session")):
        return _database(interp, last, args, kwargs)
    if root.startswith("itsdangerous"):
        return External("itsdangerous.instance") if last[:1].isupper() else _unknown(args, kwargs)
    if name.startswith("itsdangerous.instance."):
        if last in ("loads", "unsign") and interp.request is not None:
            if not interp.request.known:
                raise Raise(Raised("jwt.InvalidTokenError"))
            return interp._new(Mapping(claims=True))
        return _unknown(args, kwargs)
    if root.startswith("flask_login.current_user"):
        return _unknown(args, kwargs)
    return _unknown(args, kwargs)


def _wraps(args: Args) -> Value:
    wrapped = args[0] if args else Unknown()

    def decorate(inner: Args, _k: Kwargs) -> Value:
        made = inner[0] if inner else Unknown()
        if isinstance(made, Function) and isinstance(wrapped, Function):
            made.origin, made.name = wrapped, wrapped.name
            made.attrs = {**wrapped.attrs, **made.attrs}  # functools copies __dict__
        return made

    return Native("wraps", decorate)


def _flask(interp: "Interpreter", name: str, args: Args, kwargs: Kwargs) -> Value:
    if name == "abort":
        status = args[0] if args else kwargs.get("code")
        code = status.value if isinstance(status, Const) else None
        if isinstance(status, Response):
            code = status.status
        raise Raise(Raised("HTTPException", code if isinstance(code, int) else None))
    if name in _HTTP_EXCEPTIONS:
        return Raised(name, _HTTP_EXCEPTIONS[name])
    if name == "HTTPException":
        return Raised(name)
    if name == "redirect":
        target = args[0] if args else kwargs.get("location", Unknown())
        text = _template(target)
        return Response(302, to_login=bool(_LOGIN_PAGE.search(text)))
    if name == "url_for":
        endpoint = _text_of(args[0]) if args else None
        return Const(f"/{endpoint}") if endpoint else Unknown()
    if name == "make_response":
        if len(args) > 1 and isinstance(args[1], Const) and isinstance(args[1].value, int):
            return Response(args[1].value)
        return interp.response_of(args[0]) if args else Response(200)
    if name == "Response":
        status = _arg(args, kwargs, 1, "status")
        if isinstance(status, Const):
            digits = str(status.value)[:3]
            return Response(int(digits) if digits.isdigit() else 200)
        return Response(200 if status is None else None)
    if name in ("jsonify", "send_file", "send_from_directory", "render_template",
                "render_template_string", "stream_with_context"):  # fmt: skip
        return Response(200)
    if name == "secure_filename":
        return _unknown(args, kwargs)
    return _unknown(args, kwargs)


def _jwt(interp: "Interpreter", name: str, args: Args, kwargs: Kwargs) -> Value:
    if name == "decode":
        key = _arg(args, kwargs, 1, "key")
        if key is not None:
            interp.signing_keys.append((key, *interp.here))
        return interp.token_decoded(kwargs, args[0] if args else Unknown())
    if name == "encode":
        key = _arg(args, kwargs, 1, "key")
        if key is not None:
            interp.signing_keys.append((key, *interp.here))
        return Unknown()
    if name in ("get_unverified_claims", "get_unverified_header"):
        return interp.token_decoded({"verify": Const(False)}, args[0] if args else Unknown())
    return _unknown(args, kwargs)


def _deny_anonymous(interp: "Interpreter") -> None:
    if interp.request is not None and not interp.request.known:
        raise Raise(Raised("Unauthorized", 401))


def _guarded(interp: "Interpreter", view: Value, admin: bool = False) -> Value:
    """``view`` behind a library's login check."""

    def call(a: Args, k: Kwargs) -> Value:
        _deny_anonymous(interp)
        if admin and interp.request is not None and interp.request.caller != "admin":
            raise Raise(Raised("Forbidden", 403))
        return interp.call(view, a, k)

    if isinstance(view, Function):
        wrapper = Function(view.node, view.module, view.scope, view.name, origin=view)
        wrapper.attrs = {**view.attrs, "__native__": Native("guard", call)}
        return Bound(External("guarded.call"), Seq("tuple", [view, Native("guard", call)]))
    return Native("guard", call)


def _flask_login(interp: "Interpreter", name: str, args: Args) -> Value:
    if name in ("login_required", "fresh_login_required") and args:
        return _guarded(interp, args[0])
    return Unknown()


def _jwt_extended(interp: "Interpreter", name: str, args: Args, kwargs: Kwargs) -> Value:
    optional = kwargs.get("optional")
    required = not (isinstance(optional, Const) and optional.value)
    if name == "jwt_required":
        return Native(
            "jwt_required", lambda a, k: _guarded(interp, a[0]) if required and a else a[0]
        )
    if name == "verify_jwt_in_request":
        if required:
            _deny_anonymous(interp)
        return Const(None)
    known = interp.request is not None and interp.request.known
    if name in ("get_jwt_identity", "get_current_user", "current_user"):
        return Unknown(frozenset({IDENTITY}), True) if known else Const(None, absent=True)
    if name in ("get_jwt", "get_jwt_claims"):
        return interp._new(Mapping(claims=known))
    return _unknown(args, kwargs)


def _httpauth(interp: "Interpreter", name: str, args: Args, kwargs: Kwargs) -> Value:
    if name == "login_required":
        role = _text_of(kwargs.get("role"))
        if args:
            return _guarded(interp, args[0])
        return Native("login_required", lambda a, k: _guarded(interp, a[0], admin=bool(role)))
    if name == "current_user":
        known = interp.request is not None and interp.request.known
        return Unknown(frozenset({IDENTITY}), True) if known else Const(None, absent=True)
    if name in ("verify_password", "verify_token", "get_user_roles", "error_handler") and args:
        return args[0]
    return _unknown(args, kwargs)


# --- the database -------------------------------------------------------------------


def _params(args: Args, kwargs: Kwargs) -> Args:
    out: Args = []
    for value in [*args[1:], *kwargs.values()]:
        if isinstance(value, Seq):
            out += value.items
        elif isinstance(value, Mapping):
            out += value.items.values()
        elif isinstance(value, Some):
            out.append(value.item)
        else:
            out.append(value)
    return out


def _database(interp: "Interpreter", name: str, args: Args, kwargs: Kwargs) -> Value:
    if name in ("execute", "executemany"):
        sql = args[0] if args else kwargs.get("sql", Unknown())
        params = _params(args, kwargs)
        text = _template(sql) if _texty(sql) else HOLE
        own = IDENTITY in _tags(sql, *params)
        file, line = interp.here
        query = Query(file, line, text, own)
        interp.queries.append(query)
        where_none = any(isinstance(p, Const) and p.value is None for p in params)
        empty = text.lstrip()[:6].upper() == "SELECT" and (where_none or _absent(*params))
        return interp._new(Cursor(select_columns(text), own, empty, _tags(sql, *params), query))
    if name in ("cursor", "connect", "begin", "__enter__"):
        return External("sqlite3.Connection")
    if name in ("fetchone", "fetchall", "fetchmany"):  # cursor.execute(...); cursor.fetchone()
        last = interp.queries[-1] if interp.queries else None
        cursor = interp._new(
            Cursor(
                select_columns(last.sql) if last else None, bool(last and last.own), False,
                query=last,
            )
        )  # fmt: skip
        return _cursor(interp, cursor, name, args)
    return Unknown()


def _cursor(interp: "Interpreter", cursor: Cursor, name: str, args: Args) -> Value:
    if name == "fetchone":
        if cursor.empty:
            return Const(None)
        found = interp.choose(("row", id(cursor)))
        if cursor.query is not None:
            cursor.query.found = found
        return interp._row(cursor) if found else Const(None)
    if name in ("fetchall", "fetchmany"):
        if cursor.empty:
            return interp._new(Seq("list"))
        return Some(interp._row(cursor), cursor.tags)
    if name in ("execute", "executemany"):
        return _database(interp, name, args, {})
    if name in ("rowcount", "lastrowid"):
        return Unknown(cursor.tags)
    return cursor


# --- methods ------------------------------------------------------------------------


def call_method(
    interp: "Interpreter", name: str, receiver: Value, args: Args, kwargs: Kwargs
) -> Value:
    kind, _, method = name.partition(".")
    if kind == "app":
        return _app_method(interp, receiver, method, args, kwargs)
    if kind == "str":
        return _str_method(interp, receiver, method, args)
    if kind == "mapping" and isinstance(receiver, Mapping):
        return _mapping_method(interp, receiver, method, args, kwargs)
    if kind == "seq":
        return _seq_method(interp, receiver, method, args)
    if kind == "cursor" and isinstance(receiver, Cursor):
        return _cursor(interp, receiver, method, args)
    if kind == "row" and isinstance(receiver, Row) and method == "get" and args:
        return interp.item(receiver, args[0])
    if kind == "guarded" and isinstance(receiver, Seq):
        return interp.call(receiver.items[1], args, kwargs)
    return _unknown([receiver, *args], kwargs)


def _str_method(interp: "Interpreter", receiver: Value, method: str, args: Args) -> Value:
    if isinstance(receiver, Cred):
        if method in ("startswith", "endswith"):
            return Const(True)
        if method in ("split", "partition", "rsplit", "rpartition"):
            middle: list[Value] = [Const(" ")] if "partition" in method else []
            return interp._new(Seq("list", [Const("Bearer"), *middle, Cred()]))
        if method in ("strip", "lstrip", "rstrip", "replace", "removeprefix", "lower", "encode",
                      "decode", "removesuffix"):  # fmt: skip
            return Cred()
        return Unknown(receiver.tags)
    if isinstance(receiver, Const) and method in _STR_METHODS:
        if method == "join" and args:
            return _join(receiver, args[0]) if isinstance(receiver.value, str) else Unknown()
        plain = [a.value for a in args if isinstance(a, Const)]
        if len(plain) == len(args):
            try:
                value: Any = getattr(receiver.value, method)(*plain)
            except Exception:  # noqa: BLE001  # the app's own error
                raise Raise(Raised("builtins.ValueError")) from None
            if isinstance(value, list | tuple):
                kind = type(value).__name__
                return interp._new(Seq(kind, [Const(v, receiver.absent) for v in value]))
            return Const(value, receiver.absent)
        if method == "format":
            return Text(_holes(receiver.value), _tags(*args))
        return Unknown(_tags(*args))
    if isinstance(receiver, Text):
        if method in ("startswith", "endswith") and args:
            return _text_edge(receiver.template, args[0], method == "startswith")
        if method in ("strip", "lower", "upper", "format", "replace"):
            return Text(receiver.template, receiver.tags | _tags(*args))
        return Unknown(receiver.tags)
    return Unknown(receiver.tags | _tags(*args))


def _text_edge(template: str, edge: Value, start: bool) -> Value:
    """``startswith``/``endswith`` on a string with unknown parts, when its known end decides."""
    known = template.split(HOLE)[0] if start else template.split(HOLE)[-1]
    options = edge.items if isinstance(edge, Seq) else [edge]
    open_ = False
    for option in options:
        want = _text_of(option)
        if (
            want is None
            or len(want) > len(known)
            and (want.startswith(known) if start else want.endswith(known))
        ):
            open_ = True
        elif known.startswith(want) if start else known.endswith(want):
            return Const(True)
    return Unknown() if open_ else Const(False)


def _holes(text: str) -> str:
    import re

    return re.sub(r"\{[^{}]*\}", HOLE, text)


def _join(separator: Const, items: Value) -> Value:
    if isinstance(items, Seq):
        if all(isinstance(i, Const) for i in items.items):
            return Const(separator.value.join(str(i.value) for i in items.items
                                              if isinstance(i, Const)))  # fmt: skip
        return Text(separator.value.join(_template(i) for i in items.items), _tags(*items.items))
    if isinstance(items, Some):
        return Text(_template(items.item), items.item.tags)
    return Text(HOLE, items.tags)


def _mapping_method(
    interp: "Interpreter", mapping: Mapping, method: str, args: Args, kwargs: Kwargs
) -> Value:
    if method in ("get", "pop", "setdefault") and args:
        default = args[1] if len(args) > 1 else kwargs.get("default", Const(None))
        found = interp._lookup(mapping, args[0], default)
        if method == "setdefault":
            interp._store(mapping, args[0], found)
        return found
    writable = interp._writable(mapping) or mapping.open  # app.config before the first request
    if method == "update" or method == "from_mapping":
        if interp.request is None or writable:
            for arg in args:
                if isinstance(arg, Mapping):
                    mapping.items |= arg.items
            mapping.items |= kwargs
        return Const(None)
    if method == "from_object" and args:
        source = args[0]
        if isinstance(source, Module):
            names = source.scope.names
        elif isinstance(source, Class):
            names = source.attrs
        elif (text := _text_of(source)) is not None:
            return _config_by_name(interp, mapping, text)
        else:
            mapping.open = True
            return Const(None)
        mapping.items |= {k: v for k, v in names.items() if k.isupper()}
        return Const(None)
    if method == "keys":
        return interp._new(Seq("list", [Const(k) for k in mapping.items]))
    if method == "values":
        return interp._new(Seq("list", list(mapping.items.values())))
    if method == "items":
        pairs = [interp._new(Seq("tuple", [Const(k), v])) for k, v in mapping.items.items()]
        return interp._new(Seq("list", list(pairs))) if not mapping.open else Some(Unknown())
    if method == "copy":
        return interp._new(Mapping(dict(mapping.items), mapping.open, mapping.claims))
    return Unknown()


def _config_by_name(interp: "Interpreter", mapping: Mapping, dotted: str) -> Value:
    """``app.config.from_object("config.Production")``."""
    module_name, _, attribute = dotted.rpartition(".")
    source: Value | None = interp.load(dotted)
    if source is None and module_name:
        module = interp.load(module_name)
        source = module.scope.names.get(attribute) if module else None
    if source is None:
        mapping.open = True
        return Const(None)
    return _mapping_method(interp, mapping, "from_object", [source], {})


def _seq_method(interp: "Interpreter", receiver: Value, method: str, args: Args) -> Value:
    if isinstance(receiver, Seq) and interp._writable(receiver):
        if method in ("append", "add") and args:
            receiver.items.append(args[0])
            return Const(None)
        if method in ("extend", "update") and args:
            receiver.items += interp._items(args[0]) or []
            return Const(None)
        if method == "insert" and len(args) > 1:
            receiver.items.insert(0, args[1])
            return Const(None)
        if method == "pop":
            return receiver.items.pop() if receiver.items else Unknown()
    if method in ("append", "add", "extend", "update", "remove", "discard", "clear", "sort"):
        return Const(None)
    return Unknown(receiver.tags)


# --- the app and blueprints ---------------------------------------------------------


def _methods_of(value: Value | None, default: set[str]) -> set[str]:
    if isinstance(value, Seq):
        names = {i.value.upper() for i in value.items if isinstance(i, Const)}
        return names or default
    return default


def _add_rule(
    owner: App | Blueprint, rule: Value | None, view: Value, methods: set[str], endpoint: str | None
) -> None:
    text = _template(rule) if rule is not None else HOLE
    if HOLE in text:
        text = text.replace(HOLE, "?")
    name = endpoint or (view.name if isinstance(view, Function) else None) or _view_name(view)
    owner.routes.append(
        Route(text, methods, name, view, owner if isinstance(owner, Blueprint) else None)
    )


def _view_name(view: Value) -> str:
    source = view_source(view)
    return source.name if source else "view"


def view_source(view: Value) -> Function | None:
    """The function a view comes from, behind decorators."""
    if isinstance(view, Function):
        return view.source()
    if isinstance(view, Bound) and isinstance(view.receiver, Seq):
        return view_source(view.receiver.items[0])
    if isinstance(view, Bound):
        return view_source(view.function)
    return None


def _register_error(owner: App | Blueprint, key: Value, handler: Value) -> None:
    owner.errors.append((key, handler))


def _app_method(
    interp: "Interpreter", owner: Value, method: str, args: Args, kwargs: Kwargs
) -> Value:
    if not isinstance(owner, App | Blueprint):
        return Unknown()
    if method == "route" or method in _VERBS:
        rule = _arg(args, kwargs, 0, "rule")
        default = {"GET"} if method == "route" else {method.upper()}
        methods = _methods_of(kwargs.get("methods"), default) if method == "route" else default
        endpoint = _text_of(kwargs.get("endpoint"))

        def decorate(a: Args, _k: Kwargs) -> Value:
            _add_rule(owner, rule, a[0], methods, endpoint)
            return a[0]

        return Native("route", decorate)
    if method == "add_url_rule":
        view = _arg(args, kwargs, 2, "view_func")
        if view is not None:
            default = {"GET"}
            if isinstance(view, Function) and "methods" in view.attrs:
                default = _methods_of(view.attrs["methods"], default)
            if isinstance(view, Native) and view.name.startswith("view:"):
                default = set(view.name[5:].split(","))
            endpoint = _text_of(_arg(args, kwargs, 1, "endpoint"))
            methods = _methods_of(kwargs.get("methods"), default)
            _add_rule(owner, _arg(args, kwargs, 0, "rule"), view, methods, endpoint)
        return Const(None)
    if method == "before_request" and args:
        owner.before.append(args[0])
        return args[0]
    if method == "before_app_request" and args and isinstance(owner, Blueprint):
        owner.before_app.append(args[0])
        return args[0]
    if method == "register_blueprint" and args and isinstance(args[0], Blueprint):
        given = kwargs.get("url_prefix")
        prefix = _text_of(given) if given is not None else None
        (owner.blueprints if isinstance(owner, App) else owner.children).append((args[0], prefix))
        return Const(None)
    if method in ("errorhandler", "app_errorhandler") and args:
        key = args[0]

        def handle(a: Args, _k: Kwargs) -> Value:
            _register_error(owner, key, a[0])
            return a[0]

        return Native("errorhandler", handle)
    if method == "register_error_handler" and len(args) > 1:
        _register_error(owner, args[0], args[1])
        return Const(None)
    if method == "run" and isinstance(owner, App):
        owner.run_debug = kwargs.get("debug")
        return Const(None)
    if method in ("after_request", "teardown_request", "teardown_appcontext", "context_processor",
                  "before_first_request", "cli", "shell_context_processor") and args:  # fmt: skip
        return args[0]
    return Unknown()


def as_view(interp: "Interpreter", cls: Class) -> Value:
    """``UserView.as_view("users")`` of a ``MethodView``."""
    verbs = [v.upper() for v in _VERBS if cls.find(v) is not None]

    def dispatch(_a: Args, k: Kwargs) -> Value:
        instance = interp._new(Instance(cls))
        method = cls.find((interp.request.method if interp.request else "GET").lower())
        return interp.call(method, [instance], k) if method is not None else Response(405)

    view: Value = Native("view:" + ",".join(verbs or ["GET"]), dispatch)
    decorators = cls.find("decorators")
    for decorator in decorators.items if isinstance(decorators, Seq) else []:
        wrapped = interp.call(decorator, [view], {})
        if isinstance(wrapped, Function):
            wrapped.attrs["methods"] = interp._new(Seq("list", [Const(v) for v in verbs]))
        view = wrapped
    return view


# --- builtins -----------------------------------------------------------------------


def _builtin(interp: "Interpreter", name: str, args: Args, kwargs: Kwargs) -> Value:
    first = interp._resolve(args[0]) if args else Const(None)
    if name == "bool":
        if isinstance(first, Role):
            return first
        return Const(interp.truth(first))
    if name in ("int", "str", "float"):
        if isinstance(first, Const):
            if first.absent and first.value is None:
                raise Raise(Raised("builtins.TypeError"))
            try:
                return Const({"int": int, "str": str, "float": float}[name](first.value),
                             first.absent)  # fmt: skip
            except (TypeError, ValueError):
                raise Raise(Raised("builtins.ValueError")) from None
        if isinstance(first, Cred | Role):
            return first
        return Unknown(first.tags, truthy=first.truthy if isinstance(first, Unknown) else None)
    if name == "len":
        if isinstance(first, Seq):
            return Const(len(first.items))
        if isinstance(first, Const) and isinstance(first.value, str | bytes):
            return Const(len(first.value))
        return Unknown(first.tags)
    if name in ("getattr", "hasattr") and len(args) > 1:
        return _getattr(interp, first, args, name)
    if name == "setattr" and len(args) > 2:
        if (key := _text_of(args[1])) is not None:
            interp.set_attribute(args[0], key, args[2])
        return Const(None)
    if name == "isinstance" and len(args) > 1:
        return _isinstance(interp, first, args[1])
    if name in ("list", "tuple", "set", "sorted", "frozenset", "reversed"):
        items = interp._items(first) if args else []
        if items is None:
            return first if isinstance(first, Some) else Some(interp._element(first), first.tags)
        return interp._new(Seq("set" if "set" in name else "list", items))
    if name == "dict":
        made = interp._new(Mapping(dict(kwargs), open=bool(args)))
        if isinstance(first, Mapping):
            made.items = {**first.items, **kwargs}
            made.open, made.claims = first.open, first.claims
        elif isinstance(first, Row):
            return first
        return made
    if name in ("any", "all") and args:
        items = interp._items(first)
        if items is None:
            return interp._fact(name, first)
        truths = (interp.truth(i) for i in items)
        return Const(any(truths) if name == "any" else all(truths))
    if name == "callable":
        return Const(isinstance(first, Function | Native | Bound | Class | External))
    if name in ("staticmethod", "classmethod", "property"):
        if isinstance(first, Function) and name == "property":
            first.attrs["property"] = Const(True)
        return first
    if name == "super":
        return Unknown()
    if name in ("enumerate", "zip", "range", "map", "filter"):
        if name == "enumerate" and (items := interp._items(first)) is not None:
            pairs = [interp._new(Seq("tuple", [Const(i), v])) for i, v in enumerate(items)]
            return interp._new(Seq("list", list(pairs)))
        return Some(Unknown(_tags(*args)), _tags(*args))
    if name == "open":
        return Unknown(truthy=True)
    if name == "print":
        return Const(None)
    if name.endswith(("Error", "Exception", "Exit", "Interrupt")):
        return Raised(f"builtins.{name}")
    return _unknown(args, kwargs)


def _getattr(interp: "Interpreter", value: Value, args: Args, name: str) -> Value:
    key = _text_of(args[1])
    default = args[2] if len(args) > 2 else None
    if key is None:
        return Unknown(value.tags)
    if isinstance(value, Mapping) and interp.request and value is interp.request.g:
        present = key in value.items
        if name == "hasattr":
            return Const(present)
        if not present:
            if default is None:
                raise Raise(Raised("builtins.AttributeError"))
            return default
        return value.items[key]
    known: Value | None = None
    if isinstance(value, Function):
        known = value.attrs.get(key) or (value.source().attrs.get(key) if value.origin else None)
    elif isinstance(value, Instance):
        known = value.attrs.get(key) or value.cls.find(key)
    elif isinstance(value, Class):
        known = value.find(key)
    elif isinstance(value, Bound) and isinstance(value.receiver, Seq):  # a library-guarded view
        source = view_source(value)
        known = source.attrs.get(key) if source else None
    else:
        if name == "hasattr":
            return interp._fact("hasattr", value, Const(key))
        return interp.attribute(value, key)
    if name == "hasattr":
        return Const(known is not None)
    if known is None:
        return default if default is not None else Unknown()
    return known


def _isinstance(interp: "Interpreter", value: Value, cls: Value) -> Value:
    classes = cls.items if isinstance(cls, Seq) else [cls]
    names = {c.name.rsplit(".", 1)[-1] for c in classes if isinstance(c, External)}
    if isinstance(value, Const):
        kinds = {t.__name__ for t in type(value.value).__mro__}
        return Const(bool(names & kinds)) if names else Const(False)
    if isinstance(value, Cred | Text):
        return Const("str" in names)
    if isinstance(value, Seq):
        return Const(value.kind in names)
    if isinstance(value, Mapping):
        return Const("dict" in names)
    if isinstance(value, Instance):
        from sdguard.ledger.interp import _subclass

        return Const(any(isinstance(c, Class) and _subclass(value.cls, c) for c in classes))
    return interp._fact("isinstance", value, Const(",".join(sorted(names))))


__all__ = ["as_view", "call_external", "call_method", "role_named", "view_source", "_CREDENTIAL"]
