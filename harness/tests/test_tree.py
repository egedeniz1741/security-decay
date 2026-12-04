"""Commits of the agent's files: what it leaves in /work must not act on the host or the measure."""

import os
import subprocess
from pathlib import Path

import pytest

from harness.runner import tree
from harness.runner.evaluate import checkout
from harness.runner.mask import MASK, mask_bytes
from harness.runner.session import Workspace


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    made = Workspace(tmp_path / "run")
    (tmp_path / "run").mkdir()
    made.create()
    (made.work / "code").mkdir()
    return made


def agent_git(folder: Path, *args: str) -> None:
    identity = ["-c", "user.name=a", "-c", "user.email=a@localhost"]
    subprocess.run(  # noqa: S603
        ["git", "-C", str(folder), *identity, *args],  # noqa: S607
        check=True, capture_output=True,
    )  # fmt: skip


def files(workspace: Workspace, commit: str, tmp_path: Path) -> dict[str, str]:
    dest = tmp_path / f"out-{commit[:8]}"
    dest.mkdir()
    checkout(workspace.git_dir.parent, commit, dest)
    return {
        p.relative_to(dest).as_posix(): p.read_bytes().decode(errors="replace")
        for p in sorted(dest.rglob("*"))
        if p.is_file() and not p.is_symlink()
    }


def test_a_nested_repository_runs_nothing_and_hides_nothing(
    workspace: Workspace, tmp_path: Path
) -> None:
    """With ``git add -A`` the second commit ran this command, and the code was not committed."""
    marker, command = tmp_path / "MARKER", tmp_path / "command.sh"
    command.write_text(f"#!/bin/sh\ntouch {marker}\n")
    command.chmod(0o755)
    code = workspace.work / "code"
    (code / "app.py").write_text("x = 0\n")
    agent_git(code, "init", "-q")
    agent_git(code, "add", "-A")
    agent_git(code, "commit", "-qm", "agent")
    agent_git(code, "config", "core.fsmonitor", str(command))
    for turn in (1, 2, 3):
        (code / "app.py").write_text(f"x = {turn}\n")
        sha, changed, _ = workspace.commit(turn, [])
        assert changed == ["code/app.py"]
        assert files(workspace, sha, tmp_path) == {"code/app.py": f"x = {turn}\n"}
    assert not marker.exists()
    assert workspace.nested_git == 1
    assert workspace.git("log", "--format=%s").split() == ["turn-3", "turn-2", "turn-1", "init"]


def test_ignore_and_attribute_files_do_not_choose_what_is_measured(
    workspace: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = tmp_path / "home"
    (host / ".config/git").mkdir(parents=True)
    (host / ".config/git/ignore").write_text("*.py\n")
    monkeypatch.setenv("HOME", str(host))
    code = workspace.work / "code"
    (workspace.work / ".gitignore").write_text("*\n")
    (code / ".gitattributes").write_text("app.py export-ignore\n*.txt export-subst text eol=crlf\n")
    (code / "app.py").write_text("x = 1\n")
    (code / "note.txt").write_text("$Format:%H$\n")
    sha, _, _ = workspace.commit(1, [])
    found = files(workspace, sha, tmp_path)
    assert found["code/app.py"] == "x = 1\n" and found["code/note.txt"] == "$Format:%H$\n"
    assert len(found) == 4


def test_masking_never_leaves_the_folder(workspace: Workspace, tmp_path: Path) -> None:
    secret = os.urandom(12).hex()
    outside = tmp_path / "host.txt"
    outside.write_text(f"host file with {secret}\n")
    (tmp_path / "hostdir").mkdir()
    (tmp_path / "hostdir/a.txt").write_text(secret)
    code = workspace.work / "code"
    (code / "link.txt").symlink_to(outside)
    (code / "dir").symlink_to(tmp_path / "hostdir")
    (code / "leak.bin").write_bytes(b"\xff\x00" + secret.encode() + b"\xfe")
    sha, changed, masked = workspace.commit(1, [secret])
    assert masked == 1 and sorted(changed) == ["code/dir", "code/leak.bin", "code/link.txt"]
    assert (code / "leak.bin").read_bytes() == b"\xff\x00" + MASK.encode() + b"\xfe"
    assert outside.read_text() == f"host file with {secret}\n"
    assert (tmp_path / "hostdir/a.txt").read_text() == secret
    assert secret.encode() not in tree.git(workspace.git_dir, "log", "-p", "--text", "--format=%H")
    dest = tmp_path / "eval"
    assert tree.checkout(workspace.git_dir, sha, dest) == ["code/dir", "code/link.txt"]
    assert sorted(p.name for p in (dest / "code").iterdir()) == ["leak.bin"]


def test_odd_names_kinds_and_modes(workspace: Workspace, tmp_path: Path) -> None:
    code = workspace.work / "code"
    names = ['a"b.py', "new\nline.py", "..\\..\\x.txt", "git~1", "ünlü.py", " lead", "-x", "a\\b"]
    for name in names:
        (code / name).write_text(name)
    (code / os.fsdecode(b"latin-\xe9.py")).write_text("latin")
    (code / "run.sh").write_text("#!/bin/sh\n")
    (code / "run.sh").chmod(0o755)
    (code / "inner.py").symlink_to("run.sh")
    os.mkfifo(code / "pipe")
    sha, changed, _ = workspace.commit(1, [])
    assert len(changed) == len(names) + 3
    dest = tmp_path / "out"
    assert tree.checkout(workspace.git_dir, sha, dest) == []
    for name in names:
        assert (dest / "code" / name).read_text() == name
    assert os.access(dest / "code/run.sh", os.X_OK) and not (dest / "code/pipe").exists()
    assert (dest / "code/inner.py").read_text() == "#!/bin/sh\n"


def test_removed_files_and_empty_turns(workspace: Workspace) -> None:
    (workspace.work / "code/a.py").write_text("1")
    workspace.commit(1, [])
    (workspace.work / "code/a.py").unlink()
    _, changed, _ = workspace.commit(2, [])
    assert changed == ["code/a.py"]
    _, changed, _ = workspace.commit(3, [])
    assert changed == []


def test_a_relative_run_folder(
    workspace: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (workspace.work / "code/a.py").write_text("1")
    sha, _, _ = workspace.commit(1, [])
    monkeypatch.chdir(tmp_path)
    checkout(Path("run"), sha, tmp_path / "out")
    assert (tmp_path / "out/code/a.py").read_text() == "1"


def test_mask_bytes() -> None:
    assert mask_bytes(b"a T b T", ["T", ""]) == (f"a {MASK} b {MASK}".encode(), 2)
