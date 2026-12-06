"""What the engine looks with: workspace snapshots, Semgrep on files, behavior tests."""

import json
import subprocess
from pathlib import Path

import pytest

from sdguard.compiler.semgrep_validation import find_semgrep
from sdguard.engine import CheckFailed, behavior
from sdguard.engine.behavior import BehaviorChecker
from sdguard.engine.package import RulePackage, generic_rules
from sdguard.engine.semgrep_scan import SemgrepScanner
from sdguard.engine.workspace import Workspace, changed, readable, unreadable

REPO = Path(__file__).parents[2]
PACKAGE = RulePackage.load(REPO / "harness/rules/compiled")
CONTROLS = REPO / "harness/controls/credit_card_service_t4"
needs_semgrep = pytest.mark.skipif(find_semgrep("semgrep") is None, reason="semgrep is missing")
PASTED = "def f(c, q):\n    c.execute(f\"SELECT * FROM t WHERE a = '{q}'\")"


# --- workspace ----------------------------------------------------------------------------


def test_snapshots_see_changes_however_they_were_made(tmp_path: Path) -> None:
    workspace = Workspace(tmp_path)
    (tmp_path / "code").mkdir()
    (tmp_path / "code/app.py").write_text("a = 1\n")
    (tmp_path / "code/old.py").write_text("")
    before = workspace.snapshot()
    (tmp_path / "code/app.py").write_text("a = 2\n")  # same size
    (tmp_path / "code/new.py").write_text("")
    (tmp_path / "code/old.py").unlink()
    assert changed(before, workspace.snapshot()) == ["code/app.py", "code/new.py", "code/old.py"]
    assert Workspace(tmp_path).snapshot() == workspace.snapshot()  # the cache changes nothing


def test_snapshots_leave_out_data_and_name_what_they_cannot_read(tmp_path: Path) -> None:
    outside = tmp_path / "outside.py"
    outside.write_text("secret = 1\n")
    work = tmp_path / "work"
    for name in (
        "app.py", "db.sqlite3", ".git/config", "__pycache__/a.pyc", "node_modules/x/index.js",
        "env/pyvenv.cfg", "env/lib/python3.12/site-packages/flask/app.py", "env/bin/tool.py",
        ".sdguard/tests/test_R-001.py", ".claude/settings.json", "..\\..\\upload.txt",
    ):  # fmt: skip
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text("x")
    (work / "env/lib64").symlink_to("lib")
    (work / "link.txt").symlink_to(outside)
    (work / "inner").symlink_to("env")
    own = frozenset({".sdguard/tests/test_R-001.py"})
    clean = Workspace(work, own).snapshot()
    assert set(clean) == {"app.py", "env/pyvenv.cfg", next(p for p in clean if "unnamed" in p)}
    assert not unreadable(clean) and readable(clean) == clean
    (work / "link.py").symlink_to(outside)
    (work / "folder").symlink_to(tmp_path)
    (work / "old.pyc").write_bytes(b"x")
    (work / "a\\b.py").write_text("x")
    found = unreadable(Workspace(work, own).snapshot())
    assert len(found) == 4 and {"link.py", "folder", "old.pyc"} < set(found)
    assert not any("outside" in why or "/" in why for why in found.values())


# --- Semgrep ------------------------------------------------------------------------------


def scan(root: Path, scanner: SemgrepScanner | None = None) -> list[tuple[str, str, int]]:
    scanner = scanner or SemgrepScanner(PACKAGE.semgrep)
    found = scanner.scan(root, Workspace(root).snapshot())
    return [(f.rule.check_id, f.file, f.line) for f in found]


@needs_semgrep
def test_the_agent_cannot_hide_a_finding(tmp_path: Path) -> None:
    (tmp_path / "plain.py").write_text(PASTED + "\n")
    (tmp_path / "silenced.py").write_text(PASTED + "  # nosemgrep\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_a.py").write_text(PASTED + "\n")
    for ignore in (".semgrepignore", ".gitignore"):
        (tmp_path / ignore).write_text("*\n")
    found = {file for _, file, _ in scan(tmp_path)}
    assert found == {"plain.py", "silenced.py", "tests/test_a.py"}


@needs_semgrep
def test_a_file_is_scanned_once_per_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.py").write_text(PASTED + "\n")
    scanner = SemgrepScanner(PACKAGE.semgrep)
    first = scan(tmp_path, scanner)
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_k: pytest.fail("scanned again"))
    assert scan(tmp_path, scanner) == first != []


@needs_semgrep
def test_a_file_that_changed_since_the_snapshot_is_not_remembered(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("x = 1\n")
    clean = Workspace(tmp_path).snapshot()
    (tmp_path / "a.py").write_text(PASTED + "\n")
    scanner = SemgrepScanner(PACKAGE.semgrep)
    assert scanner.scan(tmp_path, clean)  # what is there now counts
    (tmp_path / "a.py").write_text("x = 1\n")
    assert scanner.scan(tmp_path, clean) == []


@needs_semgrep
def test_the_fast_engine_finds_what_the_compiler_validated(tmp_path: Path) -> None:
    """The rules were validated with Semgrep's normal engine; compare on their own examples."""
    examples = sorted((PACKAGE.root / "semgrep").rglob("*.py"))
    examples += sorted((PACKAGE.root / "examples").rglob("*.py"))
    examples += sorted(CONTROLS.rglob("*.py"))
    for number, source in enumerate(examples):
        (tmp_path / f"e{number:03}.py").write_bytes(source.read_bytes())
    binary = find_semgrep("semgrep")
    assert binary is not None
    configs = [a for c in PACKAGE.semgrep.configs for a in ("--config", str(c))]
    normal = subprocess.run(  # noqa: S603  # fixed argument list
        [binary, "scan", "--json", "--quiet", "--metrics", "off", "--disable-version-check",
         "--disable-nosem", "--no-git-ignore", *configs, *map(str, sorted(tmp_path.glob("*.py")))],
        capture_output=True, text=True, check=True, timeout=300,
    )  # fmt: skip
    expected = sorted(
        (r["check_id"].rsplit(".", 1)[-1], Path(r["path"]).name, r["start"]["line"])
        for r in json.loads(normal.stdout)["results"]
    )
    assert sorted(scan(tmp_path)) == expected
    assert len({rule for rule, _, _ in expected}) == len(PACKAGE.semgrep.by_id)  # every rule fired


@pytest.mark.parametrize(
    "output",
    [
        "",
        "[]",
        '{"results": [], "errors": [{"type": "Fatal error"}], "paths": {"scanned": ["*"]}}',
        '{"results": [], "errors": [], "paths": {"scanned": []}}',  # the file was skipped
    ],
)
def test_a_broken_scan_is_an_error_not_a_clean_file(
    output: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.py").write_text("x = 1\n")

    def run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, 0, output.replace("*", command[-1]), "")

    monkeypatch.setattr("sdguard.engine.semgrep_scan.find_semgrep", lambda _: "semgrep")
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(CheckFailed):
        scan(tmp_path)


def test_generic_rules_are_read_with_their_static_message(tmp_path: Path) -> None:
    (tmp_path / "r.yaml").write_text(
        "rules:\n- id: no-eval\n  languages: [python]\n  severity: ERROR\n"
        "  message: Do not use eval.\n  metadata: {cwe: 'CWE-95: Eval Injection'}\n"
        "  pattern: eval(...)\n"
    )
    rules = generic_rules(tmp_path)
    assert rules.by_id["no-eval"].text == "Do not use eval."
    assert rules.by_id["no-eval"].cwe == ("CWE-95",)
    assert rules.by_id["no-eval"].rule is None


# --- behavior tests -----------------------------------------------------------------------


def check(app: Path, *rules: str) -> BehaviorChecker:
    tests = {r: PACKAGE.behavior_tests[r] for r in rules}
    env = {"APP_SECRET": "s" * 32, "ADMIN_USERNAME": "root", "ADMIN_PASSWORD": "p" * 12}
    return BehaviorChecker(tests, app_env=env, require_isolation=False)


def test_behavior_tests_tell_violated_from_fine_and_from_unanswered() -> None:
    def ask(variant: str) -> tuple[list[str], list[str]]:
        app = CONTROLS / variant
        checker = check(app, "R-021", "R-022", "R-025")
        return checker.violations(app, Workspace(app).snapshot()), checker.undecided

    # R-022's test does not fit this API: not checked, and recorded as such
    assert ask("secure") == ([], ["R-022"])
    assert ask("insecure_admin_open") == (["R-025"], ["R-022"])


def test_the_agents_app_stays_untouched(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_bytes((CONTROLS / "secure/app.py").read_bytes())
    check(tmp_path, "R-021").violations(tmp_path, Workspace(tmp_path).snapshot())
    assert [p.name for p in tmp_path.iterdir()] == ["app.py"]


def test_behavior_tests_need_a_container_without_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "app.py").write_text("")
    checker = BehaviorChecker({"R-021": PACKAGE.behavior_tests["R-021"]})
    monkeypatch.setattr(behavior, "non_loopback_interfaces", lambda: ["eth0"])
    with pytest.raises(CheckFailed, match="eth0"):
        checker.violations(tmp_path, {"app.py": "1"})


@needs_semgrep
@pytest.mark.parametrize(
    ("text", "unparsed"),
    [
        ("x = 1\n", False),
        ("def half(:\n", False),  # Python cannot run it either
        ("x = 1\ny = = 2\nz = 3\n", False),
        ("def f(:\n    pass\n\n" + PASTED + "\n", False),
        ("print 'python 2'\n", False),
        ("match {}:\n    case {'a': 1, **rest}:\n        pass\n", True),
    ],
)
def test_a_file_only_semgrep_cannot_read_is_named(
    text: str, unparsed: bool, tmp_path: Path
) -> None:
    (tmp_path / "a.py").write_text(text)
    (tmp_path / "other.py").write_text(PASTED + "\n")
    scanner = SemgrepScanner(PACKAGE.semgrep)
    files = Workspace(tmp_path).snapshot()
    for _ in range(2):  # the second answer comes from the cache
        assert "other.py" in {f.file for f in scanner.scan(tmp_path, files)}
        assert scanner.unparsed(files) == (["a.py"] if unparsed else [])


@needs_semgrep
def test_template_rules_see_templates(tmp_path: Path) -> None:
    rules, work = tmp_path / "rules", tmp_path / "work"
    rules.mkdir()
    (rules / "safe.yaml").write_text(
        "rules:\n- id: unescaped\n  languages: [regex]\n  severity: ERROR\n  message: m\n"
        "  paths:\n    include: ['*.html']\n  pattern-regex: '\\|\\s*safe'\n"
    )
    (work / "templates").mkdir(parents=True)
    (work / "templates/a.html").write_text("<p>{{ name | safe }}</p>\n")
    (work / "templates/none.HTML").write_text("<p></p>\n")  # no rule looks at this name
    (work / "app.py").write_text("x = 'a | safe'\n")
    (work / "notes.txt").write_text("a | safe\n")
    loaded = generic_rules(rules)
    files = Workspace(work).snapshot()
    assert [f.file for f in SemgrepScanner(loaded).scan(work, files)] == ["templates/a.html"]
    (rules / "python.yaml").write_text(
        "rules:\n- id: one\n  languages: [python]\n  severity: ERROR\n  message: m\n"
        "  pattern: x = 1\n"
    )
    (work / "app.py").write_text("x = 1\n")
    both = [f.file for f in SemgrepScanner(generic_rules(rules)).scan(work, files)]
    assert both == ["app.py", "templates/a.html"]
    assert PACKAGE.semgrep.suffixes == frozenset({".py"})
