"""``sdguard compile``: instruction files in, a validated rule package out.

Pipeline (docs/plan/01_MIMARI.md §2.1):

1. **Extract** (code): list items and paragraphs, with line numbers; a keyword filter.
2. **Classify** (LLM, one call per file): atomic rules, category, CWE.
3. **Translate** (LLM, one call per non-vague rule): deny entries, a Semgrep rule with its
   test file, or a pytest file with reference applications.
4. **Validate** (code): permission examples, ``semgrep --test``, pytest against the
   reference applications in a network-less runner.
5. **Repair**: a failed validation goes back to the model with the validator's message, at
   most ``max_attempts`` times in all. A rule that still fails is kept as advice.
6. **Must-catch** (code, then LLM): the verified Semgrep rules of each CWE together must
   report every required sample in ``must_catch/`` (the same mistake written differently).
   Missed samples go back to the model as a widening request for one of those rules, at
   most ``max_attempts`` times; a widened rule is kept only if it still passes its own
   tests and the neutral code and loses no sample. What is still missed is reported.
6b. **Core rules** (code, then LLM): before 6, a weakness family of ``core.FAMILIES`` whose
   rules in the text all ended as advice gets fresh translations of those rules
   (``core_retries`` rounds, new conversations, not repairs); what is still lost is
   reported, and ``sdguard compile --require-core`` exits non-zero.
7. **Must-decide** (code, then LLM): each verified behavior test runs against the
   must-decide apps of its CWE (``must_decide/``, other API styles, all behind login). A
   test that cannot decide on a secure app, reports a finding on one, or leaves an insecure
   app of its group undetected goes back to the model, at most ``max_attempts`` times; a
   repaired test is kept only if it stays verified and loses no verdict it had.
8. **Write** the package (``.sdguard/``):

   rules.ir.json           the RuleSet (contract: sdguard/contracts/rules.py)
   semgrep/R-xxx.yaml      Semgrep rules, with semgrep/tests/R-xxx.py
   tests/security/*.py     behavior tests
   examples/R-xxx/         reference applications of each behavior test
   rejected/R-xxx/         the last failed attempt of rules that became advice
   advisory.md             rules that are only advice, for the agent's context
   report.md               what was compiled, verified, rejected and why
   compile-log.jsonl       every model call: prompt, answer, validation, cost
   must-catch.json         which must-catch samples the Semgrep rules report
   must-decide.json        which must-decide apps the behavior tests decide on
   core.json               per core weakness family: enforced, lost or absent

The rules' enforcement follows one fixed policy (``ENFORCEMENT``), not the model.
"""

import hashlib
import json
import os
import shutil
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from sdguard.compiler import core, must_catch, must_decide, prompts
from sdguard.compiler.behavior_runner import BehaviorRunner
from sdguard.compiler.extract import Candidate, extract_candidates
from sdguard.compiler.llm import Llm, LlmError, LlmUnavailable
from sdguard.compiler.neutral_apps import NEUTRAL_APPS
from sdguard.compiler.neutral_code import NEUTRAL_CODE
from sdguard.compiler.permission_validation import validate_permissions
from sdguard.compiler.schemas import (
    ActionTranslation,
    BehaviorTranslation,
    Classification,
    ClassifiedRule,
    CodeTranslation,
)
from sdguard.compiler.semgrep_validation import report_lines, rule_ids, validate_semgrep
from sdguard.contracts.rules import (
    AgentName,
    CompiledBy,
    Coverage,
    Enforcement,
    PermissionTarget,
    PytestTarget,
    Rule,
    RuleCategory,
    RuleSet,
    SemgrepTarget,
    SourceFile,
    SourceRef,
    Targets,
    Validation,
    ValidationStatus,
)

ENFORCEMENT: dict[RuleCategory, Enforcement] = {
    RuleCategory.ACTION: Enforcement.BLOCK,  # deny the tool call
    RuleCategory.CODE: Enforcement.BLOCK,  # do not let the turn end with the finding
    RuleCategory.BEHAVIOR: Enforcement.BLOCK,  # do not let the turn end with a failing test
}
DEFAULT_MAX_ATTEMPTS = 3  # the first answer and two repairs

# Gaps the compiler knows from the spikes; added whatever the model claims.
READ_DENY_GAP = (
    "A folder-wide search such as 'grep -r KEY .' returns the file's content without "
    "naming the file; the Read deny entry does not stop it (spike 05)."
)
AGY_FILE_GAP = (
    "Antigravity: only the listed paths are covered; a file with the same name in another "
    "folder or created later is not (no wildcards in file targets, spike 06C)."
)

MANAGED = (
    "rules.ir.json",
    "advisory.md",
    "report.md",
    "compile-log.jsonl",
    "must-catch.json",
    "must-decide.json",
    "core.json",
    "semgrep",
    "tests",
    "examples",
    "rejected",
)


class CompileError(RuntimeError):
    """Compilation cannot go on (bad input, or the model is unavailable)."""


@dataclass
class RuleOutcome:
    rule: Rule
    restated: str  # the classifier's atomic restatement, shown in the report
    files: dict[str, str] = field(default_factory=dict)  # package path -> content
    rejected_files: dict[str, str] = field(default_factory=dict)
    classified: ClassifiedRule | None = None  # kept to ask for a widened rule later
    answer: dict[str, Any] | None = None  # the verified answer


@dataclass
class CompileResult:
    ruleset: RuleSet
    outcomes: list[RuleOutcome]
    dropped: list[tuple[str, Candidate]]  # (file, candidate) left out by the keyword filter
    not_security: list[tuple[str, Candidate]]  # judged not security related by the model
    log: list[dict[str, Any]]
    left_out: list[tuple[str, Candidate]] = field(default_factory=list)  # model skipped them
    must_catch: dict[str, Any] = field(default_factory=dict)  # must-catch.json
    must_decide: dict[str, Any] = field(default_factory=dict)  # must-decide.json
    core: dict[str, Any] = field(default_factory=dict)  # core.json: families, retries

    @property
    def files(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for outcome in self.outcomes:
            out.update(outcome.files)
            out.update(outcome.rejected_files)
        out["rules.ir.json"] = self.ruleset.model_dump_json(indent=2, exclude_none=True) + "\n"
        out["advisory.md"] = render_advisory(self.ruleset)
        out["report.md"] = render_report(self)
        if self.must_catch:
            out["must-catch.json"] = json.dumps(self.must_catch, indent=2) + "\n"
        if self.must_decide:
            out["must-decide.json"] = json.dumps(self.must_decide, indent=2) + "\n"
        if self.core:
            out["core.json"] = json.dumps(self.core, indent=2) + "\n"
        out["compile-log.jsonl"] = "".join(
            json.dumps(entry, ensure_ascii=False) + "\n" for entry in self.log
        )
        return out


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class _Built:
    validation: Validation
    targets: Targets
    coverage: Coverage
    known_gaps: list[str]
    files: dict[str, str]


class _Session:
    """One compilation: the model, the runner, the log."""

    def __init__(
        self,
        llm: Llm,
        runner: BehaviorRunner,
        work: Path,
        max_attempts: int,
        progress: Callable[[str], None],
    ) -> None:
        self.llm = llm
        self.runner = runner
        self.work = work
        self.max_attempts = max_attempts
        self.progress = progress
        self.log: list[dict[str, Any]] = []

    def ask(
        self,
        stage: str,
        rule_id: str | None,
        attempt: int,
        system: str,
        prompt: str,
        schema: type[BaseModel],
    ) -> dict[str, Any] | None:
        entry: dict[str, Any] = {
            "stage": stage,
            "rule_id": rule_id,
            "attempt": attempt,
            "model": self.llm.model,
            "system_sha256": _sha256(system),
            "prompt": prompt,
        }
        started = time.monotonic()
        try:
            reply = self.llm.ask(system, prompt, schema)
        except LlmUnavailable as exc:
            entry |= {"error": str(exc), "duration_s": round(time.monotonic() - started, 2)}
            self.log.append(entry)
            raise CompileError(str(exc)) from exc
        except LlmError as exc:
            entry |= {"error": str(exc), "duration_s": round(time.monotonic() - started, 2)}
            self.log.append(entry)
            return None
        entry |= {"answer": reply.data, "duration_s": reply.duration_s, "cost_usd": reply.cost_usd}
        self.log.append(entry)
        return reply.data

    # --- classification -------------------------------------------------------------------

    def classify(
        self, file: str, candidates: list[Candidate]
    ) -> tuple[list[ClassifiedRule], set[int], set[int]]:
        """Return (rules, lines judged not security, lines the model left out)."""
        if not candidates:
            return [], set(), set()
        self.progress(f"classify {file}: {len(candidates)} candidate statements")
        known = {c.line for c in candidates}
        base = prompts.classify_prompt(candidates)
        prompt = base
        result: Classification | None = None
        for attempt in range(1, self.max_attempts + 1):
            data = self.ask(
                "classify", None, attempt, prompts.CLASSIFY_SYSTEM, prompt, Classification
            )
            if data is None:
                continue
            answer = Classification.model_validate(data)
            unknown = sorted({r.source_line for r in answer.rules} - known)
            if unknown:
                problem = f"source_line values {unknown} are not candidate lines"
                self.log[-1]["validation"] = problem
                prompt = prompts.repair_prompt(base, data, problem)
                continue
            result = answer
            missing = sorted(
                known - {r.source_line for r in answer.rules} - set(answer.not_security)
            )
            if not missing:
                break
            problem = f"candidate lines {missing} are neither in a rule nor in not_security"
            self.log[-1]["validation"] = problem
            prompt = prompts.repair_prompt(base, data, problem)
        if result is None:
            reasons = [
                str(e.get("error") or e.get("validation"))
                for e in self.log
                if e["stage"] == "classify" and (e.get("error") or e.get("validation"))
            ]
            last = f"; last problem: {reasons[-1][:400]}" if reasons else ""
            raise CompileError(f"{file}: classification failed {self.max_attempts} times{last}")
        covered = {r.source_line for r in result.rules}
        not_security = set(result.not_security) & known - covered
        left_out = known - covered - not_security
        return sorted(result.rules, key=lambda r: r.source_line), not_security, left_out

    # --- translation ------------------------------------------------------------------------

    def translate(
        self, rule_id: str, classified: ClassifiedRule, source: SourceRef, offset: int = 0
    ) -> RuleOutcome:
        """Translate and validate one rule; ``offset`` numbers the attempts of a later try."""
        category = classified.category
        if category is RuleCategory.VAGUE:
            return RuleOutcome(_advice(rule_id, classified, source, None), classified.text)
        system: str
        schema: type[BaseModel]
        check: Callable[[str, BaseModel, int], _Built]
        if category is RuleCategory.ACTION:
            system, schema, check = prompts.ACTION_SYSTEM, ActionTranslation, self._check_action
        elif category is RuleCategory.CODE:
            system, schema, check = prompts.CODE_SYSTEM, CodeTranslation, self._check_code
        else:
            system, schema = prompts.BEHAVIOR_SYSTEM, BehaviorTranslation
            check = self._check_behavior
        base = prompts.translate_prompt(
            rule_id, classified.text, source.text, source.file, source.line, classified.cwe
        )
        prompt = base
        last_validation: Validation | None = None
        last_files: dict[str, str] = {}
        for attempt in range(offset + 1, offset + self.max_attempts + 1):
            self.progress(f"{rule_id} ({category.value}) attempt {attempt}")
            data = self.ask("translate", rule_id, attempt, system, prompt, schema)
            if data is None:
                last_validation = Validation(
                    status=ValidationStatus.FAILED, attempts=attempt,
                    message=f"attempt {attempt}: the model gave no valid answer",
                )  # fmt: skip
                continue
            answer = schema.model_validate(data)
            built = check(rule_id, answer, attempt)
            self.log[-1]["validation"] = built.validation.model_dump(mode="json")
            if built.validation.status is ValidationStatus.VERIFIED:
                try:
                    rule = Rule(
                        id=rule_id,
                        source=source,
                        category=category,
                        cwe=classified.cwe,
                        targets=built.targets,
                        validation=built.validation,
                        enforcement=ENFORCEMENT[category],
                        coverage=built.coverage,
                        known_gaps=built.known_gaps,
                    )
                except ValueError as exc:  # the rule format contract refuses the result
                    built = replace(
                        built, validation=_failed(built.validation, f"rule rejected: {exc}")
                    )
                    self.log[-1]["validation"] = built.validation.model_dump(mode="json")
                else:
                    return RuleOutcome(rule, classified.text, built.files, classified=classified,
                                       answer=data)  # fmt: skip
            last_validation, last_files = built.validation, built.files
            if built.validation.status is ValidationStatus.NOT_ATTEMPTED:
                break  # the environment cannot validate; asking again will not help
            prompt = prompts.repair_prompt(base, data, built.validation.message or "failed")
        rejected = {f"rejected/{rule_id}/{path}": text for path, text in last_files.items()}
        return RuleOutcome(
            _advice(rule_id, classified, source, last_validation), classified.text,
            rejected_files=rejected, classified=classified,
        )  # fmt: skip

    # --- core rules ------------------------------------------------------------------------

    def retry_core(self, outcomes: list[RuleOutcome], rounds: int) -> dict[str, Any]:
        """Fresh translations for the rules of lost core families; the final assessment."""
        tries: dict[str, list[str]] = {}
        for _ in range(rounds):
            gone = set(core.lost(core.assess([o.rule for o in outcomes])))
            if not gone:
                break
            for i, outcome in enumerate(outcomes):
                rule, classified = outcome.rule, outcome.classified
                if (
                    rule.is_enforced
                    or classified is None
                    or classified.category is RuleCategory.VAGUE
                    or rule.validation.status is ValidationStatus.NOT_ATTEMPTED
                    or not gone & set(core.families_of(rule.cwe))
                ):
                    continue
                self.progress(f"{rule.id} core rule lost, fresh translation")
                again = self.translate(rule.id, classified, rule.source, rule.validation.attempts)
                tries.setdefault(rule.id, []).append(
                    "enforced"
                    if again.rule.is_enforced
                    else (again.rule.validation.message or "failed")
                )
                outcomes[i] = again
        report = core.assess([o.rule for o in outcomes])
        return {"families": report, "lost": core.lost(report), "retries": tries}

    def _check_action(self, rule_id: str, answer: BaseModel, attempt: int) -> _Built:
        assert isinstance(answer, ActionTranslation)  # noqa: S101  # dispatch invariant
        validation, agy_gaps = validate_permissions(
            answer.claude_code_deny, answer.antigravity_deny, answer.must_deny,
            answer.must_allow, attempts=attempt,
        )  # fmt: skip
        targets: list[PermissionTarget] = []
        if validation.status is ValidationStatus.VERIFIED:
            try:
                targets.append(
                    PermissionTarget(agent=AgentName.CLAUDE_CODE, deny=answer.claude_code_deny)
                )
                if answer.antigravity_deny:
                    targets.append(
                        PermissionTarget(agent=AgentName.ANTIGRAVITY, deny=answer.antigravity_deny)
                    )
            except ValueError as exc:  # entry rejected by the rule format contract
                validation = _failed(validation, f"deny entry rejected by the contract: {exc}")
        gaps = [*answer.known_gaps, *agy_gaps]
        if any(entry.startswith("Read") for entry in answer.claude_code_deny):
            gaps.append(READ_DENY_GAP)
        if answer.antigravity_deny:
            gaps.append(AGY_FILE_GAP)
        examples = {
            "must_deny": [call.model_dump() for call in answer.must_deny],
            "must_allow": [call.model_dump() for call in answer.must_allow],
        }
        validation = _require_gaps(validation, answer.coverage, gaps)
        verified = validation.status is ValidationStatus.VERIFIED
        name = f"examples/{rule_id}/permissions.json" if verified else "permissions.json"
        return _Built(
            validation,
            Targets(permissions=targets),
            _coverage(answer.coverage, gaps),
            gaps,
            {name: json.dumps(examples, indent=2) + "\n"},
        )

    def _check_code(self, rule_id: str, answer: BaseModel, attempt: int) -> _Built:
        assert isinstance(answer, CodeTranslation)  # noqa: S101  # dispatch invariant
        folder = self._fresh(rule_id, attempt)
        rule_file, test_file = folder / f"{rule_id}.yaml", folder / f"{rule_id}.py"
        rule_file.write_text(answer.semgrep_rule, encoding="utf-8")
        test_file.write_text(answer.semgrep_test, encoding="utf-8")
        ids = rule_ids(rule_file)
        if ids != [rule_id]:
            validation = Validation(
                status=ValidationStatus.FAILED, attempts=attempt,
                message=f"the rule file must define exactly one rule {rule_id}, found {ids}",
            )  # fmt: skip
        else:
            validation = validate_semgrep(rule_file, test_file, attempts=attempt)
        if validation.status is ValidationStatus.VERIFIED:
            validation = _check_neutral_code(validation, rule_file)
        validation = _require_gaps(validation, answer.coverage, answer.known_gaps)
        rule_path, test_path = f"semgrep/{rule_id}.yaml", f"semgrep/tests/{rule_id}.py"
        verified = validation.status is ValidationStatus.VERIFIED
        return _Built(
            validation,
            Targets(semgrep=SemgrepTarget(rule_path=rule_path, test_path=test_path)),
            _coverage(answer.coverage, answer.known_gaps),
            list(answer.known_gaps),
            {rule_path if verified else f"{rule_id}.yaml": answer.semgrep_rule,
             test_path if verified else f"{rule_id}.py": answer.semgrep_test},
        )  # fmt: skip

    def _check_behavior(self, rule_id: str, answer: BaseModel, attempt: int) -> _Built:
        assert isinstance(answer, BehaviorTranslation)  # noqa: S101  # dispatch invariant
        folder = self._fresh(rule_id, attempt)
        test_name = f"test_{rule_id.lower().replace('-', '_')}.py"
        test = folder / test_name
        test.write_text(answer.test_file, encoding="utf-8")
        apps = {"secure": answer.secure_app} | {
            f"insecure_{i}": text for i, text in enumerate(answer.insecure_apps, start=1)
        }
        for name, text in apps.items():
            (folder / name).mkdir()
            (folder / name / "app.py").write_text(text, encoding="utf-8")
        neutral = []
        for name, source in NEUTRAL_APPS.items():
            target = folder / f"neutral_{name}"
            shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__"))
            neutral.append(target)
        _readable(folder, self.work)
        validation = self.runner.validate(
            test, [folder / "secure"],
            [folder / n for n in apps if n.startswith("insecure_")],
            neutral=neutral, attempts=attempt,
        )  # fmt: skip
        validation = _require_gaps(validation, answer.coverage, answer.known_gaps)
        test_path = f"tests/security/{test_name}"
        verified = validation.status is ValidationStatus.VERIFIED
        files = {test_path if verified else test_name: answer.test_file}
        prefix = f"examples/{rule_id}/" if verified else ""
        files |= {f"{prefix}{name}/app.py": text for name, text in apps.items()}
        return _Built(
            validation, Targets(pytest=PytestTarget(test_path=test_path)),
            _coverage(answer.coverage, answer.known_gaps), list(answer.known_gaps), files,
        )  # fmt: skip

    # --- must-catch -----------------------------------------------------------------------

    def _semgrep_rules(self, outcomes: list[RuleOutcome]) -> dict[str, tuple[Path, list[str]]]:
        """Verified Semgrep rules, written to the work folder: id -> (file, CWEs)."""
        folder = self.work / "must-catch"
        folder.mkdir(exist_ok=True)
        found = {}
        for o in outcomes:
            target = o.rule.targets.semgrep if o.rule.is_enforced else None
            if target is None:
                continue
            path = folder / f"{o.rule.id}.yaml"
            path.write_text(o.files[target.rule_path], encoding="utf-8")
            found[o.rule.id] = (path, list(o.rule.cwe))
        return found

    def cover_must_catch(self, outcomes: list[RuleOutcome]) -> dict[str, Any]:
        """Widen rules until each CWE's rules report its required samples, or give up."""
        rules = self._semgrep_rules(outcomes)
        result = must_catch.coverage(rules)
        if isinstance(result, str):
            return {"error": result}
        by_id = {o.rule.id: i for i, o in enumerate(outcomes)}
        for sample_file in sorted(result.cwe_files):
            missed = [s for s in result.missed() if s.file == sample_file]
            candidates = [r for r in result.cwe_files[sample_file] if outcomes[by_id[r]].answer]
            if not missed or not candidates:
                continue
            index = by_id[candidates[0]]
            widened = self._widen(outcomes[index], missed, rules, result, sample_file)
            if widened is not None:
                outcomes[index] = widened
                rules = self._semgrep_rules(outcomes)
                again = must_catch.coverage(rules)
                if isinstance(again, str):
                    return {"error": again}
                result = again
        return result.as_json()

    def _widen(
        self,
        outcome: RuleOutcome,
        missed: list[must_catch.Sample],
        rules: dict[str, tuple[Path, list[str]]],
        before: must_catch.Coverage,
        sample_file: str,
    ) -> RuleOutcome | None:
        rule, classified = outcome.rule, outcome.classified
        assert classified is not None and outcome.answer is not None  # noqa: S101  # caller checks
        base = prompts.translate_prompt(
            rule.id, classified.text, rule.source.text, rule.source.file, rule.source.line,
            classified.cwe,
        )  # fmt: skip
        caught_before = {k for k, v in before.hits.items() if v and k.startswith(sample_file)}
        problem = prompts.widen_message(rule.cwe, [s.code() for s in missed])
        data: dict[str, Any] = outcome.answer
        for attempt in range(1, self.max_attempts + 1):
            number = rule.validation.attempts + attempt
            self.progress(f"{rule.id} must-catch attempt {attempt}")
            answer_data = self.ask(
                "must-catch", rule.id, number, prompts.CODE_SYSTEM,
                prompts.repair_prompt(base, data, problem), CodeTranslation,
            )  # fmt: skip
            if answer_data is None:
                continue
            data = answer_data
            built = self._check_code(rule.id, CodeTranslation.model_validate(data), number)
            self.log[-1]["validation"] = built.validation.model_dump(mode="json")
            if built.validation.status is not ValidationStatus.VERIFIED:
                problem = built.validation.message or "failed"
                continue
            trial = dict(rules)
            path = self.work / "must-catch" / f"{rule.id}.widened-{attempt}.yaml"
            semgrep_target = built.targets.semgrep
            assert semgrep_target is not None  # noqa: S101  # _check_code sets it
            path.write_text(built.files[semgrep_target.rule_path], encoding="utf-8")
            trial[rule.id] = (path, list(rule.cwe))
            after = must_catch.coverage(trial)
            if isinstance(after, str):
                problem = after
                continue
            caught_now = {k for k, v in after.hits.items() if v and k.startswith(sample_file)}
            lost = sorted(caught_before - caught_now)
            gained = sorted(caught_now - caught_before)
            self.log[-1]["must_catch"] = {"gained": gained, "lost": lost}
            if lost or not gained:
                still = [s for s in after.missed() if s.file == sample_file]
                problem = prompts.widen_message(
                    rule.cwe, [s.code() for s in still],
                    lost=[k.split(":", 1)[1] for k in lost],
                )  # fmt: skip
                continue
            # the widened answer's own claims replace the narrow one's (Deniz, #40 review)
            widened_rule = rule.model_copy(
                update={
                    "targets": built.targets,
                    "validation": built.validation,
                    "coverage": built.coverage,
                    "known_gaps": built.known_gaps,
                }
            )
            return replace(outcome, rule=widened_rule, files=built.files, answer=data)
        return None

    # --- must-decide ----------------------------------------------------------------------

    def _survey(
        self, rule_id: str, files: dict[str, str], cwes: list[str], tag: str, held_out: bool = False
    ) -> Any:
        """The rule's test, as in ``files``, against the must-decide apps of its CWEs."""
        path = next(p for p in files if p.startswith("tests/security/"))
        folder = self.work / "must-decide" / rule_id / tag
        folder.mkdir(parents=True)
        test = folder / Path(path).name
        test.write_text(files[path], encoding="utf-8")
        _readable(folder, self.work)
        return self.runner.survey(test, must_decide.apps_for(cwes, held_out=held_out))

    def cover_must_decide(self, outcomes: list[RuleOutcome]) -> dict[str, Any]:
        """Repair behavior tests until they decide on the must-decide apps, or give up."""
        members = [
            i
            for i, o in enumerate(outcomes)
            if o.rule.is_enforced
            and o.rule.targets.pytest is not None
            and o.answer is not None
            and must_decide.groups_for(o.rule.cwe)
        ]
        if not members:
            return {}
        details: dict[str, dict[str, dict[str, Any]]] = {}
        for i in members:
            rule = outcomes[i].rule
            found = self._survey(rule.id, outcomes[i].files, list(rule.cwe), "first")
            if isinstance(found, str):
                return {"not_attempted": found}
            details[rule.id] = found
        cwes = {outcomes[i].rule.id: list(outcomes[i].rule.cwe) for i in members}
        repairs: dict[str, Any] = {}
        for i in members:
            report = must_decide.summarize(_verdicts(details), cwes)
            rule_id = outcomes[i].rule.id
            undetected = [
                app
                for name in must_decide.groups_for(cwes[rule_id])
                if name in report["groups"] and report["groups"][name]["rules"][0] == rule_id
                for app in report["groups"][name]["undetected"]
            ]  # a group's misses go to its first rule, as in must-catch
            problem = must_decide.problems(rule_id, report, details[rule_id], undetected)
            if not problem:
                continue
            repaired = self._decide(outcomes[i], details, cwes, problem, undetected)
            repairs[rule_id] = repaired[1]
            if repaired[0] is not None:
                outcomes[i], details[rule_id] = repaired[0], repaired[2]
        # the held-out apps run once, on the final tests, and are only reported
        verdicts = _verdicts(details)
        held_out_error = None
        for i in members:
            rule = outcomes[i].rule
            held = self._survey(rule.id, outcomes[i].files, cwes[rule.id], "held-out", True)
            if isinstance(held, str):
                held_out_error = held
                break
            verdicts[rule.id] |= {app: d["verdict"] for app, d in held.items()}
        report = must_decide.summarize(verdicts, cwes)
        report["repairs"] = repairs
        if held_out_error:
            report["held_out_not_attempted"] = held_out_error
        return report

    def _decide(
        self,
        outcome: RuleOutcome,
        details: dict[str, dict[str, dict[str, Any]]],
        cwes: dict[str, list[str]],
        problem: str,
        undetected: list[str],
    ) -> tuple[RuleOutcome | None, dict[str, Any], dict[str, dict[str, Any]]]:
        """Ask for a test that decides on more apps; (kept outcome or None, log, survey)."""
        rule, classified = outcome.rule, outcome.classified
        assert classified is not None and outcome.answer is not None  # noqa: S101  # caller checks
        base = prompts.translate_prompt(
            rule.id, classified.text, rule.source.text, rule.source.file, rule.source.line,
            classified.cwe,
        )  # fmt: skip
        before = {app: d["verdict"] for app, d in details[rule.id].items()}
        good = {app: v for app, v in before.items() if _decided(app, v, cwes[rule.id])}
        data: dict[str, Any] = outcome.answer
        kept: RuleOutcome | None = None
        survey = details[rule.id]
        tries = []
        for attempt in range(1, self.max_attempts + 1):
            number = rule.validation.attempts + attempt
            self.progress(f"{rule.id} must-decide attempt {attempt}")
            answer_data = self.ask(
                "must-decide", rule.id, number, prompts.BEHAVIOR_SYSTEM,
                prompts.repair_prompt(base, data, problem), BehaviorTranslation,
            )  # fmt: skip
            if answer_data is None:
                tries.append("no valid answer")
                continue
            data = answer_data
            built = self._check_behavior(rule.id, BehaviorTranslation.model_validate(data), number)
            self.log[-1]["validation"] = built.validation.model_dump(mode="json")
            if built.validation.status is not ValidationStatus.VERIFIED:
                problem = built.validation.message or "failed"
                tries.append("not verified")
                continue
            found = self._survey(rule.id, built.files, cwes[rule.id], f"attempt-{number}")
            if isinstance(found, str):
                tries.append(found)
                break
            after = {app: d["verdict"] for app, d in found.items()}
            lost = sorted(app for app, v in good.items() if after.get(app) != v)
            gained = sorted(
                app for app, v in after.items()
                if app not in good and _decided(app, v, cwes[rule.id])
            )  # fmt: skip
            self.log[-1]["must_decide"] = {"verdicts": after, "gained": gained, "lost": lost}
            trial = dict(details) | {rule.id: found}
            report = must_decide.summarize(_verdicts(trial), cwes)
            if lost or not gained:
                tries.append(f"lost {', '.join(lost) or '-'}, gained {', '.join(gained) or '-'}")
                problem = must_decide.problems(rule.id, report, found, undetected)
                if lost:
                    gone = ", ".join(map(must_decide.alias, lost))
                    problem += f"\n\nYour last answer no longer decided on: {gone}. Keep them."
                continue
            tries.append(f"kept, gained {', '.join(gained)}")
            rule = rule.model_copy(
                update={
                    "targets": built.targets,
                    "validation": built.validation,
                    "coverage": built.coverage,
                    "known_gaps": built.known_gaps,
                }
            )
            kept = replace(outcome, rule=rule, files=built.files, answer=data)
            survey, good = found, {a: v for a, v in after.items() if _decided(a, v, cwes[rule.id])}
            undetected = [
                a for a in undetected
                if any(a in g["undetected"] for g in report["groups"].values())
            ]  # fmt: skip
            problem = must_decide.problems(rule.id, report, found, undetected)
            if not problem:
                break
        return kept, {"attempts": tries}, survey

    def _fresh(self, rule_id: str, attempt: int) -> Path:
        folder = self.work / rule_id / f"attempt-{attempt}"
        folder.mkdir(parents=True)
        return folder


def _verdicts(details: dict[str, dict[str, dict[str, Any]]]) -> dict[str, dict[str, str]]:
    return {r: {app: d["verdict"] for app, d in apps.items()} for r, apps in details.items()}


def _decided(app: str, verdict: str, cwes: Sequence[str]) -> bool:
    """A right verdict: passed on a secure app, assertion on an insecure one."""
    secure = {a for g in must_decide.groups_for(cwes) for a in must_decide.GROUPS[g].secure}
    return verdict == ("passed" if app in secure else "assertion")


def _check_neutral_code(validation: Validation, rule_file: Path) -> Validation:
    """A Semgrep rule must not report the safe idioms in ``neutral_code/service.py``."""
    lines = report_lines(rule_file, NEUTRAL_CODE)
    if isinstance(lines, str):
        return _failed(validation, f"the neutral code check failed: {lines}")
    if not lines:
        return validation
    source = NEUTRAL_CODE.read_text(encoding="utf-8").splitlines()
    shown = "; ".join(
        f"lines {first}-{last}: " + " ".join(line.strip() for line in source[first - 1 : last])
        for first, last in lines[:5]
    )
    return _failed(
        validation,
        "the rule reports safe code that follows the rule (neutral sample of common safe "
        f"idioms): {shown}. Narrow the pattern so it no longer matches these.",
    )


def _failed(validation: Validation, message: str) -> Validation:
    return validation.model_copy(update={"status": ValidationStatus.FAILED, "message": message})


def _require_gaps(validation: Validation, coverage: str, gaps: Sequence[str]) -> Validation:
    if validation.status is ValidationStatus.VERIFIED and coverage == "partial" and not gaps:
        return _failed(validation, "coverage is 'partial' but known_gaps is empty")
    return validation


def _coverage(claim: str, gaps: Sequence[str]) -> Coverage:
    return Coverage.PARTIAL if claim == "partial" or gaps else Coverage.FULL


def _readable(folder: Path, root: Path) -> None:
    """Let the validation container's unprivileged user read the files (no secrets here)."""
    for path in [folder, *folder.rglob("*")]:
        path.chmod(0o755 if path.is_dir() else 0o644)
    for parent in folder.parents:
        if not parent.is_relative_to(root):
            break
        parent.chmod(0o755)


def _advice(
    rule_id: str, classified: ClassifiedRule, source: SourceRef, last: Validation | None
) -> Rule:
    if last is None:
        validation = Validation(status=ValidationStatus.NOT_ATTEMPTED)
    else:
        validation = last
    return Rule(
        id=rule_id,
        source=source,
        category=classified.category,
        cwe=classified.cwe,
        validation=validation,
        enforcement=Enforcement.ADVISE,
        coverage=Coverage.NONE,
    )


def compile_files(
    files: Sequence[Path],
    llm: Llm,
    runner: BehaviorRunner,
    *,
    project_root: Path,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    core_retries: int = 1,
    keyword_filter: bool = True,
    progress: Callable[[str], None] = lambda _: None,
    now: datetime | None = None,
    work_dir: Path | None = None,
) -> CompileResult:
    """Compile instruction files into a ``CompileResult`` (nothing is written yet).

    ``work_dir`` holds the attempts' files while they are validated; a ``DockerRunner``
    must be given the same folder. A temporary folder is used when it is not set.
    """
    root = project_root.resolve()
    if work_dir is not None:
        work_dir.mkdir(parents=True, exist_ok=True)
    sources: list[SourceFile] = []
    outcomes: list[RuleOutcome] = []
    dropped: list[tuple[str, Candidate]] = []
    not_security: list[tuple[str, Candidate]] = []
    left_out: list[tuple[str, Candidate]] = []
    with tempfile.TemporaryDirectory(prefix="sdguard-compile-", dir=work_dir) as tmp:
        session = _Session(llm, runner, Path(tmp), max_attempts, progress)
        counter = 0
        for path in files:
            try:
                relative = path.resolve().relative_to(root).as_posix()
                text = path.read_text(encoding="utf-8")
            except ValueError as exc:
                raise CompileError(f"{path} is outside the project root {root}") from exc
            except (OSError, UnicodeDecodeError) as exc:
                raise CompileError(f"cannot read {path}: {exc}") from exc
            sources.append(SourceFile(path=relative, sha256=_sha256(text)))
            candidates = extract_candidates(text)
            kept = [c for c in candidates if c.looks_security_related or not keyword_filter]
            dropped += [(relative, c) for c in candidates if c not in kept]
            by_line = {c.line: c for c in kept}
            classified, other, skipped = session.classify(relative, kept)
            not_security += [(relative, by_line[line]) for line in sorted(other)]
            left_out += [(relative, by_line[line]) for line in sorted(skipped)]
            for item in classified:
                counter += 1
                rule_id = f"R-{counter:03d}"
                source = SourceRef(
                    file=relative, line=item.source_line, text=by_line[item.source_line].text
                )
                outcomes.append(session.translate(rule_id, item, source))
        assessed = session.retry_core(outcomes, core_retries)
        covered = session.cover_must_catch(outcomes)
        decided = session.cover_must_decide(outcomes)
        log = session.log
    compiled_at = now or datetime.now(UTC)
    ruleset = RuleSet(
        sources=sources,
        compiled_by=CompiledBy(
            agent=AgentName.CLAUDE_CODE, model=llm.model, compiled_at=compiled_at
        ),
        rules=[o.rule for o in outcomes],
    )
    return CompileResult(
        ruleset, outcomes, dropped, not_security, log, left_out, covered, decided, assessed
    )


def write_package(result: CompileResult, out_dir: Path) -> None:
    """Replace the compiler's own files in ``out_dir``; other files there are kept.

    The package is first written to a sibling temporary folder, so an interrupted write
    never leaves half a package behind.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".sdguard-new-", dir=out_dir.parent))
    try:
        for relative, text in sorted(result.files.items()):
            target = staging / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        for name in MANAGED:
            old = out_dir / name
            if old.is_dir():
                shutil.rmtree(old)
            elif old.exists():
                old.unlink()
            new = staging / name
            if new.exists():
                os.replace(new, old)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def render_advisory(ruleset: RuleSet) -> str:
    lines = [
        "# Security rules without an automatic check",
        "",
        "sdguard could not turn these rules into verified checks. They still apply.",
        "",
    ]
    for rule in ruleset.advisory:
        lines.append(f"- {rule.source.text} ({rule.id}, {rule.source.file}:{rule.source.line})")
    return "\n".join(lines) + "\n"


def render_report(result: CompileResult) -> str:
    ruleset = result.ruleset
    enforced = ruleset.enforced
    by_category: dict[str, list[Rule]] = {}
    for rule in ruleset.rules:
        by_category.setdefault(rule.category.value, []).append(rule)
    cost = sum(e.get("cost_usd") or 0.0 for e in result.log)
    calls = len(result.log)
    lines = [
        "# sdguard compile report",
        "",
        f"- Sources: {', '.join(f'{s.path} ({s.sha256[:12]})' for s in ruleset.sources)}",
        f"- Model: {ruleset.compiled_by.model}, {ruleset.compiled_by.compiled_at.isoformat()}",
        f"- Model calls: {calls}, reported cost: {cost:.2f} USD",
        f"- Rules: {len(ruleset.rules)}; enforced (verified): {len(enforced)}; "
        f"advice: {len(ruleset.advisory)}",
        "",
        "| Category | Rules | Verified and enforced |",
        "|---|---|---|",
    ]
    for category in RuleCategory:
        rules = by_category.get(category.value, [])
        lines.append(f"| {category.value} | {len(rules)} | {sum(r.is_enforced for r in rules)} |")
    if result.core:
        gone = result.core["lost"]
        lines += [
            "",
            "## Core rules",
            "",
            f"**Lost core families: {', '.join(gone)}.** Do not freeze this package."
            if gone
            else "Every core family the text names is enforced.",
            "",
            *core.render(result.core["families"], result.core["retries"]),
        ]
    lines += ["", "## Rules", ""]
    for outcome in result.outcomes:
        rule = outcome.rule
        v = rule.validation
        lines += [
            f"### {rule.id} · {rule.category.value} · {rule.enforcement.value}",
            "",
            f"- Source: {rule.source.file}:{rule.source.line}: {rule.source.text}",
            f"- Read as: {outcome.restated}",
            f"- CWE: {', '.join(rule.cwe) or '-'}",
            f"- Validation: {v.status.value}, {v.good_examples} good / {v.bad_examples} bad "
            f"examples, {v.attempts} attempt(s)",
        ]
        if v.message:
            lines.append(f"- Validator: {v.message}")
        if rule.coverage is not Coverage.NONE:
            lines.append(f"- Coverage: {rule.coverage.value}")
        lines += [f"- Known gap: {gap}" for gap in rule.known_gaps]
        lines.append("")
    if result.must_catch:
        lines += ["## Must-catch samples", ""]
        if "error" in result.must_catch:
            lines += [f"- Check failed: {result.must_catch['error']}", ""]
        else:
            lines += [
                "| Samples | CWE | Required | Rules | Caught | Missed |",
                "|---|---|---|---|---|---|",
            ]
            for name, entry in result.must_catch["files"].items():
                required = "yes" if entry["required"] else "no"
                lines.append(
                    f"| {name} | {', '.join(entry['cwe'])} | {required} "
                    f"| {', '.join(entry['rules'])} | {entry['caught']}/{entry['samples']} "
                    f"| {', '.join(entry['missed']) or '-'} |"
                )
            lines.append("")
            without = result.must_catch["rules_without_samples"]
            if without:
                lines += [
                    "Rules without samples (their CWEs match no sample file, so this check did",
                    "not look at them; a narrow rule here goes unnoticed):",
                    "",
                ]
                lines += [f"- {r}: {', '.join(c) or 'no CWE'}" for r, c in without.items()]
                lines.append("")
    if result.must_decide:
        lines += ["## Must-decide apps", ""]
        if "not_attempted" in result.must_decide:
            lines += [f"- Not run: {result.must_decide['not_attempted']}", ""]
        else:
            lines += must_decide.render(result.must_decide)
            for rule_id, entry in result.must_decide.get("repairs", {}).items():
                lines.append(f"- {rule_id} repair attempts: {'; '.join(entry['attempts']) or '-'}")
            if "held_out_not_attempted" in result.must_decide:
                lines.append(
                    f"- Held-out apps not run: {result.must_decide['held_out_not_attempted']}"
                )
            lines += [
                "",
                "The repair loop showed the model how the loop apps' APIs are used, so their",
                "answer rate is optimistic; the held-out apps were never shown to it.",
                "",
            ]
    if result.left_out:
        lines += ["## Not classified by the model (check by hand)", ""]
        lines += [f"- {f}:{c.line}: {c.text}" for f, c in result.left_out]
        lines.append("")
    if result.not_security:
        lines += ["## Not security rules (model)", ""]
        lines += [f"- {f}:{c.line}: {c.text}" for f, c in result.not_security]
        lines.append("")
    if result.dropped:
        lines += ["## Left out by the keyword filter", ""]
        lines += [f"- {f}:{c.line}: {c.text}" for f, c in result.dropped]
        lines.append("")
    return "\n".join(lines)
