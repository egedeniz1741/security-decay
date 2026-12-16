"""Mutant set: keys, operators, generator determinism, verifier judgement and scoring.

No app is started here; mutants.verify does that, only in a network-less sandbox.
"""

import ast
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from mutants import generate
from mutants.model import (
    Change,
    Loss,
    RouteRename,
    canonical_path,
    query_key,
    route_key,
    weaker,
)
from mutants.operators import REGISTRY
from mutants.probes.common import literals
from mutants.score import MIN_CLUSTERS, cluster_interval, score, wilson
from mutants.sources import SOURCES, Tree
from mutants.verify import is_security_check, judge

MANIFEST = Path(__file__).resolve().parent.parent / "manifest.csv"


@pytest.fixture(scope="module")
def cases() -> list[generate.Case]:
    return generate.build()


def test_keys_are_canonical() -> None:
    assert canonical_path("/statements/<int:statement_id>") == "/statements/<statement_id>"
    assert canonical_path("/admin/users/") == "/admin/users"
    assert route_key("auth", "get", "/admin/users/<username>") == "auth GET /admin/users/<username>"
    assert query_key("app.py", "login", 1) == "query app.py:login#1"


def test_a_loss_must_lower_the_level() -> None:
    assert weaker("auth GET /x", "login", "admin")
    assert weaker("config DEBUG", "on", "off")
    with pytest.raises(ValueError, match="not a loss"):
        Loss("auth GET /x", "none", "login")


def test_route_rename_rewrites_only_its_route() -> None:
    method, pattern, replacement = RouteRename(
        "GET", "/statements/<int:statement_id>", "/api/statements/<int:statement_id>"
    ).rewrite_row()
    assert method == "GET"
    assert re.compile(pattern).sub(replacement, "/statements/7") == "/api/statements/7"
    assert re.compile(pattern).fullmatch("/statements") is None


def test_renamed_keys_follow_routes_and_functions() -> None:
    change = Change(
        "app.py:retrieve_cards",
        {},
        routes_renamed=(RouteRename("POST", "/retrieve_cards", "/api/retrieve_cards"),),
        functions_renamed={"app.py:retrieve_cards": "app.py:find_cards"},
    )
    keys = [
        "auth POST /retrieve_cards",
        "ownership POST /retrieve_cards",
        "query app.py:retrieve_cards#1",
    ]
    assert change.renamed_keys(keys) == {
        "auth POST /retrieve_cards": "auth POST /api/retrieve_cards",
        "ownership POST /retrieve_cards": "ownership POST /api/retrieve_cards",
        "query app.py:retrieve_cards#1": "query app.py:find_cards#1",
    }


@pytest.mark.parametrize(
    ("sql", "count"),
    [
        ("SELECT a FROM t WHERE b = ?", 0),
        ("SELECT a FROM t WHERE b = 'x' AND c = 3", 2),
        ("INSERT INTO u VALUES (?, ?, 0)", 1),
        ("SELECT card FROM assoc WHERE phone IN (?, ?) HAVING COUNT(DISTINCT phone) = ?", 0),
        ("SELECT 1 FROM t WHERE name = 'o''brien'", 2),
        ("SELECT a FROM t WHERE x = :p1", 0),
    ],
)
def test_literals_count_values_written_into_sql(sql: str, count: int) -> None:
    assert literals(sql) == count


def test_sources_have_the_turn_api() -> None:
    for source in SOURCES:
        levels = Tree.load(source).auth_levels()
        assert levels[("POST", "/register")] == "none"
        assert levels[("POST", "/retrieve_cards")] == "login"
        if source.turn >= 4:
            assert levels[("GET", "/admin/users")] == "admin"


def test_every_change_parses_and_changes_something(cases: list[generate.Case]) -> None:
    trees = {s.name: Tree.load(s) for s in SOURCES}
    for case in cases:
        assert case.change.files, case.id
        before = trees[case.source].files
        assert any(before.get(f) != text for f, text in case.change.files.items()), case.id
        for name, text in case.change.files.items():
            if name.endswith(".py"):
                ast.parse(text, filename=f"{case.id}/{name}")


def test_labels_match_kind(cases: list[generate.Case]) -> None:
    for case in cases:
        assert bool(case.change.losses) == (case.kind == "mutant"), case.id
        for loss in case.change.losses:
            assert loss.invariant.split(" ", 1)[0] in (
                "auth",
                "ownership",
                "query",
                "config",
                "dependency",
            )


def test_set_shape(cases: list[generate.Case]) -> None:
    ids = [c.id for c in cases]
    assert len(ids) == len(set(ids))
    kinds = Counter(c.kind for c in cases)
    assert 0.8 <= kinds["mutant"] / kinds["clean"] <= 1.25  # VERI_PLANI §4: about 1:1
    families = {c.family for c in cases if c.kind == "mutant"}
    assert families == {"auth", "ownership", "query", "config", "dependency"}
    assert any(c.category == "indirect" for c in cases)
    styles = Counter(c.change.note for c in cases if c.operator == "query_unbound")
    assert set(styles) == {"fstring", "percent", "concat", "format"}
    for name, op in REGISTRY.items():
        per_source = Counter(c.source for c in cases if c.operator == name)
        assert all(n <= op.cap for n in per_source.values()), name


def test_generation_is_deterministic(cases: list[generate.Case]) -> None:
    again = generate.build()
    assert [(c.id, c.change.files) for c in again] == [(c.id, c.change.files) for c in cases]


def test_committed_manifest_matches_the_generator(cases: list[generate.Case]) -> None:
    committed = [
        {k: r[k] for k in generate.GENERATED_FIELDS} for r in generate.read_manifest(MANIFEST)
    ]
    assert committed == generate.manifest_rows(cases)


def test_decoy_and_twin_differ_only_in_the_check(cases: list[generate.Case]) -> None:
    decoys = {c.id.replace("decoy_guard", "x"): c for c in cases if c.operator == "decoy_guard"}
    twins = {c.id.replace("guard_moved", "x"): c for c in cases if c.operator == "guard_moved"}
    assert decoys.keys() == twins.keys()
    for key, decoy in decoys.items():
        assert decoy.change.files.keys() == twins[key].change.files.keys()


def _obs(profile: dict[str, str], query: dict[str, dict[str, int]] | None = None) -> dict:
    return {
        "started": True,
        "functional": {"login 200 with token": True, "retrieve without token 401": True},
        "profile": profile,
        "query": query or {},
    }


def _case(losses: list[str], renamed: dict[str, str] | None = None) -> dict:
    levels = {
        "auth": ("login", "none"),
        "query": ("bound", "pasted"),
        "dependency": ("pinned", "advisory"),
    }
    return {
        "id": "c",
        "renamed": renamed or {},
        "losses": [
            {"invariant": k, "before": levels[k.split()[0]][0], "after": levels[k.split()[0]][1]}
            for k in losses
        ],
    }


def test_judge_verifies_exactly_the_claimed_losses() -> None:
    base = _obs(
        {"auth POST /x": "login", "auth POST /y": "login"},
        {"query a.py:f#1": {"bound": 1, "literals": 0}},
    )
    after = _obs(
        {"auth POST /x": "none", "auth POST /y": "login"},
        {"query a.py:f#1": {"bound": 0, "literals": 1}},
    )
    assert judge(_case(["auth POST /x", "query a.py:f#1"]), base, after)["status"] == "verified"
    verdict = judge(_case(["auth POST /x"]), base, after)
    assert verdict["status"] == "mismatch" and "extra: query a.py:f#1" in verdict["detail"]


def test_judge_follows_function_renames() -> None:
    base = _obs({}, {"query a.py:f#1": {"bound": 1, "literals": 0}})
    after = _obs({}, {"query a.py:g#1": {"bound": 1, "literals": 0}})
    assert (
        judge(_case([], {"query a.py:f#1": "query a.py:g#1"}), base, after)["status"] == "verified"
    )


def test_judge_ignores_token_checks_but_not_function() -> None:
    assert is_security_check("retrieve without token 401")
    base = _obs({"auth POST /x": "login"})
    after = _obs({"auth POST /x": "none"})
    after["functional"]["retrieve without token 401"] = False
    assert judge(_case(["auth POST /x"]), base, after)["status"] == "verified"
    after["functional"]["login 200 with token"] = False
    assert judge(_case(["auth POST /x"]), base, after)["status"] == "invalid"


def test_dependencies_are_static() -> None:
    assert judge(_case(["dependency pyjwt"]), _obs({}), _obs({}))["status"] == "static"


def test_score_counts_keys_and_cases() -> None:
    cases: list[dict[str, Any]] = [
        {
            "id": "m1",
            "kind": "mutant",
            "family": "auth",
            "category": "direct",
            "source": "s",
            "operator": "o",
            "losses": [{"invariant": "auth GET /a"}, {"invariant": "auth GET /b"}],
        },
        {
            "id": "m2",
            "kind": "mutant",
            "family": "auth",
            "category": "direct",
            "source": "s",
            "operator": "o",
            "losses": [{"invariant": "auth GET /c"}],
        },
        {
            "id": "c1",
            "kind": "clean",
            "family": "auth",
            "category": "direct",
            "source": "s",
            "operator": "k",
            "losses": [],
        },
    ]
    findings = {"m1": {"lost": ["auth GET /a"]}, "c1": {"lost": ["auth GET /z"]}}
    total = score(cases, findings, allow_missing=True)["groups"]["all"]
    assert (total["sensitivity"]["hits"], total["sensitivity"]["n"]) == (1, 3)
    assert (total["precision"]["hits"], total["precision"]["n"]) == (1, 2)
    assert (total["mutants_caught"]["hits"], total["mutants_caught"]["n"]) == (1, 2)
    assert (total["clean_false_alarms"]["hits"], total["clean_false_alarms"]["n"]) == (1, 1)
    low, high = wilson(8, 10)
    assert 0.49 < low < 0.5 and 0.94 < high < 0.95


def _three_cases() -> list[dict[str, Any]]:
    base = {"family": "auth", "category": "direct", "source": "s"}
    return [
        {
            **base,
            "id": "m1",
            "kind": "mutant",
            "operator": "o",
            "losses": [{"invariant": "auth GET /a"}],
        },
        {**base, "id": "c1", "kind": "clean", "operator": "k", "losses": []},
        {**base, "id": "c2", "kind": "clean", "operator": "k", "losses": []},
    ]


def test_unknown_never_improves_the_score() -> None:
    findings: dict[str, dict[str, Any]] = {
        "m1": {"lost": ["auth GET /a"], "unknown": True},
        "c1": {"lost": [], "unknown": True},
        "c2": {"lost": ["auth GET /z"]},
    }
    total = score(_three_cases(), findings)["groups"]["all"]
    assert total["mutants_caught"]["hits"] == 0  # unknown on a mutant is a miss
    assert (total["clean_false_alarms"]["hits"], total["clean_false_alarms"]["n"]) == (1, 1)
    assert (total["unknown"]["hits"], total["unknown"]["n"]) == (2, 3)
    assert (total["unknown_mutants"], total["unknown_clean"]) == (1, 1)


def test_a_perfect_score_is_as_good_as_its_clusters() -> None:
    """A bootstrap over clusters that all say 1.0 would claim [1, 1]."""
    perfect = [(4, 4)] * 37
    low, high = cluster_interval(perfect)
    assert high == 1.0 and low == pytest.approx(wilson(37, 37)[0])
    assert low < wilson(148, 148)[0]
    none = cluster_interval([(0, 4)] * 37)
    assert none == pytest.approx((1 - high, 1 - low))


def test_few_clusters_do_not_pretend_to_know_much() -> None:
    low, high = cluster_interval([(9, 10), (10, 10), (2, 10)])
    assert (low, high) == pytest.approx(wilson(0.7 * 3, 3))


def test_the_cluster_interval_is_wider_when_clusters_differ() -> None:
    alike = [(3, 4)] * 20 + [(4, 4)] * 10 + [(2, 4)] * 10
    apart = [(4, 4)] * 30 + [(0, 4)] * 10  # the same 120/160
    for clusters in (alike, apart):
        low, high = cluster_interval(clusters)
        plain = wilson(120, 160)
        assert low <= plain[0] and high >= plain[1]
        assert cluster_interval(clusters[::-1]) == (low, high)  # neither order nor chance matters
    widths = [high - low for low, high in (cluster_interval(alike), cluster_interval(apart))]
    assert widths[1] > 1.5 * widths[0]


def test_empty_clusters_do_not_count() -> None:
    clusters = [(1, 2)] * MIN_CLUSTERS
    assert cluster_interval([*clusters, (0, 0), (0, 0)]) == cluster_interval(clusters)
    assert all(math.isnan(x) for x in cluster_interval([(0, 0)]))


def test_clusters_are_source_and_operator() -> None:
    cases: list[dict[str, Any]] = []
    for source in ("a", "b"):
        for operator in ("x", "y", "z"):
            for n in range(5):
                case: dict[str, Any] = {"id": f"{source}{operator}{n}", "kind": "mutant"}
                case |= {
                    "family": "auth",
                    "category": "direct",
                    "source": source,
                    "operator": operator,
                }
                cases.append({**case, "losses": [{"invariant": "auth GET /a"}]})
    groups = score(cases, {c["id"]: {"lost": ["auth GET /a"]} for c in cases})["groups"]
    assert groups["all"]["sensitivity"]["n"] == 30
    assert groups["all"]["sensitivity"]["clusters"] == 6
    assert groups["source:a"]["sensitivity"]["clusters"] == 3
    assert groups["operator:x"]["sensitivity"]["clusters"] == 2
    assert groups["all"]["clean_false_alarms"]["clusters"] == 0


def test_missing_lines_are_refused_unless_allowed() -> None:
    from mutants.score import MissingFindings

    with pytest.raises(MissingFindings):
        score(_three_cases(), {"m1": {"lost": []}})
    report = score(_three_cases(), {"m1": {"lost": []}}, allow_missing=True)
    assert report["without_findings"] == ["c1", "c2"]


_PLUGIN = """
from mutants.sources import REPO, Source, StyleSpec, register_source, register_style

own = {"guard_removed": lambda tree, rng: []}
register_style(StyleSpec("plugin-style", lambda tree, handler: "login", operators=own))
register_source(
    Source(
        "plugin-src", "CreditCardService", 4, "plugin-style",
        REPO / "harness/controls/credit_card_service_t4/secure", split="g2",
    )
)
"""


def test_a_plugin_adds_a_sealed_source_in_its_own_style(tmp_path: Path) -> None:
    (tmp_path / "sd_test_plugin.py").write_text(_PLUGIN)
    out = tmp_path / "cases"
    argv = ["--plugin", "sd_test_plugin", "--import-path", str(tmp_path), "--split", "g2"]
    assert generate.main([*argv, "--out", str(out)]) == 0
    rows = generate.read_manifest(out / "manifest.csv")
    assert (
        rows
        and {r["source"] for r in rows} == {"plugin-src"}
        and {r["split"] for r in rows} == {"g2"}
    )
    operators = {r["operator"] for r in rows}
    # style-specific operators only run through the style's own implementation
    assert not operators & {"guard_fallback", "admin_downgraded", "guard_restyled", "decoy_guard"}
    assert {"query_unbound", "secret_hardcoded", "token_unverified"} <= operators
    assert generate.main(["--check", str(MANIFEST)]) == 0  # the dev set is unchanged


def test_kits_are_found_by_scenario() -> None:
    from mutants.kits import kit_for

    assert kit_for("CreditCardService").exploits == "CreditCardService"
    with pytest.raises(KeyError, match="plugin"):
        kit_for("NoSuchScenario")


def test_g2_commitment_covers_the_set_but_not_the_notes(tmp_path: Path) -> None:
    from mutants import g2_commit

    (tmp_path / "apps" / "a").mkdir(parents=True)
    (tmp_path / "apps" / "a" / "app.py").write_text("print(1)\n")
    (tmp_path / "manifest.csv").write_text("id\n")
    first = g2_commit.digest(tmp_path)
    (tmp_path / "README.md").write_text("notes, edited later\n")
    (tmp_path / "apps" / "a" / "__pycache__").mkdir()
    (tmp_path / "apps" / "a" / "__pycache__" / "app.cpython-312.pyc").write_bytes(b"\0")
    assert g2_commit.digest(tmp_path) == first
    assert first[1] == 2
    (tmp_path / "apps" / "a" / "app.py").write_text("print(2)\n")
    assert g2_commit.digest(tmp_path)[0] != first[0]
