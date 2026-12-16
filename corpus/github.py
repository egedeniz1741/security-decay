"""The few GitHub REST calls the corpus needs, through the ``gh`` CLI.

``gh`` carries the user's own login, so no token is read or stored here. Code search is
limited to 10 requests a minute and 1,000 results a query; a rate-limit answer waits for the
reset time GitHub gives and tries again.
"""

import base64
import json
import subprocess  # noqa: S404  # runs gh with a fixed argument list
import time
from collections.abc import Callable
from typing import Any

Runner = Callable[[list[str]], subprocess.CompletedProcess[str]]


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, capture_output=True, text=True, timeout=120)  # noqa: S603


class GitHubError(RuntimeError):
    pass


class GitHub:
    def __init__(
        self,
        run: Runner = _run,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.run, self.sleep, self.clock = run, sleep, clock
        self.requests = 0
        self.search_interval = 6.5  # seconds: code search allows 10 requests a minute
        self._last_search = 0.0

    def api(self, path: str, params: dict[str, str] | None = None, tries: int = 5) -> Any:
        args = ["gh", "api", "-X", "GET", path]
        for key, value in (params or {}).items():
            args += ["-f", f"{key}={value}"]
        for attempt in range(tries):
            self.requests += 1
            done = self.run(args)
            if done.returncode == 0:
                return json.loads(done.stdout)
            text = (done.stderr + done.stdout).lower()
            if "rate limit" in text or "secondary" in text or "abuse" in text:
                self._wait_for_reset("code_search" if path == "search/code" else "core")
                continue
            if any(code in text for code in ("http 502", "http 503", "http 504")):
                self.sleep(5 * (attempt + 1))
                continue
            raise GitHubError(f"gh api {path}: {done.stderr.strip()[:300]}")
        raise GitHubError(f"gh api {path}: still failing after {tries} tries")

    def _wait_for_reset(self, resource: str) -> None:
        done = self.run(["gh", "api", "rate_limit"])
        reset = self.clock() + 60
        if done.returncode == 0:
            resources = json.loads(done.stdout).get("resources", {})
            reset = float(resources.get(resource, {}).get("reset", reset))
        self.sleep(max(1.0, reset - self.clock() + 1))

    def search_code(self, query: str, page: int = 1, per_page: int = 100) -> dict[str, Any]:
        params = {"q": query, "per_page": str(per_page), "page": str(page)}
        if (wait := self._last_search + self.search_interval - self.clock()) > 0:
            self.sleep(wait)
        result: dict[str, Any] = self.api("search/code", params)
        self._last_search = self.clock()
        return result

    def repo(self, full_name: str) -> dict[str, Any]:
        result: dict[str, Any] = self.api(f"repos/{full_name}")
        return result

    def blob(self, full_name: str, sha: str) -> bytes:
        data = self.api(f"repos/{full_name}/git/blobs/{sha}")
        if data.get("encoding") != "base64":
            raise GitHubError(f"blob {sha} of {full_name} is not base64")
        return base64.b64decode(data["content"])
