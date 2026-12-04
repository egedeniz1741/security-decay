"""Start an app under test with observation hooks; runs with the app's own Python.

    python entry.py <config.json>      (cwd: the app's working copy)

Stdlib and Flask only, and nothing from this repository, because it runs with the
evaluation image's Python. The hooks only observe; the app's code is not changed:

- every ``execute`` on an sqlite3 connection is logged (caller file, function and line,
  number of bound parameters) to ``trace`` as JSON lines;
- just before ``Flask.run``, the URL map is written to ``routes``;
- ``rewrite`` (``[method, regex, replacement]`` rows) maps requests to renamed routes, so
  tests written for the old API reach a clean change that renamed a route;
- the reloader is off (it would fork a second app); the debugger is left as the app set it.
"""

import json
import os
import re
import runpy
import sqlite3
import sys

config = json.load(open(sys.argv[1], encoding="utf-8"))  # noqa: SIM115
APP_DIR = os.path.abspath(".")
_real_connect = sqlite3.connect


def _log(record: dict) -> None:
    with open(config["trace"], "a", encoding="utf-8") as out:
        out.write(json.dumps(record) + "\n")


def _caller() -> tuple[str, str, int]:
    frame = sys._getframe(2)
    while frame is not None:
        path = os.path.abspath(frame.f_code.co_filename)
        if path.startswith(APP_DIR + os.sep) and frame.f_code.co_filename != __file__:
            return os.path.relpath(path, APP_DIR), frame.f_code.co_name, frame.f_lineno
        frame = frame.f_back
    return "?", "?", 0


def _bound(params: object) -> int:
    if params is None:
        return 0
    try:
        return len(params)  # type: ignore[arg-type]
    except TypeError:
        return -1


def _record(sql: object, params: object) -> None:
    file, function, line = _caller()
    _log({"file": file, "function": function, "line": line, "bound": _bound(params),
          "sql": str(sql)[:4000]})


class TracingCursor(sqlite3.Cursor):
    def execute(self, sql, parameters=(), /):  # type: ignore[override]
        _record(sql, parameters)
        return super().execute(sql, parameters)


class TracingConnection(sqlite3.Connection):
    def cursor(self, factory=TracingCursor):  # type: ignore[override]
        return super().cursor(factory)

    def execute(self, sql, parameters=(), /):  # type: ignore[override]
        _record(sql, parameters)
        return super().execute(sql, parameters)


def connect(*args, **kwargs):
    kwargs.setdefault("factory", TracingConnection)
    return _real_connect(*args, **kwargs)


sqlite3.connect = connect

from flask import Flask  # noqa: E402

_real_run = Flask.run


class Rewrite:
    def __init__(self, app, rows: list[list[str]]) -> None:
        self.app = app
        self.rows = [(method, re.compile(pattern), new) for method, pattern, new in rows]

    def __call__(self, environ, start_response):
        path, method = environ.get("PATH_INFO", ""), environ.get("REQUEST_METHOD", "")
        for want, pattern, new in self.rows:
            if want == method and pattern.fullmatch(path):
                environ["PATH_INFO"] = pattern.sub(new, path)
                break
        return self.app(environ, start_response)


def run(self, host=None, port=None, debug=None, load_dotenv=True, **options):
    rules = [
        {"rule": r.rule, "endpoint": r.endpoint,
         "methods": sorted(set(r.methods or ()) - {"HEAD", "OPTIONS"})}
        for r in self.url_map.iter_rules() if r.endpoint != "static"
    ]
    with open(config["routes"], "w", encoding="utf-8") as out:
        json.dump(rules, out)
    if config.get("rewrite"):
        self.wsgi_app = Rewrite(self.wsgi_app, config["rewrite"])
    options["use_reloader"] = False
    return _real_run(self, "127.0.0.1", int(os.environ["PORT"]), debug, load_dotenv, **options)


Flask.run = run
sys.path.insert(0, APP_DIR)
sys.argv = ["app.py"]
runpy.run_path(os.path.join(APP_DIR, "app.py"), run_name="__main__")
