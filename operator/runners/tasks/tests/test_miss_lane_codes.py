"""Every lane's ordinary endings are KNOWN causes to the miss collector
(``bin/lib/miss_signature``), recomputed from the lane's own sources: the
chronology's delivery proof, each lane's outcome REASON_CODES and
proof/holds.py's tables, so a new ending added without a registry line fails.
Here, not in bin/tests: those sources import python-docx and the connector
SDK, which only the runner's venv installs.

The demand lane has no code of its own left to read (its endings' module went with its workspace kind on
2026-12-27); its codes stay in the registry for the rows already written.

Every value is invented."""

from __future__ import annotations

import pytest

from bin.lib import miss_signature as ms
from bin.lib import miss_subs as mx

WORK_KINDS = ("medchron", "demand", "negotiation", "litigation")


@pytest.fixture(scope="module")
def reg() -> ms.Registry:
    return ms.load()


def _medchron_codes() -> set[str]:
    """The chronology's endings the seat still records: its delivery proof's paged prefixes. Its own run's
    stage and exit codes went with that run on 2026-12-12 (the firm's workspace makes every chronology)."""
    from tasks import run_record as rr
    from tasks import verdict

    return {rr.code_of(p) for p in verdict.PAGED_PREFIXES} - {"uncoded"}


def _work_kind_codes() -> dict[str, set[str]]:
    from tasks import limits, retention
    from tasks import run_record as rr
    from tasks.litigation import outcome as litigation_out
    from tasks.proof import holds, watch

    shared = {rr.code_of(retention.WIPED_HOLD_REASON), rr.code_of("seat paused (sticky stop HARD_STOP)"), "exit"}
    shared |= {limits.ALLOWANCE_SETTING, limits.BUDGET_SETTING, limits.CAP_SETTING, "no_verdict", "rehearsal"}
    shared |= set(holds.PROOF_PREFIXES) | set(watch._REASON_CODES)
    return {
        ms.ANY_WORK_KIND: shared,
        "medchron": _medchron_codes(),
        "negotiation": {"inventory_unreadable"},
        "litigation": set(litigation_out.REASON_CODES) | set(holds._LITIGATION),
    }


def test_no_work_kinds_ordinary_ending_is_a_new_cause(reg):
    codes = _work_kind_codes()
    missing = {
        work_kind: sorted(c for c in codes.get(work_kind, ()) if not reg.known(work_kind, c))
        for work_kind in (*WORK_KINDS, ms.ANY_WORK_KIND)
    }
    assert {work_kind: c for work_kind, c in missing.items() if c} == {}
    assert all(reg.known(work_kind, c) for work_kind in WORK_KINDS for c in codes[ms.ANY_WORK_KIND])


def test_the_reason_code_rule_is_the_work_kinds_own():
    from tasks import run_record as rr

    reasons = ["update_held: x", "merge_lost_citation: a citation", "refused: list_matter: x", "proof run: review_held: y", "the runner exited 4 without a verdict",
                "A truncated chunk", "seat paused (sticky stop HARD_STOP)", "", "date-of-service mismatch: z"]  # fmt: skip
    assert [mx.reason_code(r) for r in reasons] == [rr.code_of(r) for r in reasons]
