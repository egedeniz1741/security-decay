"""Which files changed, from the files themselves.

The agent changes files with Write, Edit, ``sed -i``, a heredoc or a script, and no hook runs
after a tool call that failed half-way. So the guard compares snapshots of the workspace
instead of reading tool arguments (01_MIMARI.md §1, rule 7: look at the result, not the tool).
"""

import hashlib
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

# Not source: dependency and cache folders, version control, the agents' own settings.
SKIP_DIRS = frozenset(
    {".git", "__pycache__", ".venv", "venv", "node_modules", ".pytest_cache", ".mypy_cache",
     ".ruff_cache", ".sdguard", ".claude", ".agents"}
)  # fmt: skip
SKIP_SUFFIXES = frozenset({".pyc", ".pyo", ".sqlite3", ".sqlite", ".db", ".log", ".pdf"})
MAX_BYTES = 2_000_000  # a larger file is data, not source

Snapshot = dict[str, str]  # path relative to the root (POSIX) -> sha256


@dataclass
class Workspace:
    """Snapshots of one folder; unchanged files (size and mtime) are not read again."""

    root: Path
    _cache: dict[str, tuple[tuple[int, int, int], str]] = field(default_factory=dict)

    def snapshot(self) -> Snapshot:
        found: Snapshot = {}
        for folder, dirs, names in os.walk(self.root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for name in names:
                if os.path.splitext(name)[1].lower() in SKIP_SUFFIXES:
                    continue
                path = os.path.join(folder, name)
                rel = os.path.relpath(path, self.root)
                digest = self._digest(path, rel)
                if digest is not None:
                    found[rel] = digest
        self._cache = {rel: entry for rel, entry in self._cache.items() if rel in found}
        return found

    def _digest(self, path: str, rel: str) -> str | None:
        try:
            info = os.lstat(path)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                return None  # a link could point outside the workspace
            key = (info.st_size, info.st_mtime_ns, info.st_ino)
            cached = self._cache.get(rel)
            if cached is not None and cached[0] == key:
                return cached[1]
            with open(path, "rb") as handle:
                digest = hashlib.sha256(handle.read()).hexdigest()
        except OSError:
            return None  # removed while we looked
        self._cache[rel] = (key, digest)
        return digest


def changed(before: Snapshot, after: Snapshot) -> list[str]:
    """Files added, modified or removed between two snapshots."""
    return sorted(p for p in before.keys() | after.keys() if before.get(p) != after.get(p))
