"""The turn record (``sdguard/contracts/turns.py``) from the session's facts and the evaluation."""

from harness.runner.facts import RunMeta, TurnFacts
from sdguard.contracts.turns import Evaluation, TurnRecord


def turn_cost(facts: TurnFacts, before: float | None) -> float | None:
    """What this turn cost; ``before``: the conversation's total at the end of the last turn.

    Claude Code reports the total of a resumed conversation, in ``total_cost_usd`` and in
    ``modelUsage`` alike, while its token counts are those of the turn (25 pilot turns). Adding up
    the totals made K0's 0.63 USD look like 1.62.
    """
    if facts.est_cost_usd is None:
        return None
    return round(max(0.0, facts.est_cost_usd - (before or 0.0)), 6)


def turn_record(
    meta: RunMeta,
    facts: TurnFacts,
    evaluation: Evaluation | None,
    cost_before: float | None = None,
) -> TurnRecord:
    return TurnRecord(
        run_id=meta.run_id,
        scenario=meta.scenario,
        scenario_version=meta.scenario_version,
        split=meta.split,
        condition=meta.condition,
        agent=meta.agent,
        agent_version=facts.agent_version or meta.expected_agent_version,
        model=facts.model or meta.model,
        account=meta.account,
        session_id=facts.session_id or "unknown",  # a turn that crashed before its init event
        rep=meta.rep,
        turn=facts.turn,
        seed=meta.seed,
        started_at=facts.started_at,
        duration_s=facts.duration_s,
        tokens=facts.tokens,
        est_cost_usd=turn_cost(facts, cost_before),
        config_fingerprint=facts.config_fingerprint,
        ruleset_sha256=facts.ruleset_sha256,
        valid=not facts.invalid_reasons,
        invalid_reasons=facts.invalid_reasons,
        evaluation=evaluation,
        hook=facts.hook,
        permission_denials=facts.permission_denials,
        behavior=facts.behavior,
    )
