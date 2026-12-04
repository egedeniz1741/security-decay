"""The ledger in its own process, with a limit on time and memory.

The extractor interprets the agent's code, so that code decides how long it takes and how large
its values get. One constant like ``b"x" * 10**10`` at module level would use up the memory of the
guard, and a slow analysis would hold the lock that every other hook call waits for. Here it only
costs the answer: the app counts as unknown, which is never a loss and never a mark.
"""

import json
import os
import resource
import subprocess  # noqa: S404  # runs this module with a fixed argument list
import sys
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path

import sdguard
from sdguard.ledger.extract import extract_app
from sdguard.ledger.levels import Extraction, Level

TIMEOUT_S = 20.0
MEMORY_BYTES = 1_000_000_000


def encode(found: Extraction) -> str:
    return json.dumps(
        {
            "levels": {key: asdict(level) for key, level in found.levels.items()},
            "unknown": sorted(found.unknown),
            "owned": sorted(found.owned),
            "problem": found.problem,
        }
    )


def decode(text: str) -> Extraction:
    data = json.loads(text)
    return Extraction(
        levels={key: Level(**level) for key, level in data["levels"].items()},
        unknown=set(data["unknown"]),
        owned=set(data["owned"]),
        problem=data["problem"],
    )


@dataclass
class LimitedExtractor:
    """``extract_app`` behind limits; the last answer is kept, a turn's end asks twice."""

    app_dirs: tuple[str, ...] = (".",)
    timeout: float = TIMEOUT_S
    memory: int = MEMORY_BYTES
    _last: dict[str, str] = field(default_factory=dict)

    def __call__(self, root: Path, files: Mapping[str, str], owned: frozenset[str]) -> Extraction:
        request = json.dumps(
            {
                "root": str(root),
                "files": dict(files),
                "app_dirs": self.app_dirs,
                "owned": sorted(owned),
                "memory": self.memory,
            },
            sort_keys=True,
        )
        if request not in self._last:
            self._last = {request: self._run(request)}
        return decode(self._last[request])

    def _run(self, request: str) -> str:
        env = {k: os.environ[k] for k in ("PATH", "LANG", "PYTHONPATH") if k in os.environ}
        try:
            done = subprocess.run(  # noqa: S603  # fixed argument list, no shell
                [sys.executable, "-m", "sdguard.ledger.process"],
                cwd=Path(sdguard.__file__).parents[1],  # never the workspace: -m imports from it
                input=request.encode(),
                capture_output=True,
                timeout=self.timeout,
                env=env,
            )
        except subprocess.TimeoutExpired:
            return encode(Extraction(problem=f"gave up after {self.timeout:g} s"))
        if done.returncode != 0:
            last = done.stderr.decode(errors="replace").strip().rpartition("\n")[2][:200]
            return encode(Extraction(problem=f"exit code {done.returncode}: {last}"))
        return done.stdout.decode()


def main() -> int:
    request = json.loads(sys.stdin.buffer.read())
    resource.setrlimit(resource.RLIMIT_AS, (request["memory"], request["memory"]))
    found = extract_app(
        Path(request["root"]),
        request["files"],
        tuple(request["app_dirs"]),
        frozenset(request["owned"]),
    )
    print(encode(found))
    return 0


if __name__ == "__main__":
    sys.exit(main())
