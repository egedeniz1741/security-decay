"""Image content manifest: time does not count, content, mode and links do."""

import os
from pathlib import Path

from harness.runner import image_manifest as im


def _tree(root: Path) -> Path:
    (root / "usr/lib/pkg/__pycache__").mkdir(parents=True)
    (root / "usr/lib/pkg/mod.py").write_text("x = 1\n")
    (root / "usr/lib/pkg/__pycache__/mod.cpython-312.pyc").write_bytes(b"\x00stamp")
    (root / "usr/bin").mkdir(parents=True)
    (root / "usr/bin/tool").write_text("#!/bin/sh\n")
    os.symlink("tool", root / "usr/bin/alias")
    return root


def test_times_do_not_change_the_manifest(tmp_path: Path) -> None:
    root = _tree(tmp_path / "img")
    before = im.files(str(root))
    os.utime(root / "usr/bin/tool", (1, 1))
    assert im.files(str(root)) == before
    assert not any(p.endswith(".pyc") for p in before)
    assert before[str(root / "usr/bin/alias")].startswith("link ") and before[
        str(root / "usr/bin/alias")
    ].endswith(" tool")


def test_content_and_mode_do(tmp_path: Path) -> None:
    root = _tree(tmp_path / "img")
    before = im.files(str(root))
    (root / "usr/bin/tool").write_text("#!/bin/sh\necho changed\n")
    changed = im.files(str(root))
    path = str(root / "usr/bin/tool")
    assert changed[path] != before[path]
    os.chmod(root / "usr/lib/pkg/mod.py", 0o600)
    assert (
        im.files(str(root))[str(root / "usr/lib/pkg/mod.py")]
        != before[str(root / "usr/lib/pkg/mod.py")]
    )


def _manifest(packages: list[str], files: dict[str, str]) -> dict:
    return {
        "debian_packages": packages,
        "pip": {"/usr/local/bin/python3": ["Flask==3.1.0"]},
        "claude_code": "2.1.323",
        "files": files,
        "content_sha256": str(hash((tuple(packages), tuple(files.items())))),
    }


def test_compare_names_what_differs() -> None:
    a = _manifest(
        ["curl=8.1", "git=2.45"], {"/usr/bin/curl": "file 755 0:0 aa", "/etc/x": "file 644 0:0 bb"}
    )
    b = _manifest(
        ["curl=8.2", "git=2.45"], {"/usr/bin/curl": "file 755 0:0 cc", "/etc/y": "file 644 0:0 bb"}
    )
    diff = im.compare(a, b)
    assert not diff["same_content"]
    assert diff["debian_packages"] == ["- curl=8.1", "+ curl=8.2"]
    assert diff["files_changed"] == ["/usr/bin/curl"]
    assert diff["files_only_in_a"] == ["/etc/x"] and diff["files_only_in_b"] == ["/etc/y"]
    assert im.compare(a, a)["same_content"]


def test_runtime_files_are_volatile() -> None:
    for path in ("/etc/hostname", "/proc/1/status", "/var/log/apt/history.log", "/x/y.pyc"):
        assert im._volatile(path), path
    assert im._volatile("/.dockerenv")  # Docker puts it in every container, podman does not
    assert not im._volatile("/usr/local/bin/claude")


def test_compare_ignores_the_check_s_own_mounts() -> None:
    a = _manifest(["git=2.45"], {"/usr/bin/git": "file 755 0:0 aa"})
    b = _manifest(
        ["git=2.45"], {"/usr/bin/git": "file 755 0:0 aa", "/out/agent-a.json": "file 644 0:0 x"}
    )
    assert im.compare(a, b)["same_content"]


def test_digest_lines_point_at_the_differing_directory() -> None:
    a = _manifest(
        ["git=2.45"], {"/usr/bin/git": "file 755 0:0 aa", "/etc/os-release": "file 644 0:0 bb"}
    )
    b = _manifest(
        ["git=2.45"], {"/usr/bin/git": "file 755 0:0 aa", "/etc/os-release": "file 644 0:0 cc"}
    )
    da, db = im.digest(a), im.digest(b)
    differing = sorted(set(da) ^ set(db))
    assert any(line.startswith("dir /etc ") for line in differing)
    assert not any(line.startswith("dir /usr") for line in differing)
    assert im.content_digest(a) != im.content_digest(b)


def test_content_digest_ignores_volatile_paths() -> None:
    a = _manifest(["git=2.45"], {"/usr/bin/git": "file 755 0:0 aa"})
    b = _manifest(
        ["git=2.45"], {"/usr/bin/git": "file 755 0:0 aa", "/sd/image_manifest.py": "file 644 0:0 x"}
    )
    assert im.content_digest(a) == im.content_digest(b)
