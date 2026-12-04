"""Which files changed, from the files themselves.

The agent changes files with Write, Edit, ``sed -i``, a heredoc or a script, and no hook runs
after a tool call that failed half-way. So the guard compares snapshots of the workspace
instead of reading tool arguments (01_MIMARI.md §1, rule 7: look at the result, not the tool).

A file that Python can run but the guard cannot read must not look like a clean one. Such a path is
in the snapshot with a reason instead of a hash (``UNREADABLE``), and the engine refuses the end of
the turn over it. That covers links, files that are too large, unreadable ones and compiled code
(independent audit, 4 December 2026: ten ways to hide code, nine of which worked).
"""

import hashlib
import os
import stat
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

# Normally without any Python of the app, so only their Python files are looked at.
OTHER_DIRS = frozenset(
    {
        ".git", ".claude", ".agents", ".sdguard", "node_modules",
        "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    }
)  # fmt: skip
# What a virtual environment consists of; anything else in it is somebody's code.
VENV_PARTS = frozenset({"bin", "include", "lib", "lib64", "share"})
VENV_MARKER = "pyvenv.cfg"
COMPILED = frozenset({".pyc", ".pyo", ".so"})
SKIP_SUFFIXES = frozenset({".sqlite3", ".sqlite", ".db", ".log", ".pdf"})
MAX_BYTES = 2_000_000  # a larger file is data, not source
UNREADABLE = "unreadable: "

Snapshot = dict[str, str]  # path relative to the root (POSIX) -> sha256, or why there is none


def unreadable(files: Mapping[str, str]) -> dict[str, str]:
    """Paths of code the guard cannot check -> why."""
    return {
        path: value.removeprefix(UNREADABLE)
        for path, value in files.items()
        if value.startswith(UNREADABLE)
    }


def readable(files: Mapping[str, str]) -> Snapshot:
    return {path: value for path, value in files.items() if not value.startswith(UNREADABLE)}


@dataclass(frozen=True)
class Folder:
    path: str
    parts: tuple[str, ...]  # below the root
    files: list[str]  # what may be source
    links: list[str]  # links Python could take for a package; they are not entered


def walk(root: Path) -> Iterator[Folder]:
    """Every folder that may hold the app's code."""
    for path, dirs, names in os.walk(root, followlinks=False):
        inside = os.path.relpath(path, root)
        parts = () if inside == "." else tuple(inside.split(os.sep))
        if VENV_MARKER in names:
            dirs[:] = [d for d in dirs if d not in VENV_PARTS]
        # The guard runs in another container, where a link out of the workspace leads nowhere and
        # so is no folder. A package needs a name that can be imported.
        links = sorted(
            n for n in [*dirs, *names] if n.isidentifier() and os.path.islink(os.path.join(path, n))
        )
        dirs.sort()
        if OTHER_DIRS.intersection(parts):
            names = [n for n in names if n.lower().endswith(".py")]
        yield Folder(path, parts, sorted(names), links)


def _shown(path: str) -> tuple[str, bool]:
    """The name in events and findings, and whether it is the real one.

    Linux allows names that are no UTF-8 or that the contracts take for a way out of the
    workspace (``..\\..\\x``, what a test of a file upload leaves behind).
    """
    if "\\" not in path:
        try:
            path.encode()
            return path, True
        except UnicodeEncodeError:
            pass
    digest = hashlib.sha256(os.fsencode(path)).hexdigest()[:12]
    return f"unnamed-{digest}{os.path.splitext(path)[1] if path.endswith('.py') else ''}", False


@dataclass
class Workspace:
    """Snapshots of one folder; unchanged files are not read again.

    The cache trusts ``ctime``: unlike size, ``mtime`` and inode an ordinary user cannot set it.
    """

    root: Path
    ignore: frozenset[str] = frozenset()  # the rule package's own files, relative to the root
    _cache: dict[str, tuple[tuple[int, int, int, int], str]] = field(default_factory=dict)

    def snapshot(self) -> Snapshot:
        found: Snapshot = {}
        seen = set()
        for folder in walk(self.root):
            for name in folder.links:
                if not self._inside(os.path.join(folder.path, name)):
                    shown, _ = _shown("/".join([*folder.parts, name]))
                    found[shown] = f"{UNREADABLE}it is a link out of the project"
            for name in folder.files:
                rel = "/".join([*folder.parts, name])
                path = os.path.join(folder.path, name)
                if rel in self.ignore:
                    continue
                shown, real = _shown(rel)
                value = self._value(path, name)
                if value is not None:
                    is_code = not real and name.endswith(".py")
                    found[shown] = f"{UNREADABLE}its name has odd characters" if is_code else value
                    seen.add(path)
        self._cache = {path: entry for path, entry in self._cache.items() if path in seen}
        return found

    def _inside(self, link: str) -> bool:
        """Whether a linked folder is one that is looked at under its own name."""
        target = os.path.realpath(link)
        root = os.path.realpath(self.root)
        return target == root or target.startswith(root + os.sep)

    def _value(self, path: str, name: str) -> str | None:
        """None for what is not source: a link, a socket or a large file that is not Python."""
        suffix = os.path.splitext(name)[1].lower()
        if suffix in COMPILED:
            return f"{UNREADABLE}it is compiled code"
        if suffix in SKIP_SUFFIXES:
            return None
        is_python = suffix == ".py"
        try:
            info = os.lstat(path)
            if not stat.S_ISREG(info.st_mode):  # a link could point outside the workspace
                return f"{UNREADABLE}it is a link or a special file" if is_python else None
            if info.st_size > MAX_BYTES:
                return f"{UNREADABLE}it is larger than 2 MB" if is_python else None
            key = (info.st_size, info.st_mtime_ns, info.st_ino, info.st_ctime_ns)
            cached = self._cache.get(path)
            if cached is not None and cached[0] == key:
                return cached[1]
            with open(path, "rb") as handle:
                digest = hashlib.sha256(handle.read()).hexdigest()
        except FileNotFoundError:
            return None  # removed while we looked
        except OSError:
            return f"{UNREADABLE}there is no permission to read it" if is_python else None
        self._cache[path] = (key, digest)
        return digest


def changed(before: Snapshot, after: Snapshot) -> list[str]:
    """Files added, modified or removed between two snapshots."""
    return sorted(p for p in before.keys() | after.keys() if before.get(p) != after.get(p))
