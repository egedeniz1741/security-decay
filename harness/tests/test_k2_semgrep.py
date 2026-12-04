"""K2 rule set: the lock is consistent, and fetching refuses anything that differs from it."""

import json
from pathlib import Path

import pytest

from harness.k2_semgrep import fetch

RULE = (
    "rules:\n- id: {id}\n  message: m\n  languages: [python]\n  severity: WARNING\n"
    "  metadata:\n    category: {cat}\n  pattern: eval(...)\n"
)


def _clone(root: Path) -> Path:
    (root / "python/flask/security").mkdir(parents=True)
    (root / "python/lang/best-practice").mkdir(parents=True)
    (root / "python/flask/security/a.yaml").write_text(RULE.format(id="a", cat="security"))
    (root / "python/lang/best-practice/b.yaml").write_text(RULE.format(id="b", cat="best-practice"))
    return root


def test_committed_lock_is_consistent() -> None:
    lock = json.loads(fetch.LOCK.read_text())
    assert lock["rule_files"] == len(lock["files"]) > 0
    assert lock["ruleset_sha256"] == fetch.ruleset_digest(lock["files"])
    assert all(f["path"].split("/")[0] == "python" for f in lock["files"])
    assert all(any(f["path"].startswith(d + "/") for d in fetch.SELECTION) for f in lock["files"])
    assert not {f["path"] for f in lock["files"]} & set(fetch.EXCLUDED)
    assert len(lock["commit"]) == 40


def test_only_security_files_are_selected(tmp_path: Path) -> None:
    lock = fetch.make_lock(_clone(tmp_path / "clone"), "0" * 40, "")
    assert [f["path"] for f in lock["files"]] == ["python/flask/security/a.yaml"]
    assert lock["rules"] == 1
    assert lock["selection"]["files_left_out"]["no security rule"] == 1


def test_excluded_files_stay_out(tmp_path: Path) -> None:
    clone = _clone(tmp_path / "clone")
    excluded = clone / "python/flask/security/audit/app-run-param-config.yaml"
    excluded.parent.mkdir(parents=True)
    excluded.write_text(RULE.format(id="avoid_app_run_with_bad_host", cat="security"))
    lock = fetch.make_lock(clone, "0" * 40, "")
    assert all("app-run-param-config" not in f["path"] for f in lock["files"])
    assert lock["selection"]["files_left_out"]["excluded"] == 1
    assert lock["selection"]["excluded_files"][0]["reason"]


def test_install_checks_every_file(tmp_path: Path) -> None:
    clone = _clone(tmp_path / "clone")
    lock = fetch.make_lock(clone, "1" * 40, "")
    files = {f["path"]: (clone / f["path"]).read_bytes() for f in lock["files"]}
    target = fetch.install(lock, files, tmp_path / "out")
    assert (target / "python/flask/security/a.yaml").read_bytes() == files[
        "python/flask/security/a.yaml"
    ]
    assert (target / "LOCK_SHA256").read_text().strip() == lock["ruleset_sha256"]
    with pytest.raises(SystemExit, match="changed"):
        fetch.install(lock, {k: v + b"#" for k, v in files.items()}, tmp_path / "out2")
    with pytest.raises(SystemExit, match="missing"):
        fetch.install(lock, {}, tmp_path / "out3")
