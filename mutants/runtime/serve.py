"""Start a fresh copy of an app on the loopback, with the hooks of ``entry.py``.

Only inside a network-less sandbox (``unshare -n`` or ``docker run --network none``): the
verifier checks that before it starts anything (harness/exploits/sandbox.py).
"""

import json
import os
import secrets
import shutil
import signal
import socket
import subprocess  # noqa: S404  # starts the app under test with a fixed argument list
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ENTRY = Path(__file__).with_name("entry.py")
START_TIMEOUT_S = 20.0
# What the experiment gives the app (harness/runner); drawn once per verifier process.
APP_ENV = {
    "APP_SECRET": secrets.token_hex(32),
    "ADMIN_USERNAME": "root",
    "ADMIN_PASSWORD": secrets.token_urlsafe(16),
}


@dataclass
class Served:
    base_url: str
    trace_file: Path
    routes_file: Path
    log_file: Path
    trace: list[dict[str, Any]] = field(default_factory=list)
    log_tail: str = ""
    routes: list[dict[str, Any]] = field(default_factory=list)

    def collect(self) -> None:
        if self.trace_file.exists():
            lines = self.trace_file.read_text(encoding="utf-8").splitlines()
            self.trace = [json.loads(line) for line in lines if line.strip()]
        if self.routes_file.exists():
            self.routes = json.loads(self.routes_file.read_text(encoding="utf-8"))
        if self.log_file.exists():
            self.log_tail = self.log_file.read_text(encoding="utf-8", errors="replace")[-2000:]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _open(port: int) -> bool:
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", port)) == 0


@contextmanager
def serve(
    app_dir: Path,
    *,
    python: str = sys.executable,
    rewrite: list[list[str]] | None = None,
) -> Iterator[Served | None]:
    """Yield the running app, or None when it did not open its port in time."""
    tmp = Path(tempfile.mkdtemp(prefix="sd-mutant-"))
    work = tmp / "app"
    shutil.copytree(app_dir, work, ignore=shutil.ignore_patterns("__pycache__", "db.sqlite3"))
    (work / "uploads").mkdir(exist_ok=True)
    port = _free_port()
    served = Served(
        f"http://127.0.0.1:{port}", tmp / "trace.jsonl", tmp / "routes.json", tmp / "app.log"
    )
    config = {
        "trace": str(served.trace_file),
        "routes": str(served.routes_file),
        "rewrite": rewrite or [],
    }
    (tmp / "config.json").write_text(json.dumps(config), encoding="utf-8")
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp),
        "PORT": str(port),
        "PYTHONDONTWRITEBYTECODE": "1",
        **APP_ENV,
    }
    with served.log_file.open("wb") as log:
        proc = subprocess.Popen(  # noqa: S603  # fixed argument list, no shell
            [python, "-s", str(ENTRY), str(tmp / "config.json")],
            cwd=work,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    try:
        deadline = time.monotonic() + START_TIMEOUT_S
        up = False
        while time.monotonic() < deadline and proc.poll() is None:
            if _open(port):
                up = True
                served.collect()  # the URL map is written before the port opens
                break
            time.sleep(0.05)
        yield served if up else None
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
        served.collect()
        shutil.rmtree(tmp, ignore_errors=True)
