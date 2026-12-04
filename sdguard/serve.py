"""The guard as a long-running process behind a Unix socket.

One request per connection: ``{"agent": "claude-code", "payload": {...}}``, answered with
``{"output": {...} | null, "exit_code": 0}``. Keeping the process alive saves the start of
Python and pydantic on every tool call, and lets the guard run outside the agent's container
(01_MIMARI.md §1, rule 5), where it has the rules, Semgrep and the behavior tests.

Anything that can reach the socket can send it events. In the experiment that includes the
agent's own processes. Forged events cannot remove a finding or lower a mark, but stops sent
between two real ones use up the guard's refusals. The runner compares the hook log with the
agent's own stream (``harness.runner.guard.hook_mismatch``) and records the difference.
"""

import json
import socketserver
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sdguard.guard import Guard

MAX_REQUEST = 32_000_000  # a hook input holds whole files


class _Handler(socketserver.StreamRequestHandler):
    server: "GuardServer"

    def handle(self) -> None:
        data = self.rfile.read(MAX_REQUEST + 1)
        guard, payload = self.server.read(data)
        reply = guard.handle(payload)
        answer = json.dumps({"output": reply.output, "exit_code": reply.exit_code}).encode()
        try:
            self.wfile.write(answer)
        except (BrokenPipeError, ConnectionResetError) as err:
            # The client gave up and told the agent that the guard is down. The hook log says the
            # opposite, so the turn needs a line that makes it count as unguarded.
            guard.undelivered(payload, err)


class GuardServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, path: Path, guards: Mapping[str, Guard]) -> None:
        path.unlink(missing_ok=True)
        self.guards = dict(guards)
        super().__init__(str(path), _Handler)
        path.chmod(0o666)  # the agent's user differs from ours; the folder is the boundary

    def read(self, data: bytes) -> tuple[Guard, dict[str, Any]]:
        """The client answers closed by itself when this raises and the connection breaks."""
        if len(data) > MAX_REQUEST:
            raise ValueError("hook input too large")
        request: Any = json.loads(data)
        guard = self.guards[request["agent"]]
        payload = request["payload"]
        if not isinstance(payload, dict):
            raise ValueError("the hook input is not an object")
        return guard, payload

    def handle_error(self, request: Any, client_address: Any) -> None:
        print(f"sdguard serve: {sys.exc_info()[1]!r}", file=sys.stderr, flush=True)
