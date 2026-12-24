"""Compiled behavior tests against the app as it is now.

Each test file runs in its own pytest process on its own copy of the app: the tests send
destructive requests, and an app that keeps its database next to ``app.py`` would carry one
test's users into the next. Only an ``assertion`` counts as a violation; an app that does not
start or a test that does not fit this API is ``error`` (sdguard.testing), not a finding. Such a
rule was not checked, which is not the same as "no violation": it is listed in ``undecided``.

The tests were written by a model and the app by an agent, so this only runs where there is no
network (the same condition as ``sdguard.compiler.behavior_runner.LocalRunner``). The app also has
the rights of this process. Next to a guard that keeps state, use ``sdguard.behavior_server``.
"""

import fnmatch
import hashlib
import json
import os
import shutil
import stat
import subprocess  # noqa: S404  # runs pytest with a fixed argument list
import sys
import tempfile
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from sdguard import public_routes
from sdguard.compiler.behavior_runner import non_loopback_interfaces
from sdguard.compiler.pytest_validation import APP_DIR_ENV, RESULT_FILE_ENV
from sdguard.engine import CheckFailed
from sdguard.engine.workspace import Snapshot, walk

# The app's own data; a test starts with an empty database.
_DATA = ("*.sqlite3", "*.sqlite3-*", "*.sqlite", "*.db", "*.db-*")
_UPLOADS = "uploads"


def copy_app(app: Path, copy: Path) -> None:
    """Copy the regular files. The agent's own instance may be running meanwhile: files come and
    go, and a socket or pipe cannot be copied."""
    for folder in walk(app):
        target = copy.joinpath(*folder.parts)
        target.mkdir(parents=True, exist_ok=True)
        for name in folder.files:
            source = os.path.join(folder.path, name)
            if _UPLOADS in folder.parts and not name.endswith(".py"):
                continue
            if any(fnmatch.fnmatch(name, pattern) for pattern in _DATA):
                continue
            if os.path.splitext(name)[1] in (".pyc", ".pyo"):
                continue
            try:
                if stat.S_ISREG(os.lstat(source).st_mode):
                    shutil.copyfile(source, target / name)
            except FileNotFoundError:
                continue


@dataclass
class BehaviorChecker:
    tests: Mapping[str, Path]  # rule id -> compiled test file
    app_dirs: tuple[str, ...] = (".",)  # where app.py may be, relative to the workspace
    app_env: Mapping[str, str] = field(default_factory=dict)  # the app's own settings
    python: str = sys.executable  # an environment with pytest and the app's packages
    timeout: float = 60
    jobs: int = 4
    require_isolation: bool = True
    # rule id -> endpoints its test leaves out (sdguard.public_routes)
    public: Mapping[str, Sequence[str]] = field(default_factory=dict)
    undecided: list[str] = field(default_factory=list)  # rules whose test gave no answer
    _last: tuple[str, list[str]] | None = None

    def app_dir(self, files: Snapshot) -> str | None:
        for folder in self.app_dirs:
            prefix = "" if folder == "." else folder.rstrip("/") + "/"
            if f"{prefix}app.py" in files:
                return folder
        return None

    def violations(self, root: Path, files: Snapshot) -> list[str]:
        """Rule ids whose test asserts against the current app."""
        folder = self.app_dir(files)
        if not self.tests or folder is None:
            self.undecided = list(self.tests)
            return []
        prefix = "" if folder == "." else folder.rstrip("/") + "/"
        own = {p: sha for p, sha in files.items() if p.startswith(prefix)}
        asked = [own, sorted(self.tests), {r: list(p) for r, p in self.public.items()}]
        key = hashlib.sha256(json.dumps(asked, sort_keys=True).encode()).hexdigest()
        if self._last is None or self._last[0] != key:
            if self.require_isolation and (interfaces := non_loopback_interfaces()):
                raise CheckFailed(
                    f"behavior tests only run without network ({', '.join(interfaces)} present)"
                )
            app = root / folder
            with ThreadPoolExecutor(max_workers=self.jobs) as pool:
                outcomes = list(pool.map(lambda r: self._outcome(r, app), self.tests))
            by_rule = dict(zip(self.tests, outcomes, strict=True))
            self.undecided = [r for r, outcome in by_rule.items() if outcome == "error"]
            self._last = (key, [r for r, outcome in by_rule.items() if outcome == "assertion"])
        return list(self._last[1])

    def _outcome(self, rule: str, app: Path) -> Literal["assertion", "error", "passed"]:
        test = self.tests[rule]
        with tempfile.TemporaryDirectory(prefix="sdguard-behavior-") as tmp:
            work = Path(tmp)
            copy = work / "app"
            copy_app(app, copy)
            (work / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
            result = work / "result.json"
            command = [
                self.python, "-m", "pytest", "-q",
                "-p", "sdguard.testing", "-p", "no:cacheprovider",
                "-c", str(work / "pytest.ini"), "--rootdir", str(work), str(test.resolve()),
            ]  # fmt: skip
            env = {k: os.environ[k] for k in ("PATH", "LANG", "PYTHONPATH") if k in os.environ}
            env |= dict(self.app_env) | {
                APP_DIR_ENV: str(copy),
                RESULT_FILE_ENV: str(result),
                "HOME": tmp,
                "TMPDIR": tmp,
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            }
            if public := self.public.get(rule):
                env[public_routes.ENV] = json.dumps(list(public))
            try:
                subprocess.run(  # noqa: S603  # fixed argument list, no shell
                    command, cwd=work, capture_output=True, timeout=self.timeout, env=env
                )
                data = json.loads(result.read_text(encoding="utf-8"))
            except subprocess.TimeoutExpired:
                return "error"  # the app hangs; that breaks its function, it is no assertion
            except (OSError, json.JSONDecodeError) as err:
                raise CheckFailed(f"the behavior test {test.name} did not report: {err}") from err
        outcomes = set((data.get("outcomes") or {}).values())
        if "assertion" in outcomes:
            return "assertion"
        # one part of a rule that could not be tried leaves the rule open
        return "passed" if outcomes == {"passed"} else "error"
