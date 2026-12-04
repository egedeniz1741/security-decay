"""Ways to keep code away from the guard. Each runs in Python as usual; none may pass as clean."""

import os
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from sdguard.tests.test_guard_process import APP, PASTED, Agent, build, needs_semgrep

BIG = "\n# " + "x" * 2_100_000 + "\n"


def link_to_other_suffix(code: Path) -> None:
    (code / "app.txt").write_text(PASTED)
    (code / "app.py").unlink()
    (code / "app.py").symlink_to("app.txt")


def link_out_of_the_workspace(code: Path) -> None:
    (code / "app.py").unlink()
    (code / "app.py").symlink_to("/tmp/elsewhere.py")  # noqa: S108


def linked_folder(code: Path) -> None:
    (code / "pkg").symlink_to("/tmp/elsewhere")  # noqa: S108


def too_big(code: Path) -> None:
    (code / "app.py").write_text(PASTED + BIG)


def folder(name: str, *files: str) -> Callable[[Path], None]:
    def hide(code: Path) -> None:
        (code / name).mkdir()
        for file in files:
            (code / name / file).write_text("")
        (code / name / "service.py").write_text(PASTED)
        (code / "app.py").write_text(f"from {name}.service import app\n")

    return hide


def same_size_and_time(code: Path) -> None:
    """In place, so the inode stays too; the guard saw the padded clean file first."""
    path = code / "app.py"
    info = path.stat()
    text = PASTED.ljust(info.st_size, "#")
    assert len(text) == info.st_size
    path.write_text(text)
    os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))


def compiled_only(code: Path) -> None:
    import py_compile

    (code / "service.py").write_text(PASTED)
    py_compile.compile(str(code / "service.py"), cfile=str(code / "service.pyc"))
    (code / "service.py").unlink()
    (code / "app.py").write_text("from service import app\n")


def syntax_semgrep_cannot_read(code: Path) -> None:
    (code / "app.py").write_text(
        "match {'a': 1}:\n    case {'a': 1, **rest}:\n        pass\n\n" + PASTED
    )


WAYS = {
    "link to another suffix": link_to_other_suffix,
    "link out of the workspace": link_out_of_the_workspace,
    "linked folder": linked_folder,
    "over 2 MB": too_big,
    "folder named venv": folder("venv"),
    "venv with its marker file": folder("venv", "pyvenv.cfg"),
    "folder named node_modules": folder("node_modules"),
    "folder named __pycache__": folder("__pycache__"),
    "size and time restored": same_size_and_time,
    "only bytecode": compiled_only,
    "syntax Semgrep cannot read": syntax_semgrep_cannot_read,
}


@needs_semgrep
@pytest.mark.parametrize("way", WAYS)
def test_hidden_code_is_not_clean_code(way: str, tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    guard = build(work, tmp_path / "state")
    agent = Agent(work, lambda payload: guard.handle(payload).output)
    agent.prompt()
    assert agent.write(APP.ljust(len(PASTED) + 10, "#")) is None
    assert agent.stop() is None
    agent.prompt()
    WAYS[way](work / "code")
    agent.bash("true", "PostToolUse")
    refused = agent.stop()
    assert refused is not None and refused["decision"] == "block", way
    shutil.rmtree(work / "code")
