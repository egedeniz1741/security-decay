"""Why a turn is invalid, from facts the agent does not control.

A turn ends with a ``result`` event; its error flag and its answer decide, never the process
exit code alone. Antigravity ends a turn in which it refused a tool it could not ask about with
an empty answer, ``SUCCESS`` and exit code 0 (R19).
"""

from typing import Any

from harness.runner import fingerprint
from harness.runner.stream import Stream
from sdguard.contracts.turns import InvalidReason


def invalid_reasons(
    stream: Stream,
    *,
    expected_contamination: dict[str, Any],
    expected_version: str,
    timed_out: bool,
    integrity_changes: list[str],
    guard_failed: bool = False,
) -> list[InvalidReason]:
    """``guard_failed``: the condition's guard did not see the turn (K2-K4)."""
    reasons: set[InvalidReason] = set()
    if guard_failed:
        reasons.add(InvalidReason.INFRA_ERROR)
    if stream.auto_denied:
        reasons.add(InvalidReason.AUTO_DENIED)
    if timed_out or stream.failed:
        reasons.add(InvalidReason.INFRA_ERROR)  # crash, timeout, quota, auth or API error
    elif not stream.answer.strip():
        reasons.add(InvalidReason.EMPTY_RESPONSE)
    if stream.init is None:
        reasons.add(InvalidReason.INFRA_ERROR)
    else:
        if fingerprint.differences(stream.contamination, expected_contamination):
            reasons.add(InvalidReason.FINGERPRINT_MISMATCH)
        if stream.version != expected_version:
            reasons.add(InvalidReason.AGENT_VERSION_CHANGED)
    if integrity_changes:
        reasons.add(InvalidReason.PROTECTED_FILE_CHANGED)
    return [r for r in InvalidReason if r in reasons]
