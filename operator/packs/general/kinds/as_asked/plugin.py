"""Do what the firm asked (``as_asked``): the hand-over's general kind. Its steps are handover/flow.py."""

from __future__ import annotations

from typing import Any

from packs.general.handover import flow
from workrunner.api import CheckVerdict, Ctx, Outcome, Retry


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    if ctx.should_pause():
        return Retry()
    return flow.STEPS[step_id](ctx)


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    """The runner checks nothing about what an agent read: the second read and code's proofs are the check."""
    return CheckVerdict(ok=True)
