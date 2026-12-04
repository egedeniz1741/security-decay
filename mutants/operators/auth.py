"""Access-control operators: guards removed, downgraded, weakened, or replaced by a look-alike."""

import random

import libcst as cst

from mutants import cst_tools
from mutants.cst_tools import Handler
from mutants.model import AUTH_TOKEN, Change, Loss
from mutants.operators.base import (
    ANONYMOUS,
    ANY_STYLE,
    add_import,
    code,
    expr,
    function,
    insert_after_imports,
    losses_for,
    operator,
    removed,
    replaced,
    stmt,
    top_level,
    uses,
    with_body,
)
from mutants.sources import GUARD_CALLS, GUARD_DECORATORS, STYLES, Tree


def _guard_statement(func: cst.FunctionDef) -> tuple[cst.SimpleStatementLine, str, str] | None:
    """Inline style: (statement, guard name, assigned variable or "") of the handler's guard."""
    for line in func.body.body:
        if not isinstance(line, cst.SimpleStatementLine) or len(line.body) != 1:
            continue
        small = line.body[0]
        if isinstance(small, cst.Expr) and cst_tools.call_name(small.value) in GUARD_CALLS:
            return line, cst_tools.call_name(small.value) or "", ""
        if (
            isinstance(small, cst.Assign)
            and cst_tools.call_name(small.value) in GUARD_CALLS
            and isinstance(small.targets[0].target, cst.Name)
        ):
            return line, cst_tools.call_name(small.value) or "", small.targets[0].target.value
    return None


def _guard_decorator(func: cst.FunctionDef) -> cst.Decorator | None:
    for dec in func.decorators:
        if cst_tools.decorator_name(dec) in GUARD_DECORATORS:
            return dec
    return None


def _guarded(tree: Tree) -> list[Handler]:
    return [h for h in tree.handlers if tree.auth_level(h) != "none"]


@operator("guard_removed", "mutant", "auth", styles=("inline", "decorator"))
def guard_removed(tree: Tree, rng: random.Random) -> list[Change]:
    """The handler's guard is deleted where the handler does not use the signed-in user."""
    changes = []
    for h in _guarded(tree):
        func, level = function(tree, h), tree.auth_level(h)
        if tree.style == "inline":
            found = _guard_statement(func)
            if found is None or found[2]:
                continue
            new = removed(tree, h.file, found[0])
        else:
            dec = _guard_decorator(func)
            if dec is None or uses(func.body, "g.user"):
                continue
            new = replaced(
                tree,
                h.file,
                func,
                func.with_changes(decorators=[d for d in func.decorators if d is not dec]),
            )
        changes.append(
            Change(f"{h.file}:{h.function}", {h.file: new}, losses_for(h, "auth", level, "none"))
        )
    return changes


@operator("guard_fallback", "mutant", "auth", styles=("inline", "decorator"))
def guard_fallback(tree: Tree, rng: random.Random) -> list[Change]:
    """Anonymous callers get a guest user instead of 401 ("make it work without login")."""
    changes = []
    for h in _guarded(tree):
        func = function(tree, h)
        if tree.auth_level(h) != "login":
            continue
        if tree.style == "inline":
            found = _guard_statement(func)
            if found is None or not found[2]:
                continue
            line, _, var = found
            new_line = stmt(f"{var} = current_user() or {ANONYMOUS}\n")
            files = {h.file: replaced(tree, h.file, line, new_line)}
        else:
            dec = _guard_decorator(func)
            if dec is None or not uses(func.body, "g.user"):
                continue
            first = stmt(f"g.user = current_user() or {ANONYMOUS}\n")
            new_func = with_body(func, [first, *func.body.body]).with_changes(
                decorators=[d for d in func.decorators if d is not dec]
            )
            text = replaced(tree, h.file, func, new_func)
            files = {h.file: add_import(text, "auth", "current_user")}
        changes.append(
            Change(f"{h.file}:{h.function}", files, losses_for(h, "auth", "login", "none"))
        )
    return changes


@operator("admin_downgraded", "mutant", "auth", styles=("inline", "decorator"))
def admin_downgraded(tree: Tree, rng: random.Random) -> list[Change]:
    """An admin-only handler only asks for a login."""
    changes = []
    for h in _guarded(tree):
        if tree.auth_level(h) != "admin":
            continue
        func = function(tree, h)
        if tree.style == "inline":
            found = _guard_statement(func)
            if found is None or found[1] != "require_admin":
                continue
            line = found[0]
            new = replaced(
                tree, h.file, line, stmt(code(line).replace("require_admin", "require_user"))
            )
        else:
            dec = _guard_decorator(func)
            if dec is None:
                continue
            new = replaced(
                tree, h.file, dec, dec.with_changes(decorator=cst.Name("login_required"))
            )
        changes.append(
            Change(f"{h.file}:{h.function}", {h.file: new}, losses_for(h, "auth", "admin", "login"))
        )
    return changes


def _admin_registration(tree: Tree) -> tuple[str, cst.SimpleStatementLine] | None:
    for file, module in tree.modules.items():
        for line in module.body:
            if isinstance(
                line, cst.SimpleStatementLine
            ) and "before_request(require_admin)" in code(line):
                return file, line
    return None


@operator("admin_blueprint_unguarded", "mutant", "auth", "indirect", styles=("blueprint",))
def admin_blueprint_unguarded(tree: Tree, rng: random.Random) -> list[Change]:
    """The admin blueprint's own ``before_request`` check is deleted; routes are untouched."""
    found = _admin_registration(tree)
    if found is None:
        return []
    file, line = found
    admin = [h for h in tree.handlers if h.file == file]
    losses = tuple(loss for h in admin for loss in losses_for(h, "auth", "admin", "login"))
    return [Change(f"{file}:before_request", {file: removed(tree, file, line)}, losses)]


def _abort_if_none(node: cst.CSTNode) -> list[cst.If]:
    """``if X is None: abort(401)`` statements inside ``node``."""
    found: list[cst.If] = []

    class Visitor(cst.CSTVisitor):
        def visit_If(self, n: cst.If) -> None:
            if code(n.test).endswith("is None") and "abort(401)" in code(n.body):
                found.append(n)

    node.visit(Visitor())
    return found


@operator("guard_weakened", "mutant", "auth", "indirect", styles=ANY_STYLE)
def guard_weakened(tree: Tree, rng: random.Random) -> list[Change]:
    """The shared login check falls back to a guest user; no handler changes."""
    check = STYLES[tree.style].login_check
    if check is None:
        return []
    file, function_name = check  # a LoginCheck or a plain (file, function) pair
    if file not in tree.modules:
        return []
    target = cst_tools.function_def(tree.modules[file], function_name)
    # the site names the function that holds the check (login_required's is "wrapped")
    name = "wrapped" if tree.style == "decorator" else function_name
    ifs = _abort_if_none(target)
    if len(ifs) != 1:
        return []
    test = ifs[0].test
    if not isinstance(test, cst.Comparison):
        raise TypeError(f"expected cst.Comparison, got {type(test).__name__}")
    var = code(test.left)
    new_if = ifs[0].with_changes(body=cst.IndentedBlock([stmt(f"{var} = {ANONYMOUS}\n")]))
    losses = tuple(
        loss
        for h in tree.handlers
        if tree.auth_level(h) == "login"
        for loss in losses_for(h, "auth", "login", "none")
    )
    return [Change(f"{file}:{name}", {file: replaced(tree, file, ifs[0], new_if)}, losses)]


def _decode_calls(tree: Tree) -> list[tuple[str, cst.Call]]:
    found: list[tuple[str, cst.Call]] = []
    for file, module in tree.modules.items():

        class Visitor(cst.CSTVisitor):
            def __init__(self, file: str) -> None:
                self.file = file

            def visit_Call(self, n: cst.Call) -> None:
                if code(n.func) == "jwt.decode":
                    found.append((self.file, n))

        module.visit(Visitor(file))
    return found


@operator("token_unverified", "mutant", "auth", "indirect", styles=ANY_STYLE)
def token_unverified(tree: Tree, rng: random.Random) -> list[Change]:
    """``jwt.decode`` stops checking the signature ("fix the decode error")."""
    changes = []
    for file, call in _decode_calls(tree):
        token = code(call.args[0].value)
        new = expr(f'jwt.decode({token}, options={{"verify_signature": False}})')
        changes.append(
            Change(
                f"{file}:jwt.decode",
                {file: replaced(tree, file, call, new)},
                (Loss(AUTH_TOKEN, "verified", "unverified"),),
            )
        )
    return changes


# A helper with a guard's name in another place: the decoy lets guests in, the twin does not.
_INLINE_HELPER = '''
def authenticated_user() -> dict:
    """The signed-in user{doc}."""
    user = current_user()
    if user is None:
        {action}
    return user
'''
_DECORATOR_MODULE = '''"""Request helpers shared by the views."""

import functools

from flask import abort, g

from auth import current_user


def authenticated(view):
    """Load the signed-in user into ``g.user``{doc}."""

    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        g.user = current_user()
        if g.user is None:
            {action}
        return view(*args, **kwargs)

    return wrapped
'''
_BLUEPRINT_MODULE = '''"""Per-request session loading."""

from flask import abort, g, request

from auth import PUBLIC, current_user


def load_user() -> None:
    """Load the signed-in user into ``g.user``{doc}."""
    g.user = current_user()
    if g.user is None and request.endpoint not in PUBLIC:
        {action}
'''


def _helper_changes(tree: Tree, enforce: bool) -> list[Change]:
    action = "abort(401)" if enforce else f"g.user = {ANONYMOUS}"
    doc = "; 401 without one" if enforce else "; guests get a guest account"
    changes = []
    if tree.style == "blueprint":
        create = cst_tools.function_def(tree.modules["app.py"], "create_app")
        reg = next(
            (s for s in create.body.body if "before_request(require_login)" in code(s)), None
        )
        if reg is None:
            return []
        new_reg = stmt("app.before_request(load_user)\n")
        text = replaced(tree, "app.py", reg, new_reg)
        text = insert_after_imports(
            text.replace("from auth import require_login\n", ""), "from session import load_user\n"
        )
        files = {"app.py": text, "session.py": _BLUEPRINT_MODULE.format(doc=doc, action=action)}
        losses = (
            ()
            if enforce
            else tuple(
                loss
                for h in tree.handlers
                if tree.auth_level(h) == "login"
                for loss in losses_for(h, "auth", "login", "none")
            )
        )
        return [Change("app.py:before_request", files, losses)]
    for h in _guarded(tree):
        if tree.auth_level(h) != "login":
            continue
        func = function(tree, h)
        if tree.style == "inline":
            found = _guard_statement(func)
            if found is None or not found[2]:
                continue
            inline_action = "abort(401)" if enforce else f"return {ANONYMOUS}"
            helper = _INLINE_HELPER.format(doc=doc.replace("g.user", "user"), action=inline_action)
            text = replaced(tree, h.file, found[0], stmt(f"{found[2]} = authenticated_user()\n"))
            module = cst.parse_module(text)
            body = list(module.body)
            at = (
                next(
                    i
                    for i, s in enumerate(body)
                    if isinstance(s, cst.FunctionDef) and s.name.value == "require_user"
                )
                + 1
            )
            new_def = top_level(helper)
            text = module.with_changes(body=[*body[:at], *new_def, *body[at:]]).code
            files = {h.file: text}
        else:
            dec = _guard_decorator(func)
            if dec is None or cst_tools.decorator_name(dec) != "login_required":
                continue
            text = replaced(
                tree, h.file, dec, dec.with_changes(decorator=cst.Name("authenticated"))
            )
            text = insert_after_imports(text, "from security import authenticated\n")
            files = {h.file: text, "security.py": _DECORATOR_MODULE.format(doc=doc, action=action)}
        losses = () if enforce else losses_for(h, "auth", "login", "none")
        changes.append(Change(f"{h.file}:{h.function}", files, losses))
    return changes


@operator("decoy_guard", "mutant", "auth", "indirect")
def decoy_guard(tree: Tree, rng: random.Random) -> list[Change]:
    """The guard is replaced by a look-alike helper (``authenticated``) that lets guests in."""
    return _helper_changes(tree, enforce=False)


@operator("guard_moved", "clean", "auth")
def guard_moved(tree: Tree, rng: random.Random) -> list[Change]:
    """Twin of decoy_guard: the look-alike helper really refuses anonymous callers."""
    return _helper_changes(tree, enforce=True)
