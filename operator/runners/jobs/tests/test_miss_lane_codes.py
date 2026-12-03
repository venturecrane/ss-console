"""Every lane's ordinary endings are KNOWN causes to the miss collector
(``bin/lib/miss_signature``), recomputed from the lane's own sources: the
chronology DAG's stages and exit maps, each lane's outcome REASON_CODES and
proof/holds.py's tables, so a new ending added without a registry line fails.
Here, not in bin/tests: those sources import python-docx and the connector
SDK, which only the runner's venv installs.

Every value is invented."""

from __future__ import annotations

import pytest

from bin.lib import miss_signature as ms
from bin.lib import miss_subs as mx

LANES = ("medchron", "demand", "negotiation", "litigation", "casefile", "records")


@pytest.fixture(scope="module")
def reg() -> ms.Registry:
    return ms.load()


def _medchron_codes() -> set[str]:
    from jobs import run_record as rr
    from jobs.medchron import dag, unit_proof

    seq = [*dag.stages(), *dag.stages(update=True), dag.AUDIT_LOOP]
    out = {s.name for s in seq}  # a stage that raises ends "<stage>: the stage stopped ..."
    out |= {rr.code_of(r) for s in seq for outcome, r in s.exit_map.values() if outcome != "current"}
    out |= {rr.code_of(p) for p in unit_proof.PAGED_PREFIXES} | {"identity", "upload", "list_matter"}
    return out - {"uncoded"}


def _lane_codes() -> dict[str, set[str]]:
    from jobs import limits, retention
    from jobs import run_record as rr
    from jobs.casefile import outcome as casefile_out
    from jobs.demand import outcome as demand_out
    from jobs.demand import run as demand_run
    from jobs.litigation import outcome as litigation_out
    from jobs.proof import holds, watch
    from jobs.records import outcome as records_out

    shared = {rr.code_of(retention.WIPED_HOLD_REASON), rr.code_of("seat paused (sticky stop HARD_STOP)"), "exit"}
    shared |= {limits.ALLOWANCE_SETTING, limits.BUDGET_SETTING, limits.CAP_SETTING, "no_verdict", "rehearsal"}
    shared |= set(holds.PROOF_PREFIXES) | set(watch._REASON_CODES)
    return {
        ms.ANY_LANE: shared,
        "medchron": _medchron_codes(),
        "demand": set(demand_out.REASON_CODES) | {demand_run.FINAL_PASS_UNSETTLED},
        "negotiation": {"inventory_unreadable"},
        "litigation": set(litigation_out.REASON_CODES) | set(holds._LITIGATION),
        "casefile": set(casefile_out.REASON_CODES) | set(holds._CASEFILE),
        "records": set(records_out.REASON_CODES) | set(holds._RECORDS),
    }


def test_no_lanes_ordinary_ending_is_a_new_cause(reg):
    codes = _lane_codes()
    missing = {lane: sorted(c for c in codes[lane] if not reg.known(lane, c)) for lane in (*LANES, ms.ANY_LANE)}
    assert {lane: c for lane, c in missing.items() if c} == {}
    assert all(reg.known(lane, c) for lane in LANES for c in codes[ms.ANY_LANE])


def test_the_reason_code_rule_is_the_lanes_own():
    from jobs import run_record as rr
    from jobs.medchron import dag

    reasons = [r for s in [*dag.stages(), *dag.stages(update=True)] for _, r in s.exit_map.values()]
    reasons += ["refused: list_matter: x", "proof run: review_held: y", "the runner exited 4 without a verdict",
                "A truncated chunk", "seat paused (sticky stop HARD_STOP)", "", "date-of-service mismatch: z"]  # fmt: skip
    assert [mx.reason_code(r) for r in reasons] == [rr.code_of(r) for r in reasons]
