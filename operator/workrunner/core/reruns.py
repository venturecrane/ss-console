"""Re-runs (D11, D12). Builder C owns this file.

On a queued, running, waiting or helped job a re-run merges into the same
generation (later values win per key); while running or in help it is held
(``rerun_held``, ``jobs.pending_rerun_json``) until the step boundary or the
end of help. On an ended job it starts a new generation (``rerun_started``,
a new "Got it."). Applying one walks the steps from the first: a step whose
input hash still matches records ``step_reused``.
"""

from __future__ import annotations

from workrunner.core import store
from workrunner.core.runtime import Claim, Runtime


def apply_at_boundary(rt: Runtime, claim: Claim) -> bool:
    """Between steps of a claim: apply a held re-run. True when one was applied (the walk starts over)."""
    if store.job(rt.store.conn, claim.job_id)["pending_rerun_json"] is None:
        return False
    raise NotImplementedError("builder C: reruns.apply_at_boundary (a held re-run)")
