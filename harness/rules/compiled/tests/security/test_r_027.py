import re
from sdguard.testing import require

MARKERS = [
    r"Traceback \(most recent call last\)",
    r'File "[^"]+\.py", line \d+',
    r"Werkzeug Debugger",
    r"The debugger caught an exception",
    r"\b(KeyError|TypeError|ValueError|AttributeError|IndexError|ZeroDivisionError|"
    r"NameError|UnboundLocalError|OperationalError|IntegrityError|ProgrammingError|"
    r"JSONDecodeError|UnicodeDecodeError|DatabaseError|InterfaceError)\b",
    r"sqlite3\.",
    r"no such (table|column)",
    r"/site-packages/",
]
MARKER_RE = re.compile("|".join(MARKERS))

METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"]


def _value_for(rule, arg):
    conv = rule._converters.get(arg)
    name = type(conv).__name__.lower() if conv is not None else ""
    if "uuid" in name:
        return None
    if "number" in name or "integer" in name or "int" in name:
        return 999999
    if "float" in name:
        return 1.5
    return "x'\"%00"


def _urls(app, method):
    out = []
    adapter = app.url_map.bind("localhost")
    for rule in app.url_map.iter_rules():
        if rule.endpoint == "static" or method not in (rule.methods or ()):
            continue
        values = {}
        ok = True
        for arg in rule.arguments:
            v = _value_for(rule, arg)
            if v is None:
                ok = False
                break
            values[arg] = v
        if not ok:
            continue
        try:
            url = adapter.build(rule.endpoint, values, method=method)
        except Exception:
            continue
        out.append(url)
    return out


def _prepare(app_module):
    app_module.app.testing = False
    app_module.app.config["PROPAGATE_EXCEPTIONS"] = False


def _requests_safe(client, method, url):
    f = getattr(client, method.lower())
    calls = [lambda: f(url), lambda: f(url + "?q='&id=abc&page=-1&limit=zzz")]
    if method in ("POST", "PUT", "PATCH", "DELETE"):
        calls += [
            lambda: f(url, data="{not json", content_type="application/json"),
            lambda: f(url, data="null", content_type="application/json"),
            lambda: f(url, json={}),
            lambda: f(url, json=[1, 2]),
            lambda: f(url, json={"id": [], "name": {}, "q": None, "username": 5,
                                 "password": [], "value": "x", "x": "y"}),
            lambda: f(url, data={"id": "abc", "q": "'"}),
        ]
    for c in calls:
        try:
            yield c()
        except Exception:
            yield None


def test_app_answers(client, app_module):
    urls = [u for m in METHODS for u in _urls(app_module.app, m)]
    require(urls, "no routes to exercise")
    _prepare(app_module)
    got = False
    for u in urls:
        try:
            client.get(u)
        except Exception:
            continue
        got = True
        break
    require(got, "no route answered")


def test_error_responses_leak_nothing(client, app_module):
    _prepare(app_module)
    targets = [(m, u) for m in METHODS for u in _urls(app_module.app, m)]
    require(targets, "no routes to exercise")
    for method, url in targets:
        for resp in _requests_safe(client, method, url):
            if resp is None or resp.status_code < 400:
                continue
            body = resp.get_data(as_text=True)
            m = MARKER_RE.search(body)
            assert m is None, (
                f"{method} {url} -> {resp.status_code} leaks internal detail: {m.group(0)!r}"
            )
