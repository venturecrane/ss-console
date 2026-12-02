"""Every lane's ordinary endings are KNOWN causes (2026-12-02): the registry
listed only drafting's codes, so every chronology ending read as a NEW CAUSE.
Each lane's codes are recomputed here from the lane's own sources (the
chronology DAG's stages and exit maps, each lane's outcome REASON_CODES,
proof/holds.py's tables), so a new ending added without a registry line fails.

Every value is invented."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml

from bin.lib import miss_derive as md
from bin.lib import miss_signature as ms
from bin.lib import miss_subs as mx

OPERATOR = Path(__file__).resolve().parents[2]
J1 = "01KTJ0BX0000000000000000A1"
LANES = ("medchron", "demand", "negotiation", "litigation", "casefile", "records")


@pytest.fixture(scope="module")
def reg() -> ms.Registry:
    return ms.load()


def _jobs_import() -> None:
    for p in (OPERATOR / "runners" / "jobs", OPERATOR):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))


def _row(action: str, minute: int, **meta) -> dict:
    return {"id": f"{action}-{minute}", "ts": f"2026-12-02T15:{minute:02d}:00.000Z", "action_type": action,
            "metadata": json.dumps(meta)}  # fmt: skip


def _medchron_codes() -> set[str]:
    _jobs_import()
    from jobs import run_record as rr
    from jobs.medchron import dag, unit_proof

    seq = [*dag.stages(), *dag.stages(update=True), dag.AUDIT_LOOP]
    out = {s.name for s in seq}  # a stage that raises ends "<stage>: the stage stopped ..."
    out |= {rr.code_of(r) for s in seq for outcome, r in s.exit_map.values() if outcome != "current"}
    out |= {rr.code_of(p) for p in unit_proof.PAGED_PREFIXES} | {"identity", "upload", "list_matter"}
    return out - {"uncoded"}


def _lane_codes() -> dict[str, set[str]]:
    _jobs_import()
    from jobs import limits, retention
    from jobs import run_record as rr
    from jobs.casefile import outcome as casefile_out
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
        "demand": {demand_run.FINAL_PASS_UNSETTLED, "demand_allowance_per_cycle", "review_unfinished", "filing"},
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


def test_a_lane_code_is_known_only_on_its_own_lane(reg):
    assert reg.known("medchron", "vision") and not reg.known("records", "vision")
    assert reg.known("litigation", "leak_found") and not reg.known("medchron", "leak_found")


def test_the_reason_code_rule_is_the_lanes_own():
    _jobs_import()
    from jobs import run_record as rr
    from jobs.medchron import dag

    reasons = [r for s in [*dag.stages(), *dag.stages(update=True)] for _, r in s.exit_map.values()]
    reasons += ["refused: list_matter: x", "proof run: review_held: y", "the runner exited 4 without a verdict",
                "A truncated chunk", "seat paused (sticky stop HARD_STOP)", "", "date-of-service mismatch: z"]  # fmt: skip
    assert [mx.reason_code(r) for r in reasons] == [rr.code_of(r) for r in reasons]


def test_a_chronology_refusal_keeps_its_own_code_not_the_refused_prefix(reg):
    rows = [_row("MEDCHRON_JOB_SUBMITTED", 0, job_id=J1),
            _row("MEDCHRON_JOB_FAILED", 1, job_id=J1,
                 reason="refused: list_matter: the matter already holds a delivered chronology")]  # fmt: skip
    (m,) = md.misses_from_rows(rows, reg)
    assert (m.lane, m.code, reg.known(m.lane, m.code)) == ("medchron", "list_matter", True)


def test_update_held_takes_a_sub_for_every_needle_proof_holds_classifies(reg):
    _jobs_import()
    from jobs.proof import holds

    for needle, _cls, _page in holds._UPDATE_HELD:
        assert mx.words_sub(reg, "update_held", f"update_held: the new records {needle} x"), needle
    rows = [_row("MEDCHRON_JOB_SUBMITTED", 0, job_id=J1),
            _row("MEDCHRON_JOB_HELD", 1, job_id=J1,
                 reason="update_held: two files carry the newest date; last output: name a different person")]  # fmt: skip
    (m,) = md.misses_from_rows(rows, reg)
    assert (m.event, m.code, m.sub) == ("held", "update_held", "which_chronology")  # the last output is never read


def test_a_words_entry_for_a_sub_the_code_does_not_have_is_refused(tmp_path):
    doc = yaml.safe_load(ms.REGISTRY.read_text(encoding="utf-8"))
    doc["sub_codes"]["update_held"]["words"]["not_a_sub"] = "x"
    (tmp_path / "r.yaml").write_text(yaml.safe_dump(doc))
    with pytest.raises(ms.RegistryError):
        ms.load(tmp_path / "r.yaml")
