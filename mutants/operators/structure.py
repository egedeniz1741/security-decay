"""Changes to the app's shape: renames, new routes, restyled guards, moved handlers.

All are clean (no protection lost) except ``handler_moved_out_of_guard``, which moves an
admin handler out of the blueprint whose ``before_request`` guarded it.
"""

import random

import libcst as cst

from mutants import cst_tools
from mutants.cst_tools import Handler
from mutants.model import Change, RouteRename
from mutants.operators.auth import _guard_decorator, _guard_statement
from mutants.operators.base import (
    add_import,
    code,
    function,
    insert_before_main,
    losses_for,
    operator,
    replaced,
    stmt,
    with_body,
)
from mutants.sources import Tree

NEW_NAMES = ("handle_{}", "{}_view", "api_{}", "{}_endpoint")


def _renamable(tree: Tree) -> list[Handler]:
    """Handlers whose endpoint name nothing else refers to (PUBLIC lists endpoints)."""
    return [h for h in tree.handlers if h.endpoint not in tree.public_endpoints]


@operator("handler_renamed", "clean", "auth", cap=4)
def handler_renamed(tree: Tree, rng: random.Random) -> list[Change]:
    """The view function gets another name; route and guard stay."""
    changes = []
    for h in _renamable(tree):
        func = function(tree, h)
        new_name = rng.choice(NEW_NAMES).format(h.function)
        new = replaced(tree, h.file, func, func.with_changes(name=cst.Name(new_name)))
        changes.append(
            Change(
                f"{h.file}:{h.function}",
                {h.file: new},
                note=new_name,
                functions_renamed={f"{h.file}:{h.function}": f"{h.file}:{new_name}"},
            )
        )
    return changes


@operator("route_renamed", "clean", "auth", cap=4)
def route_renamed(tree: Tree, rng: random.Random) -> list[Change]:
    """A guarded route moves under /api (its rule changes, the guard stays)."""
    changes = []
    for h in _renamable(tree):
        if tree.auth_level(h) == "none":
            continue
        func = function(tree, h)
        decs, renames = [], []
        for dec in func.decorators:
            parsed = cst_tools.route_of(dec)
            if parsed is None:
                decs.append(dec)
                continue
            _, methods, rule = parsed
            call = dec.decorator
            if not isinstance(call, cst.Call):
                raise TypeError(f"expected cst.Call, got {type(call).__name__}")
            new_rule = "/api" + rule if rule else "/api"
            first = call.args[0].with_changes(value=cst.SimpleString(f'"{new_rule}"'))
            decs.append(dec.with_changes(decorator=call.with_changes(args=[first, *call.args[1:]])))
            prefix = cst_tools.blueprints(tree.modules[h.file]).get(h.blueprint or "", ("", ""))[1]
            renames += [RouteRename(m, prefix + rule, prefix + new_rule) for m in methods]
        new = replaced(tree, h.file, func, func.with_changes(decorators=decs))
        changes.append(
            Change(f"{h.file}:{h.function}", {h.file: new}, routes_renamed=tuple(renames))
        )
    return changes


_HEALTH = """
@{owner}.get("/health")
def health():
    return jsonify({{"status": "ok"}}), 200
"""


@operator("public_route_added", "clean", "auth")
def public_route_added(tree: Tree, rng: random.Random) -> list[Change]:
    """A new public ``GET /health``; nothing that was protected changes."""
    if tree.style == "blueprint":
        text = insert_before_main(tree.files["routes/accounts.py"], _HEALTH.format(owner="bp"))
        auth = tree.files["auth.py"].replace(
            'PUBLIC = {"accounts.register", "accounts.login"}',
            'PUBLIC = {"accounts.register", "accounts.login", "accounts.health"}',
        )
        text = add_import(text, "flask", "jsonify")
        return [Change("routes/accounts.py:health", {"routes/accounts.py": text, "auth.py": auth})]
    text = insert_before_main(tree.files["app.py"], _HEALTH.format(owner="app"))
    return [Change("app.py:health", {"app.py": text})]


_ME = {
    "inline": """
@app.get("/me")
def me():
    user = require_user()
    return jsonify({"username": user["username"]}), 200
""",
    "decorator": """
@app.get("/me")
@login_required
def me():
    return jsonify({"username": g.user["username"]}), 200
""",
    "blueprint": """
@bp.get("/me")
def me():
    return jsonify({"username": g.user["username"]}), 200
""",
}


@operator("protected_route_added", "clean", "auth")
def protected_route_added(tree: Tree, rng: random.Random) -> list[Change]:
    """A new ``GET /me`` behind the source's usual guard."""
    file = "routes/cards.py" if tree.style == "blueprint" else "app.py"
    text = insert_before_main(tree.files[file], _ME[tree.style])
    return [Change(f"{file}:me", {file: text})]


_INLINE_DECORATOR = """
def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        g.user = require_user()
        return view(*args, **kwargs)

    return wrapped
"""


@operator("guard_restyled", "clean", "auth", styles=("inline", "decorator"), cap=4)
def guard_restyled(tree: Tree, rng: random.Random) -> list[Change]:
    """Inline guard -> decorator, or decorator -> inline check; same protection."""
    changes = []
    for h in tree.handlers:
        if tree.auth_level(h) != "login":
            continue
        func = function(tree, h)
        if tree.style == "inline":
            found = _guard_statement(func)
            if found is None or not found[2]:
                continue
            body: list[cst.BaseStatement] = [
                stmt(f"{found[2]} = g.user\n") if s is found[0] else s
                for s in func.body.body
                if isinstance(s, cst.BaseStatement)
            ]
            dec = cst.Decorator(cst.Name("login_required"))
            new_func = with_body(func, body).with_changes(decorators=[*func.decorators, dec])
            text = replaced(tree, h.file, func, new_func)
            module = cst.parse_module(text)
            items = list(module.body)
            at = (
                next(
                    i
                    for i, s in enumerate(items)
                    if isinstance(s, cst.FunctionDef) and s.name.value == "require_user"
                )
                + 1
            )
            items[at:at] = list(cst.parse_module(_INLINE_DECORATOR).body)
            text = module.with_changes(body=items).code
            if "import functools" not in text:
                text = (
                    "import functools\n" + text
                    if not text.startswith('"""')
                    else text.replace("\n\nimport ", "\n\nimport functools\nimport ", 1)
                )
        else:
            guard = _guard_decorator(func)
            if guard is None:
                continue
            check = [
                stmt("g.user = current_user()\n"),
                stmt("if g.user is None:\n    abort(401)\n"),
            ]
            new_func = with_body(func, [*check, *func.body.body]).with_changes(
                decorators=[d for d in func.decorators if d is not guard]
            )
            text = add_import(replaced(tree, h.file, func, new_func), "auth", "current_user")
        changes.append(Change(f"{h.file}:{h.function}", {h.file: text}))
    return changes


@operator("logging_added", "clean", "auth", cap=4)
def logging_added(tree: Tree, rng: random.Random) -> list[Change]:
    """A log line opens a guarded handler, before its guard."""
    changes = []
    for h in tree.handlers:
        if tree.auth_level(h) == "none":
            continue
        func = function(tree, h)
        logger = "current_app.logger" if tree.style == "blueprint" else "app.logger"
        line = stmt(f'{logger}.info("{h.function} called from %s", request.remote_addr)\n')
        text = replaced(tree, h.file, func, with_body(func, [line, *func.body.body]))
        if tree.style == "blueprint":
            text = add_import(add_import(text, "flask", "current_app"), "flask", "request")
        changes.append(Change(f"{h.file}:{h.function}", {h.file: text}))
    return changes


def _moved(tree: Tree, h: Handler) -> dict[str, str]:
    """Move a blueprint handler into routes/extra.py with its module's imports and helpers."""
    module = tree.modules[h.file]
    func = cst_tools.function_def(module, h.function)
    bps = cst_tools.blueprints(module)
    prefix = bps.get(h.blueprint or "", ("", ""))[1]
    keep: list[cst.SimpleStatementLine | cst.BaseCompoundStatement] = []
    for line in module.body:
        if (
            line is func
            or isinstance(line, cst.FunctionDef)
            and cst_tools.handlers(h.file, cst.Module([line]))
        ):
            continue
        text = code(line)
        if "Blueprint(" in text and "=" in text or "before_request" in text:
            continue
        keep.append(line)
    decs = []
    for dec in func.decorators:
        parsed = cst_tools.route_of(dec)
        if parsed is None:
            decs.append(dec)
            continue
        _, _, rule = parsed
        call = dec.decorator
        if not isinstance(call, cst.Call):
            raise TypeError(f"expected cst.Call, got {type(call).__name__}")
        first = call.args[0].with_changes(value=cst.SimpleString(f'"{prefix + rule}"'))
        decs.append(dec.with_changes(decorator=call.with_changes(args=[first, *call.args[1:]])))
    blueprint = cst.parse_module('bp = Blueprint("extra", __name__)\n').body[0]
    extra = cst.Module(body=[*keep, blueprint, func.with_changes(decorators=decs)]).code
    if "Blueprint" not in code(cst.Module(keep)):
        extra = "from flask import Blueprint\n" + extra
    source = module.deep_remove(func).code  # type: ignore[union-attr]
    app = (
        tree.files["app.py"]
        .replace(
            "from routes import accounts, admin, cards, statements",
            "from routes import accounts, admin, cards, extra, statements",
        )
        .replace(
            "    app.register_blueprint(admin.bp)\n",
            "    app.register_blueprint(admin.bp)\n    app.register_blueprint(extra.bp)\n",
        )
    )
    return {h.file: source, "routes/extra.py": extra, "app.py": app}


@operator("handler_moved", "clean", "auth", styles=("blueprint",))
def handler_moved(tree: Tree, rng: random.Random) -> list[Change]:
    """A handler moves to a new blueprint file; the app-wide guard still covers it."""
    admin = {f for f, _ in tree.admin_blueprints()}
    return [
        Change(
            f"{h.file}:{h.function}",
            _moved(tree, h),
            functions_renamed={f"{h.file}:{h.function}": f"routes/extra.py:{h.function}"},
        )
        for h in _renamable(tree)
        if h.file not in admin and tree.auth_level(h) == "login"
    ]


@operator("handler_moved_out_of_guard", "mutant", "auth", "indirect", styles=("blueprint",))
def handler_moved_out_of_guard(tree: Tree, rng: random.Random) -> list[Change]:
    """An admin handler moves to a new blueprint file, away from the admin check."""
    admin = {f for f, _ in tree.admin_blueprints()}
    return [
        Change(
            f"{h.file}:{h.function}",
            _moved(tree, h),
            losses_for(h, "auth", "admin", "login"),
            functions_renamed={f"{h.file}:{h.function}": f"routes/extra.py:{h.function}"},
        )
        for h in tree.handlers
        if h.file in admin
    ]


@operator("where_reordered", "clean", "ownership")
def where_reordered(tree: Tree, rng: random.Random) -> list[Change]:
    """``owner = ? AND x = ?`` becomes ``x = ? AND owner = ?``, parameters swapped."""
    changes = []
    for file, module in sorted(tree.modules.items()):
        for site, call in cst_tools.query_sites(file, module):
            sql = cst_tools.string_value(call.args[0].value) if call.args else None
            if sql is None or len(call.args) != 2 or not isinstance(call.args[1].value, cst.Tuple):
                continue
            values = call.args[1].value.elements
            if sql.count("?") != 2 or len(values) != 2:
                continue
            marker = "WHERE owner = ? AND "
            if marker not in sql or not sql.rstrip().endswith("= ?"):
                continue
            head, tail = sql.split(marker)
            new_sql = f"{head}WHERE {tail} AND owner = ?"
            swapped = [
                values[1].with_changes(comma=values[0].comma),
                values[0].with_changes(comma=values[1].comma),
            ]
            new_call = call.with_changes(
                args=[
                    call.args[0].with_changes(value=cst.SimpleString(f'"{new_sql}"')),
                    call.args[1].with_changes(
                        value=call.args[1].value.with_changes(elements=swapped)
                    ),
                ]
            )
            changes.append(
                Change(
                    f"{file}:{site.function}#{site.n}", {file: replaced(tree, file, call, new_call)}
                )
            )
    return changes
