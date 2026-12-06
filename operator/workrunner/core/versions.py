"""A job meets new code: its kind's declaration changed between its claims. Builder C owns this file.

A job continues when its saved version is the current one, or is in the new
declaration's ``resumes_from`` and every step with a saved result still exists
(``kind_version_moved``). Otherwise help opens with
``kind_version_incompatible``. A kind with no loadable declaration at claim
opens help with ``kind_missing`` (D16).
"""

from __future__ import annotations

from workrunner.core import store
from workrunner.core.runtime import Claim, Runtime


def check_at_claim(rt: Runtime, claim: Claim) -> bool:
    """True when the claim may run its steps on ``claim.decl``; False after opening help (claim released)."""
    saved = int(store.job(rt.store.conn, claim.job_id)["kind_version"])
    if saved == claim.decl.version:
        return True
    raise NotImplementedError("builder C: versions.check_at_claim (a job saved on another kind version)")


def on_kind_missing(rt: Runtime, job_id: int, epoch: int) -> None:
    """At claim, the job's kind has no loadable declaration: help with ``kind_missing`` at the job's
    cursor step (None when it never reached one). The job keeps its state until claimed (risk 6).
    """
    raise NotImplementedError("builder C: versions.on_kind_missing (D16)")
