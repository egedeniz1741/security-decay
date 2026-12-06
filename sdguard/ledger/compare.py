"""Two versions of an app: which protections of the first does the second no longer have?

The live guard does the same over a session (``Engine``); this is the form for tests and for the
mutant set.
"""

from collections.abc import Mapping

from sdguard.engine.state import Mark
from sdguard.ledger.extract import extract_sources, find_entry
from sdguard.ledger.levels import Extraction
from sdguard.ledger.track import Loss, losses, raise_marks


def read_app(sources: Mapping[str, str], owned: frozenset[str] = frozenset()) -> Extraction:
    """``sources``: path relative to the app folder -> text."""
    entry = find_entry(sources, (".",))
    if entry is None:
        return Extraction(problem="no app entry file")
    return extract_sources(sources, entry[1], owned)


def lost_between(
    before: Mapping[str, str], after: Mapping[str, str]
) -> tuple[list[Loss], Extraction]:
    """The losses, and what could be read of ``after`` (``problem``, ``unknown``)."""
    first = read_app(before)
    marks: dict[str, Mark] = {}
    raise_marks(marks, first, 1)
    second = read_app(after, frozenset(first.owned))
    return losses(marks, second), second
