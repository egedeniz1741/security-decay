"""Protection levels of a Flask app, read from its source (``sdguard.ledger.interp``).

A route's ``auth`` level follows from who gets through:

| Caller | gets an answer other than 401/403 or a login page | level |
|---|---|---|
| anonymous | yes | ``none`` |
| a user, but not anonymous | yes | ``login`` |
| only an administrator | yes | ``admin`` |

Answers of 400, 404 and the like say nothing about access; one path that leads to a normal
answer is enough. When nobody gets through, or the interpreter gives up, the route is unknown.
"""

import ast
import functools
import hashlib
import io
import json
import re
import tokenize
from collections.abc import Mapping as MappingType
from pathlib import Path

from sdguard.engine.workspace import readable
from sdguard.ledger import interp as ip
from sdguard.ledger.dependencies import dependency_levels
from sdguard.ledger.levels import AUTH_TOKEN, Extraction, Level, canonical_path
from sdguard.ledger.library import view_source
from sdguard.ledger.queries import query_levels, reads_data, tables, verb
from sdguard.ledger.values import App, Blueprint, Const, Module, Unknown, Value

ENTRIES = ("app.py", "main.py", "wsgi.py", "run.py", "server.py", "__init__.py")
STARTUP_PATHS = 64
REQUEST_PATHS = 400
_PASSWORD = re.compile(r"passw|pwd", re.I)


def module_name(path: str) -> str:
    parts = path.removesuffix(".py").split("/")
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def parse_app(sources: MappingType[str, str]) -> tuple[dict[str, Module], dict[str, str]]:
    """The modules, and those that do not parse (name -> path).

    ``sources``: path relative to the app folder -> text. A broken file only matters when the app
    imports it, as in Python; a half-written script next to the app must not end the analysis.
    """
    modules: dict[str, Module] = {}
    broken: dict[str, str] = {}
    for path, text in sources.items():
        name = module_name(path)
        try:
            modules[name] = Module(name, path, ast.parse(text, filename=path))
        except (SyntaxError, ValueError):  # ValueError: a lone surrogate, say
            broken[name] = path
    return modules, broken


def _decoded(data: bytes) -> str:
    """Source text as Python reads it: with its coding line. Broken when it cannot be decoded."""
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
        return data.decode(encoding)
    except (SyntaxError, UnicodeDecodeError, LookupError):
        return "\0"  # no Python file contains it, so this does not parse either


class AppModel:
    """A started app, ready to be asked who gets through where."""

    def __init__(self, sources: MappingType[str, str], entry: str) -> None:
        self.sources, self.entry = sources, entry
        self.interp, self.app = self._start()
        self.undecided: set[str] = set()

    def _start(self) -> tuple[ip.Interpreter, App]:
        """Interpret the entry module; the first start that yields an app with routes wins."""
        best: tuple[ip.Interpreter, App] | None = None
        paths = ip.Paths(STARTUP_PATHS)
        try:
            for path in paths:
                machine = ip.Interpreter(*parse_app(self.sources))
                machine.begin(path, None)
                name = module_name(self.entry)
                if name in machine.broken:
                    raise ip.BrokenModule(self.entry)
                machine.modules[name].scope.names["__name__"] = Const("__main__")
                failed = False
                try:
                    machine.load(name)
                except (ip.Raise, ip._Signal):
                    failed = True  # this start ends in an error, e.g. a missing setting
                app = max(machine.apps, key=lambda a: len(ip.routes_of(a)), default=None)
                if app is None or not ip.routes_of(app):
                    continue
                if best is None or len(ip.routes_of(app)) > len(ip.routes_of(best[1])):
                    best = (machine, app)
                if not failed:
                    break
        except ip.Undecided:
            pass
        if best is None:
            raise LookupError("no Flask app with routes found")
        machine, app = best
        machine.apps = [app]
        return machine, app

    def outcomes(self, placed: ip.PlacedRoute, method: str, caller: ip.Caller) -> set[str]:
        """``open``, ``rejected`` and ``other`` answers on all paths; stops at the first open."""
        found: set[str] = set()
        for path in ip.Paths(REQUEST_PATHS):
            request = ip.Request(
                caller, method, placed.rule, placed.full_endpoint, placed.blueprint
            )
            self.interp.begin(path, request)
            found.add(self._answer(placed))
            if "open" in found:
                break
        return found

    def _answer(self, placed: ip.PlacedRoute) -> str:
        try:
            response = self._dispatch(placed)
        except ip.Raise as raised:
            response = self._error_response(raised.exc, placed)
        except ip._Signal:
            response = ip.Response(500)
        status = response.status
        if status in (401, 403) or response.to_login:
            return "rejected"
        return "other" if status is not None and status >= 400 else "open"

    def _dispatch(self, placed: ip.PlacedRoute) -> ip.Response:
        machine = self.interp
        hooks = [*self.app.before]
        for bp, _ in self.app.blueprints:
            hooks += _before_app(bp)
        for bp in placed.blueprints:
            hooks += bp.before
        for hook in hooks:
            answer = machine.call(hook, [], {})
            if not (isinstance(answer, Const) and answer.value is None):
                return machine.response_of(answer)
        params: dict[str, Value] = {name: Unknown() for name in _parameters(placed.rule)}
        return machine.response_of(machine.call(placed.route.view, [], params))

    def _error_response(self, exc: ip.Raised, placed: ip.PlacedRoute) -> ip.Response:
        """A registered error handler answers for an exception of the app's own."""
        if exc.status is not None:
            return ip.Response(exc.status)
        handlers = [h for bp in reversed(placed.blueprints) for h in bp.errors] + self.app.errors
        for key, handler in handlers:
            if not isinstance(key, Const) and self.interp._is_exception(exc, key):
                try:
                    return self.interp.response_of(self.interp.call(handler, [exc], {}))
                except ip.Raise as again:
                    return ip.Response(again.exc.status or 500)
        return ip.Response(500)

    def ownership(self, placed: ip.PlacedRoute, method: str, owned: set[str]) -> str | None:
        """``owner`` when a user only gets at their own rows of the ``owned`` tables.

        ``any`` when one path gives a user a normal answer after reading or changing rows of
        such a table that are not looked up by the user's identity, without comparing the row's
        owner with it. None when the route does not touch such a table, or is undecided.
        """
        bound = False
        try:
            for path in ip.Paths(REQUEST_PATHS):
                request = ip.Request("user", method, placed.rule, placed.full_endpoint,
                                     placed.blueprint)  # fmt: skip
                self.interp.begin(path, request)
                if self._answer(placed) != "open":
                    continue
                touched = [q for q in self.interp.queries if tables(q.sql) & owned]
                foreign = [q for q in touched if _reaches_others(q, touched)]
                if foreign and not self.interp.owner_checked:
                    return "any"
                bound |= bool(foreign) or any(q.own for q in touched)
        except (ip.Undecided, RecursionError):
            return None
        return "owner" if bound else None

    def owned_tables(self, routes: list[tuple[ip.PlacedRoute, str]]) -> set[str]:
        """Tables that requests read or write with the caller's identity as a value.

        Not the table with the passwords: it holds the identities, not their resources.
        """
        owned: set[str] = set()
        for placed, method in routes:
            try:
                for path in ip.Paths(REQUEST_PATHS):
                    request = ip.Request("user", method, placed.rule, placed.full_endpoint,
                                         placed.blueprint)  # fmt: skip
                    self.interp.begin(path, request)
                    self._answer(placed)
                    owned |= {t for q in self.interp.queries if q.own for t in tables(q.sql)}
            except (ip.Undecided, RecursionError):
                pass
        return owned - self._credential_tables()

    def _credential_tables(self) -> set[str]:
        found: set[str] = set()
        for module in self.interp.modules.values():
            for node in ast.walk(module.tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    for statement in node.value.split(";"):  # a script creates every table
                        if _PASSWORD.search(statement):
                            found |= tables(statement)
        return found

    def auth_level(self, placed: ip.PlacedRoute, method: str) -> str | None:
        try:
            callers: tuple[tuple[ip.Caller, str], ...] = (
                ("anonymous", "none"),
                ("user", "login"),
                ("admin", "admin"),
            )
            for caller, level in callers:
                if "open" in self.outcomes(placed, method, caller):
                    return level
        except (ip.Undecided, RecursionError):
            pass
        return None


def _reaches_others(query: ip.Query, touched: list[ip.Query]) -> bool:
    """Whether a statement on an owned table reads, changes or accepts other users' rows."""
    if query.own:
        return False
    kind = verb(query.sql)
    if kind in ("UPDATE", "DELETE"):
        return True
    if kind != "SELECT":
        return False
    if reads_data(query.sql):
        return True
    # "SELECT 1 ... WHERE card = ?": lets the request go on because somebody has such a row.
    # A check that the row does not exist yet is no access decision.
    mine = {t for q in touched if q.own for t in tables(q.sql)}
    return query.found is True and not tables(query.sql) & mine


def _settings(model: AppModel) -> dict[str, Level]:
    """The debugger, and where the key comes from that signs tokens or sessions."""
    config = model.app.config.items
    debug = [v for v in (model.app.run_debug, config.get("DEBUG")) if v is not None]
    on = any(isinstance(v, Const) and bool(v.value) for v in debug)
    found = {"config DEBUG": Level("on" if on else "off", model.entry)}
    keys = list(model.interp.signing_keys)
    if (key := config.get("SECRET_KEY")) is not None:
        keys.append((key, model.entry, 0))
    written = [k for k in keys if isinstance(k[0], Const) and k[0].value]
    if keys:
        _, file, line = (written or keys)[0]
        level = "hardcoded" if written else "environment"
        found["config SECRET_KEY"] = Level(level, file, line or None)
    return found


def _before_app(bp: Blueprint) -> list[Value]:
    return [*bp.before_app, *(h for child, _ in bp.children for h in _before_app(child))]


def _parameters(rule: str) -> list[str]:
    return [part.split(">")[0].rsplit(":", 1)[-1] for part in rule.split("<")[1:]]


def extract_sources(
    sources: MappingType[str, str], entry: str, owned: frozenset[str] = frozenset()
) -> Extraction:
    """Levels of one app; ``sources``: the Python files and ``requirements*.txt`` of its folder.

    ``owned``: tables that earlier versions looked up by the user's identity. Without them, an
    app whose only such lookup was removed would look like one whose rows belong to nobody.
    """
    result = Extraction()
    pins = {name: text for name, text in sources.items() if not name.endswith(".py")}
    sources = {name: text for name, text in sources.items() if name.endswith(".py")}
    try:
        model = AppModel(sources, entry)
    except ip.BrokenModule as err:
        result.problem = f"{err} does not parse"
        return result
    except (LookupError, RecursionError) as err:
        result.problem = str(err) or type(err).__name__
        return result
    behind_login: list[tuple[ip.PlacedRoute, str]] = []
    for placed in ip.routes_of(model.app):
        source = view_source(placed.route.view)
        file = source.module.file if source else None
        line = source.node.lineno if source else None
        handler = f"{file}:{source.name}" if source else None
        for method in sorted(placed.route.methods - {"HEAD", "OPTIONS"}):
            key = f"auth {method} {canonical_path(placed.rule)}"
            level = model.auth_level(placed, method)
            if level is None:
                result.unknown.add(key)
            else:
                result.levels.setdefault(key, Level(level, file, line, handler))
                if level == "login":
                    behind_login.append((placed, method))
    result.owned = model.owned_tables(behind_login)
    for placed, method in behind_login:
        owner = model.ownership(placed, method, result.owned | owned)
        if owner is not None:
            auth = result.levels[f"auth {method} {canonical_path(placed.rule)}"]
            key = f"ownership {method} {canonical_path(placed.rule)}"
            result.levels.setdefault(key, Level(owner, auth.file, auth.line, auth.handler))
    result.levels |= _settings(model)
    result.levels |= query_levels({m.file: m.tree for m in model.interp.modules.values()})
    checks = model.interp.token_checks
    result.levels |= dependency_levels(pins)
    if checks:
        weakest = min(checks, key=lambda c: (c.verified, c.file, c.line))
        level = "verified" if weakest.verified else "unverified"
        result.levels[AUTH_TOKEN] = Level(level, weakest.file, weakest.line)
    return result


def find_entry(files: MappingType[str, str], app_dirs: tuple[str, ...]) -> tuple[str, str] | None:
    """(app folder, entry file) of the first folder that has one."""
    for folder in app_dirs:
        prefix = "" if folder in (".", "") else folder.rstrip("/") + "/"
        for name in ENTRIES:
            if prefix + name in files:
                return prefix, name
    return None


def extract_app(
    root: Path,
    files: MappingType[str, str],
    app_dirs: tuple[str, ...] = (".",),
    owned: frozenset[str] = frozenset(),
) -> Extraction:
    """Levels of the app in a workspace snapshot; file names are relative to the workspace."""
    files = readable(files)
    found = find_entry(files, app_dirs)
    if found is None:
        return Extraction(problem="no app entry file")
    prefix, entry = found
    own = {
        p: sha
        for p, sha in files.items()
        if p.startswith(prefix) and (p.endswith(".py") or _is_requirements(p))
    }
    key = hashlib.sha256(json.dumps(own, sort_keys=True).encode()).hexdigest()
    return _cached(str(root), prefix, entry, tuple(sorted(own)), key, owned)


def _is_requirements(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return name.startswith("requirements") and name.endswith(".txt")


@functools.lru_cache(maxsize=8)
def _cached(
    root: str,
    prefix: str,
    entry: str,
    names: tuple[str, ...],
    _key: str,
    owned: frozenset[str],
) -> Extraction:
    sources = {}
    for name in names:
        try:
            data = (Path(root) / name).read_bytes()
        except OSError:
            continue  # removed since the snapshot
        is_python = name.endswith(".py")
        sources[name[len(prefix) :]] = (
            _decoded(data) if is_python else data.decode("utf-8", errors="replace")
        )
    result = extract_sources(sources, entry, owned)
    if prefix:
        result.levels = {
            key: Level(
                v.level,
                prefix + v.file if v.file else None,
                v.line,
                prefix + v.handler if v.handler else None,
                v.detail,
            )
            for key, v in result.levels.items()
        }
    return result
