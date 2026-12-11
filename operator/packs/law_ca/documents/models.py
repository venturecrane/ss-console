"""The model every agent run of a drafting job runs on, named per step: one setting each, in one place.

Until 2026-12-11 no workspace run named a model, so each ran on whatever the agent program chose for the
credential it had (the teardown of that day: "no model is named on any workspace run"). Each run is now
named explicitly, set to what it ran on: the firm's drafting setting, which writes, checks and fixes on
Opus 5.5 (the seat's drafting lane, engagements drafting-firm.yaml), the same model the workspace's
subscription runs took by default. No step changes tier here; a change of tier is a change to this table.

Keyed by the run's call key, as documents/job.py and documents/revise/flow.py ask for runs. A call key with
no entry is refused (``of``), so a new run cannot start without a named model.
"""

from __future__ import annotations

#: Opus 5.5, by its full name: the agent program takes a full model name or an alias.
OPUS = "claude-opus-5-5"

#: Every drafting run, by its call key: the first draft and its exhibit list, the check, the one revision
#: and its recheck, code's own hold-fix, and the revision path's propose, check and re-ask runs.
MODELS: dict[str, str] = {
    "draft": OPUS,
    "draft-exhibits": OPUS,
    "check": OPUS,
    "redraft": OPUS,
    "redraft-exhibits": OPUS,
    "recheck": OPUS,
    "holdfix": OPUS,
    "holdfix-exhibits": OPUS,
    "propose": OPUS,
    "propose_again": OPUS,
    "check_again": OPUS,
    "repropose": OPUS,
}


def of(call_key: str) -> str:
    """The model a run under ``call_key`` runs on; KeyError for a run no setting names."""
    return MODELS[call_key]


__all__ = ["MODELS", "OPUS", "of"]
