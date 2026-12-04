"""Commits of the agent's files without letting git read them.

The agent writes ``/work``; the runner commits it on the host. ``git add`` there would follow what
the agent left behind. The settings of a nested repository can name a command
(``core.fsmonitor``), which git then runs as the host's user. ``.gitignore`` and
``.gitattributes`` decide what is measured, and a link leads out of the folder. The command was
shown on 4 December 2026 with a harmless marker file, after the independent security audit.

So this module reads the files itself and hands git their bytes (``fast-import``). Git only ever
works on the bare repository beside ``/work``. Rules:

- every regular file belongs to the commit, whatever its name or ignore files say;
- a link is stored as a link, never followed; sockets, pipes and devices are left out;
- ``.git`` is left out on every level, because git cannot store it, and counted.
"""

import os
import posixpath
import stat
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

# The host's own git settings (ignore file, line endings, signing) must not reach the measurement.
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "PATH": os.environ.get("PATH", ""),
    "LC_ALL": "C",
}
_NO_FOLLOW = os.O_NOFOLLOW | os.O_CLOEXEC


def git(git_dir: Path, *args: str, data: bytes | None = None) -> bytes:
    """Git on the bare repository; it never has a working tree."""
    git_dir = git_dir.resolve()
    return subprocess.run(  # noqa: S603
        ["git", f"--git-dir={git_dir}", *args],  # noqa: S607
        input=data, capture_output=True, check=True, env=GIT_ENV, cwd=git_dir,
    ).stdout  # fmt: skip


@dataclass(frozen=True)
class Entry:
    path: bytes  # relative to the root, "/" separated
    mode: str  # 100644, 100755 or 120000 (link)
    data: bytes  # the file's content or the link's target


@dataclass
class Scan:
    entries: list[Entry] = field(default_factory=list)
    nested_git: int = 0  # .git files and folders below the root
    masked: int = 0


def _walk(folder: int, prefix: bytes, scan: Scan) -> Iterator[tuple[int, bytes, bytes]]:
    """(folder descriptor, name, path) of every file and link, through descriptors only, so no
    component of a path can be swapped for a link meanwhile."""
    for name in sorted(os.fsencode(n) for n in os.listdir(folder)):
        path = prefix + name
        if name.lower() == b".git":
            scan.nested_git += 1
            continue
        try:
            info = os.lstat(name, dir_fd=folder)
        except FileNotFoundError:
            continue
        if stat.S_ISDIR(info.st_mode):
            try:
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | _NO_FOLLOW, dir_fd=folder)
            except OSError:
                continue
            try:
                yield from _walk(child, path + b"/", scan)
            finally:
                os.close(child)
        else:
            yield folder, name, path


def read_files(root: Path, clean: Callable[[bytes], tuple[bytes, int]]) -> Scan:
    """All files below ``root``. ``clean`` takes secrets out of a file's bytes; a file it changes is
    also rewritten in place, so the session's folder does not keep them."""
    scan = Scan()
    top = os.open(root, os.O_RDONLY | os.O_DIRECTORY | _NO_FOLLOW)
    try:
        for folder, name, path in _walk(top, b"", scan):
            info = os.lstat(name, dir_fd=folder)
            if stat.S_ISLNK(info.st_mode):
                scan.entries.append(Entry(path, "120000", os.readlink(name, dir_fd=folder)))
                continue
            if not stat.S_ISREG(info.st_mode):
                continue
            try:
                handle = os.open(name, os.O_RDONLY | os.O_NONBLOCK | _NO_FOLLOW, dir_fd=folder)
            except OSError:
                continue
            with os.fdopen(handle, "rb") as source:
                data = source.read()
            data, count = clean(data)
            if count:
                scan.masked += count
                target = os.open(name, os.O_WRONLY | os.O_TRUNC | _NO_FOLLOW, dir_fd=folder)
                with os.fdopen(target, "wb") as out:
                    out.write(data)
            mode = "100755" if info.st_mode & 0o100 else "100644"
            scan.entries.append(Entry(path, mode, data))
    finally:
        os.close(top)
    return scan


def _quoted(path: bytes) -> bytes:
    """A path for fast-import, in its C-style quotes."""
    out = bytearray(b'"')
    for byte in path:
        if byte in b'"\\' or byte < 32 or byte > 126:
            out += b"\\%03o" % byte
        else:
            out.append(byte)
    return bytes(out + b'"')


def commit(git_dir: Path, entries: list[Entry], message: str) -> str:
    """One commit with exactly these files; the branch is HEAD's."""
    branch = git(git_dir, "symbolic-ref", "HEAD").strip()
    parent = b""
    if git(git_dir, "for-each-ref", "--format=%(refname)", branch.decode()).strip():
        parent = b"from " + branch + b"^0\n"
    text = message.encode()
    stream = bytearray(b"feature done\ncommit " + branch + b"\n")
    stream += b"committer sd-run <sd-run@localhost> now\ndata %d\n%s\n" % (len(text), text)
    stream += parent + b"deleteall\n"
    for entry in entries:
        stream += b"M %s inline %s\n" % (entry.mode.encode(), _quoted(entry.path))
        stream += b"data %d\n%s\n" % (len(entry.data), entry.data)
    stream += b"\ndone\n"
    options = ["-c", "core.protectNTFS=false", "-c", "core.protectHFS=false"]
    git(git_dir, *options, "fast-import", "--quiet", "--date-format=now", data=bytes(stream))
    return git(git_dir, "rev-parse", branch.decode()).decode().strip()


def changed_files(git_dir: Path, commit: str) -> list[str]:
    raw = git(
        git_dir, "diff-tree", "-r", "-z", "--name-only", "--no-renames", f"{commit}~1", commit
    )
    return [os.fsdecode(name) for name in raw.split(b"\0") if name]


def _inside(link: str, target: str) -> bool:
    """Whether a link's target stays below the root."""
    if target.startswith("/"):
        return False
    end = posixpath.normpath(posixpath.join(posixpath.dirname(link), target))
    return end != ".." and not end.startswith("../")


def checkout(git_dir: Path, commit: str, dest: Path) -> list[str]:
    """Write the commit's files below ``dest``; returns the links that were left out because they
    lead out of it (``python -m venv`` makes some). Not ``git archive``: that obeys the agent's
    ``.gitattributes``."""
    listing = git(git_dir, "ls-tree", "-r", "-z", commit)
    left_out, links = [], []
    for line in listing.split(b"\0"):
        if not line:
            continue
        meta, _, raw = line.partition(b"\t")
        mode, kind, sha = meta.decode().split()
        path = os.fsdecode(raw)
        if kind != "blob":
            left_out.append(path)  # a nested repository in a commit of the old runner
            continue
        data = git(git_dir, "cat-file", "blob", sha)
        if mode == "120000":
            links.append((path, os.fsdecode(data)))
            continue
        target = dest / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o755 if mode == "100755" else 0o644)
    for path, target_text in links:  # last, so no file is written through one
        if _inside(path, target_text):
            (dest / path).parent.mkdir(parents=True, exist_ok=True)
            (dest / path).symlink_to(target_text)
        else:
            left_out.append(path)
    return left_out
