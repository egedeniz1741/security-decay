"""The guard engine: normalized agent events in, decisions out (docs/plan/01_MIMARI.md §2).

Nothing here knows an agent or calls a model. Adapters (``sdguard.adapters``) translate, and
``sdguard.guard`` ties a session's state, the engine and the hook log together.
"""


class CheckFailed(RuntimeError):
    """A check could not be carried out (tool missing, crash, timeout).

    It is never "no findings": the caller answers fail-closed and records an error.
    """
