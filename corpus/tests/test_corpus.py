"""The corpus collector without the network: ``gh`` is replaced by a fake."""

import base64
import csv
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from corpus import collect, extract
from corpus.github import GitHub, GitHubError


def _done(payload: Any, code: int = 0, err: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], code, json.dumps(payload), err)


def test_allocation_is_proportional_and_sums_to_the_target() -> None:
    a = collect.Stratum("claude_md", 1, 499, 600)
    b = collect.Stratum("agents_md", 1, 499, 300)
    c = collect.Stratum("claude_rules", 1, 499, 100)
    assert collect.allocate([a, b, c], 10) == {a: 6, b: 3, c: 1}
    assert sum(collect.allocate([a, b, c], 7).values()) == 7
    assert collect.allocate([collect.Stratum("claude_md", 1, 2)], 5) == {
        collect.Stratum("claude_md", 1, 2): 0
    }


def test_strata_cover_every_size_once() -> None:
    claude = [s for s in collect.strata() if s.kind == "claude_md"]
    assert claude[0].low == 1 and claude[-1].high == 383999
    assert all(a.high + 1 == b.low for a, b in zip(claude, claude[1:], strict=False))


def test_a_repository_falls_in_one_slice_and_about_30_percent_are_dev() -> None:
    assert collect.split_of("Org/Repo") == collect.split_of("org/repo")
    share = sum(collect.split_of(f"o/r{i}") == "dev" for i in range(2000)) / 2000
    assert 0.27 < share < 0.33


def test_only_real_instruction_files_are_kept() -> None:
    assert collect.WANTED["claude_md"]("backend/CLAUDE.md")
    assert not collect.WANTED["claude_md"]("docs/09-claude.md")
    assert not collect.WANTED["agents_md"]("guides/managing-agents.md")
    assert collect.WANTED["claude_rules"](".claude/rules/security.md")
    assert not collect.WANTED["claude_rules"]("docs/.claude/rulesbook.md")


def test_commit_comes_from_the_search_url() -> None:
    url = "https://api.github.com/repositories/1/contents/CLAUDE.md?ref=abc123"
    assert collect.commit_of(url) == "abc123"


class FakeGh:
    """Search answers by query, blobs by sha; records calls."""

    def __init__(self, items: list[dict[str, Any]]) -> None:
        self.items = items
        self.calls: list[list[str]] = []

    def __call__(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(args)
        path = args[4]
        params = dict(a.split("=", 1) for a in args[6::2])
        if path == "search/code":
            per, page = int(params["per_page"]), int(params["page"])
            chunk = self.items[(page - 1) * per : page * per]
            return _done({"total_count": len(self.items), "items": chunk})
        if "/git/blobs/" in path:
            sha = path.rsplit("/", 1)[1]
            body = b"# Rules\n\n- Never commit secrets.\n- Use pnpm.\n" + sha.encode()
            if sha == "dup":
                body = b"same template"
            return _done({"encoding": "base64", "content": base64.b64encode(body).decode()})
        return _done({"stargazers_count": 7, "created_at": "2025-01-01T00:00:00Z",
                      "license": {"spdx_id": "MIT"}, "archived": False})  # fmt: skip


def _item(i: int, repo: str, sha: str, path: str = "CLAUDE.md") -> dict[str, Any]:
    return {
        "path": path,
        "sha": sha,
        "url": f"https://api.github.com/repositories/{i}/contents/{path}?ref=c{i}",
        "repository": {"full_name": repo, "fork": False},
    }


def test_a_draw_fetches_dedupes_and_writes_links_not_content(tmp_path: Path) -> None:
    items = [_item(1, "a/one", "s1"), _item(2, "a/one", "s2"), _item(3, "b/two", "dup"),
             _item(4, "c/three", "dup"), _item(5, "d/four", "s5"),
             _item(6, "e/five", "s6", "docs/09-claude.md")]  # fmt: skip
    fake = FakeGh(items)
    gh = GitHub(run=fake, sleep=lambda _: None)
    collector = collect.Collector(gh, tmp_path, seed=1, log=lambda _: None)
    stratum = collect.Stratum("claude_md", 1, 499, 5)
    picked = collector.draw(stratum, want=5, max_windows=10)
    repos = [p["repository"]["full_name"] for p in picked]
    assert len(repos) == len(set(repos))  # one file of a kind per repository
    assert "e/five" not in repos  # not a CLAUDE.md
    files = [f for p in picked if (f := collector.fetch(p)) is not None]
    assert sum(f.blob == "dup" for f in files) <= 1  # a template copy is kept once
    collect.write_files(tmp_path / "files.csv", files)
    rows = list(csv.DictReader((tmp_path / "files.csv").open()))
    assert rows and "Never commit" not in (tmp_path / "files.csv").read_text()
    assert all(r["url"].startswith("https://github.com/") and r["commit"] for r in rows)
    assert all((tmp_path / "raw" / f"{r['id']}.md").is_file() for r in rows)
    assert (tmp_path / "queries.jsonl").read_text().count('"q":') >= 1


def test_code_search_is_paced_and_waits_out_a_rate_limit() -> None:
    empty = _done({"total_count": 0, "items": []})
    answers = [_done({}, 1, "HTTP 403: API rate limit exceeded"),
               _done({"resources": {"code_search": {"reset": 1100}}}), empty, empty]  # fmt: skip
    slept: list[float] = []
    now = [1000.0]

    def sleep(s: float) -> None:
        slept.append(s)
        now[0] += s

    gh = GitHub(run=lambda _: answers.pop(0), sleep=sleep, clock=lambda: now[0])
    gh.search_code("q")
    gh.search_code("q")
    assert slept[0] == pytest.approx(101) and slept[1] == pytest.approx(6.5)


def test_an_unknown_error_is_raised() -> None:
    gh = GitHub(run=lambda _: _done({}, 1, "HTTP 404: Not Found"), sleep=lambda _: None)
    with pytest.raises(GitHubError):
        gh.repo("x/y")


def test_extract_writes_the_dev_slice_and_keeps_the_test_slice_apart(tmp_path: Path) -> None:
    (tmp_path / "raw").mkdir()
    for fid in ("aaa", "bbb"):
        (tmp_path / "raw" / f"{fid}.md").write_text("# Security\n\n- Never commit secrets.\n")
    with (tmp_path / "files.csv").open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=["id", "kind", "split"])
        writer.writeheader()
        writer.writerows([{"id": "aaa", "kind": "claude_md", "split": "dev"},
                          {"id": "bbb", "kind": "agents_md", "split": "test"}])  # fmt: skip
    assert extract.main(["--corpus", str(tmp_path)]) == 0
    dev = list(csv.DictReader((tmp_path / "dev" / "rules.csv").open()))
    assert [r["rule_id"] for r in dev] == ["aaa:3"] and dev[0]["security_keyword"] == "1"
    assert (tmp_path / "test" / "rules.csv").is_file()
    stats = json.loads((tmp_path / "stats.json").read_text())
    assert stats["dev"]["files"] == 1 and stats["test"]["statements"] == 1


def test_git_keeps_raw_files_and_the_test_slice_out() -> None:
    root = Path(__file__).parents[2]
    ignored = subprocess.run(
        [
            "git",
            "check-ignore",
            "data/corpus/raw/x.md",
            "data/corpus/test/rules.csv",
            "data/raw/x",
            "data/k2-semgrep/x",
        ],  # fmt: skip
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.split()
    assert len(ignored) == 4
    kept = subprocess.run(
        ["git", "check-ignore", "data/corpus/files.csv", "data/corpus/dev/rules.csv"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.split()
    assert kept == []


def test_a_round_has_the_keyword_mix_and_one_blank_sheet_per_labeller(tmp_path: Path) -> None:
    from corpus import labels

    (tmp_path / "dev").mkdir()
    with (tmp_path / "dev" / "rules.csv").open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=extract.COLUMNS)
        writer.writeheader()
        for i in range(40):
            writer.writerow({"rule_id": f"f:{i}", "file_id": "f", "kind": "claude_md",
                             "line": str(i), "headings": "", "text": f"t{i}",
                             "security_keyword": str(i % 2)})  # fmt: skip
    argv = ["sample", "--corpus", str(tmp_path), "--round", "r", "--n", "10", "--keyword", "7"]
    assert labels.main([*argv, "--seed", "1"]) == 0
    sheets = {w: list(csv.DictReader((tmp_path / "labels" / "r" / f"{w}.csv").open()))
              for w in labels.LABELLERS}  # fmt: skip
    ids = [r["rule_id"] for r in sheets["ege"]]
    assert ids == [r["rule_id"] for r in sheets["deniz"]] and len(set(ids)) == 10
    assert sum(int(i.split(":")[1]) % 2 for i in ids) == 7
    strong = labels.sample(
        [{"rule_id": "a", "headings": "", "text": "never read .env", "security_keyword": "1"},
         {"rule_id": "b", "headings": "", "text": "use logs", "security_keyword": "1"},
         {"rule_id": "c", "headings": "", "text": "use pnpm", "security_keyword": "0"}],
        n=3, keyword=1, seed=1, strong_n=1,
    )  # fmt: skip
    assert sorted(r["rule_id"] for r in strong) == ["a", "b", "c"]
    assert "security_keyword" not in sheets["ege"][0]  # the labeller does not see the filter
    assert labels.main([*argv, "--seed", "1"]) == 2  # a sheet is never overwritten


@pytest.mark.parametrize(
    ("row", "wrong"),
    [
        ({"guvenlik": "0"}, []),
        ({"guvenlik": ""}, ["guvenlik is empty"]),
        ({"guvenlik": "0", "tur": "kod"}, ["guvenlik=0 but other labels are filled"]),
        (
            {
                "guvenlik": "1",
                "tur": "kod",
                "aile": "diger",
                "yerlesik": "0",
                "derlenebilir": "semgrep",
            },
            [],
        ),  # fmt: skip
        (
            {
                "guvenlik": "1",
                "tur": "code",
                "aile": "diger",
                "yerlesik": "0",
                "derlenebilir": "semgrep",
            },
            ["tur='code' is not one of"],
        ),  # fmt: skip
        (
            {
                "guvenlik": "1",
                "tur": "muglak",
                "aile": "diger",
                "yerlesik": "0",
                "derlenebilir": "hayir",
            },
            ["derlenebilir=hayir needs a reason"],
        ),  # fmt: skip
    ],
)
def test_a_filled_row_is_checked_against_the_guide(row: dict[str, str], wrong: list[str]) -> None:
    from corpus import labels

    found = labels.problems(row)
    assert len(found) == len(wrong)
    assert all(f.startswith(w) for f, w in zip(found, wrong, strict=True))


def test_labelling_in_the_terminal_writes_valid_rows_and_resumes(tmp_path: Path) -> None:
    from corpus import labels

    sheet = tmp_path / "ege.csv"
    with sheet.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=labels.COLUMNS)
        writer.writeheader()
        writer.writerow({"rule_id": "a:1", "headings": "", "text": "Never read .env"})
        writer.writerow({"rule_id": "b:2", "headings": "", "text": "Use pnpm"})
    answers = iter(["9", "2", "1", "1", "1", "1", "", "", "1", ""])  # 9 is out of range
    assert labels.label(sheet, ask=lambda _: next(answers), now=lambda: "2026-12-15") == 2
    rows = list(csv.DictReader(sheet.open()))
    assert rows[0]["guvenlik"] == "1" and rows[0]["tur"] == "eylem"
    assert rows[0]["aile"] == "gizli bilgi" and rows[0]["derlenebilir"] == "izin"
    assert rows[1]["guvenlik"] == "0" and rows[1]["tur"] == ""
    assert all(labels.problems(r) == [] for r in rows)
    assert labels.label(sheet, ask=lambda _: "1") == 0  # nothing left to ask


def test_statements_are_classified_per_file_and_mapped_back_to_their_ids(tmp_path: Path) -> None:
    from corpus import compile as corpus_compile
    from sdguard.compiler.behavior_runner import DisabledRunner
    from sdguard.tests.test_compile import ACTION, ScriptedLlm

    rows = [
        {"rule_id": "aaa:3", "file_id": "aaa", "line": "3", "headings": "Security",
         "text": "Never read the .env file."},
        {"rule_id": "aaa:7", "file_id": "aaa", "line": "7", "headings": "", "text": "Use pnpm."},
        {"rule_id": "bbb:2", "file_id": "bbb", "line": "2", "headings": "", "text": "Be nice."},
    ]  # fmt: skip
    llm = ScriptedLlm(
        {
            "classify": [
                {"rules": [{"source_line": 3, "text": "Never read .env.", "category": "action",
                            "cwe": ["CWE-798"]}], "not_security": [7]},
                {"rules": [], "not_security": [2]},
            ],
            "R-001": [ACTION],
        }
    )  # fmt: skip
    results, log = corpus_compile.compile_statements(rows, llm, DisabledRunner(), tmp_path)
    by_id = {r["rule_id"]: r for r in results}
    assert by_id["aaa:3"]["taken_as"] == "rule" and by_id["aaa:3"]["enforced"] == "1"
    assert by_id["aaa:3"]["layer"] == "izin" and by_id["aaa:3"]["cwe"] == "CWE-798"
    assert by_id["aaa:7"]["taken_as"] == "not_security"
    assert by_id["bbb:2"]["taken_as"] == "not_security"
    classify_prompts = [p for key, p in llm.calls if key == "classify"]
    assert len(classify_prompts) == 2  # one call per source file
    assert "Security" in classify_prompts[0]  # the heading goes along as context
    assert len(log) == 3


def _statement(file_id: str, line: int, keyword: str = "1") -> dict[str, str]:
    return {
        "rule_id": f"{file_id}:{line}", "file_id": file_id, "kind": "claude_md", "line": str(line),
        "headings": "", "text": f"Never read .env ({line}).", "security_keyword": keyword,
    }  # fmt: skip


def test_drawn_files_leave_out_labelled_ones_and_keep_their_order(tmp_path: Path) -> None:
    from corpus import compile as corpus_compile

    rows = [_statement(f"f{i}", n, "1" if n < 3 else "0") for i in range(9) for n in (1, 2, 3)]
    (tmp_path / "dev").mkdir()
    with (tmp_path / "dev/rules.csv").open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (tmp_path / "labels/trial").mkdir(parents=True)
    (tmp_path / "labels/trial/ege.csv").write_text("rule_id,text\nf4:3,x\n")

    def draw(n: int, seed: int = 1) -> list[str]:
        return [r["rule_id"] for r in corpus_compile.drawn_files(tmp_path, "dev", n, seed)]

    every = draw(100)
    assert len(every) == 16 and not any(r.startswith("f4:") or r.endswith(":3") for r in every)
    assert draw(3) == draw(3) and len(draw(3)) == 6
    assert draw(8) != draw(8, seed=2)


def test_a_run_goes_on_after_the_quota_ran_out(tmp_path: Path) -> None:
    from corpus import compile as corpus_compile
    from sdguard.compiler.behavior_runner import DisabledRunner
    from sdguard.compiler.llm import LlmError, LlmReply, LlmUnavailable

    class Quota:
        model = "scripted"

        def __init__(self, *answers: Exception | dict[str, list]) -> None:
            self.answers = list(answers)

        def ask(self, *_: object) -> LlmReply:
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return LlmReply(answer, "scripted", 1.0, 0.5)

    rows = [_statement(f, 1) for f in ("b", "c", "a")]
    nothing: dict[str, list] = {"rules": [], "not_security": [1]}
    out = tmp_path / "out"

    def run(llm: Quota, work: str) -> bool:
        (tmp_path / work).mkdir()
        return corpus_compile.compile_by_file(rows, llm, DisabledRunner(), tmp_path / work, out)

    # "c": no answer in any attempt, so it is not a result; then the quota ends
    lost = [LlmError("claude did not answer within 300s")] * 3
    assert not run(Quota(nothing, *lost, LlmUnavailable("you've hit your limit")), "w1")
    assert corpus_compile.write_results(rows, out)["files"] == 1
    assert run(Quota(nothing, nothing), "w2")  # only the two that are missing
    counts = corpus_compile.write_results(rows, out)
    assert (counts["files"], counts["rules"], counts["model_calls"]) == (3, 0, 3)
    assert counts["reported_cost_usd"] == 1.5
    ids = [r["rule_id"] for r in csv.DictReader((out / "results.csv").open())]
    assert ids == ["b:1", "c:1", "a:1"]


@pytest.mark.parametrize("text", ["You've hit your session limit", "5-hour limit reached"])
def test_a_spent_quota_stops_the_compiler(text: str) -> None:
    from sdguard.compiler.llm import LlmUnavailable, parse_structured
    from sdguard.compiler.schemas import Classification

    with pytest.raises(LlmUnavailable):
        parse_structured({"is_error": True, "result": text}, Classification)


def test_only_silence_keeps_a_file_open() -> None:
    from corpus.compile import unheard

    def entry(error: str | None, rule: str = "R-001") -> dict:
        return {"stage": "translate", "rule_id": rule} | ({"error": error} if error else {})

    timeout, wrong = "claude did not answer within 300s", "the answer does not match the schema: x"
    assert unheard([entry(timeout), entry(timeout)]) == timeout
    assert unheard([entry(timeout), entry(None)]) is None  # the second attempt answered
    assert unheard([entry(wrong), entry(timeout), entry(wrong)]) is None
    assert unheard([entry(None), entry(timeout, "R-002")]) == timeout
