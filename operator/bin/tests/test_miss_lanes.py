"""Every lane's ordinary endings are KNOWN causes (2026-12-02): the registry
listed only drafting's codes, so every chronology ending read as a NEW CAUSE.
Each lane's codes are recomputed from the lane's own sources (the chronology
DAG's stages and exit maps, each lane's outcome REASON_CODES, proof/holds.py's
tables) in runners/jobs/tests/test_miss_lane_codes.py, which runs where the
runner's own packages are installed; a new ending added without a registry
line fails there.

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


def test_a_lane_code_is_known_only_on_its_own_lane(reg):
    assert reg.known("medchron", "vision") and not reg.known("records", "vision")
    assert reg.known("litigation", "leak_found") and not reg.known("medchron", "leak_found")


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


# -- the request endings the second history run read as NEW (2026-12-02) ---------------------

#: The reply relay's hold codes, read from the overlay plugin's own hint table.
REPLY_HINTS = OPERATOR / "hermes-smd-overlay" / "plugins" / "hermes-smd-reply" / "notice.py"


def _reply_holds() -> set[str]:
    import ast

    tree = ast.parse(REPLY_HINTS.read_text(encoding="utf-8"))
    for n in ast.walk(tree):
        if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == "_REASON_HINTS":
            assert isinstance(n.value, ast.Dict)
            return {k.value for k in n.value.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)}
    return set()


def _request_ending_codes() -> dict[str, set[str]]:
    _jobs_import()
    from bin.lib import miss_history as mh
    from bin.lib import work_health as wh
    from jobs.proof import gate

    return {
        ms.ANY_LANE: ({"job_stopped"} & set(gate.CODES)) | ({"duplicate_reply"} & _reply_holds())
        | ({"superseded"} & set(wh._CLOSED_REASONS)),
        "drafting": set(mh.CENSUS_STOP_CODES),
    }  # fmt: skip


def test_the_request_endings_the_second_run_read_as_new_are_known(reg):
    codes = _request_ending_codes()
    assert codes[ms.ANY_LANE] == {"job_stopped", "duplicate_reply", "superseded"}  # each still in its source
    assert codes["drafting"] == {"no_job_created", "none", "asked_back"}
    from bin.lib import miss_history as mh

    history = mh.with_census(reg)
    assert sorted(c for cs in codes.values() for c in cs if not history.known("drafting", c)) == []
    assert all(reg.known(lane, c) for lane in LANES for c in codes[ms.ANY_LANE])
    # The census's codes are known to a history run only: live, no lane writes them (r38 P3).
    assert not any(reg.known("drafting", c) for c in codes["drafting"])


# -- chronology codes from PRs not yet on main ----------------------------------------------

#: Sent by the chronology session 2026-12-02. A code missing from the registry
#: FAILS (never skips); once its PR merges, ``_medchron_codes``
#: (runners/jobs/tests/test_miss_lane_codes.py) recomputes what the DAG emits. #4316's merge exits 3 to 5 join this list when final.
PENDING_MEDCHRON = {"render_unmeasured": "#4315", "redo_no_collapse": "#4315", "redo_unseeded": "#4315",
                    "redo_refused": "#4315", "merge": "#4316", "merge_lost_citation": "#4316",
                    "merge_lost_paragraph": "#4316", "merge_lost_entry": "#4316", "merge_lost_fact": "#4316"}  # fmt: skip
#: The reasons as the chronology heads write them (#4316 1aa2b8c53: medchron/dag.py merge exit 1,
#: stages/merge.py FALSIFIED 3-6; #4315 83da73cad: stages/render.py, medchron_redo.py): each must
#: read as its own code, never as "merge".
PENDING_REASONS = {
    "merge: the model could not merge a routed cluster": "merge",
    "merge_lost_citation: the merge falsifier found a citation lost": "merge_lost_citation",
    "merge_lost_paragraph: the merge falsifier found a paragraph lost": "merge_lost_paragraph",
    "merge_lost_entry: the merge falsifier found an entry lost": "merge_lost_entry",
    "merge_lost_fact: the merge falsifier found a fact of a sentence stated once lost": "merge_lost_fact",
    "render_unmeasured: render: the redo's new document pages could not be measured": "render_unmeasured",
    "redo_no_collapse: render: the redo's record does not show each visit written once": "redo_no_collapse",
    "redo_refused:not_root: a redo of a delivered chronology is SMD's act on the seat": "redo_refused",
}
REDO_SUBS = ("not_root", "not_delivered", "superseded", "update_row", "not_newest", "other_client", "bad_request")


def test_every_pending_chronology_code_is_registered(reg):
    assert sorted(c for c in PENDING_MEDCHRON if not reg.known("medchron", c)) == []
    assert reg.sub_codes["redo_refused"] == frozenset(REDO_SUBS)


def test_each_chronology_reason_reads_as_its_registered_code(reg):
    got = {r: mx.reason_code(r) for r in PENDING_REASONS}
    assert got == PENDING_REASONS
    assert all(reg.known("medchron", c) for c in got.values())


def test_a_redo_refusal_takes_its_sub_from_its_own_head(reg):
    for sub in REDO_SUBS:
        assert mx.words_sub(reg, "redo_refused", f"redo_refused:{sub}: the job named is x") == sub
    assert mx.reason_code("redo_refused:not_root: x") == "redo_refused"
    assert mx.words_sub(reg, "redo_refused", "redo_refused: no sub named") == ""


# -- visit first (plan chron-visit-first, 2026-12-03) ---------------------------------------

#: The visit-first exits as medchron/dag.py writes them: visit_cut refused (3, 4)
#: and incomplete (75); map held (2); visit_check held (2, 3) and incomplete (75).
VISIT_FIRST_REASONS = {
    "visit_cut refused: the redo began in a form this release no longer runs": "visit_cut",
    "visit_cut refused: the partition invariant failed (a page line in no kept section)": "visit_cut",
    "visit_cut incomplete: an index request was refused or cut off after its retries": "visit_cut",
    "map held: a visit packet's answer holds zero or several entries": "map",
    "visit_check held: a number, drug or negation is not on a page its entry cites": "visit_check",
    "visit_check held: a visit has more than one entry after the re-cut": "visit_check",
    "visit_check incomplete: a repair request was refused or cut off after its retries": "visit_check",
}


@pytest.mark.parametrize(("reason", "code"), sorted(VISIT_FIRST_REASONS.items()))
def test_each_visit_first_ending_reads_as_a_known_chronology_code(reg, reason, code):
    assert mx.reason_code(reason) == code
    assert reg.known("medchron", code) and not reg.known("records", code)


def test_the_retired_visit_once_ending_stays_known_for_rows_written_before_the_release(reg):
    assert reg.known("medchron", "visit_once")


# -- a job's request and kind come from its submission only (2026-12-07) ---------------------

TAKEN = "workrunner: taken by the firm's workspace (medical-chronology-maintainer)"
NOTE = "lane_unproven: medical-chronology-maintainer"


@pytest.mark.parametrize(
    "note",
    [
        # The lane gate's same-state note on a waiting chronology is a SUBMITTED row of its own.
        {"state": "submitted", "reason": NOTE},
        # A release written before RELEASED existed: a transition row, back to the waiting state.
        {"state": "submitted", "prev_state": "running", "reason": NOTE},
    ],
)
def test_a_later_submitted_row_never_blanks_the_jobs_request_or_kind(reg, note):
    """FALSIFIER: let every SUBMITTED row set the request and the miss loses the
    request it came from, so the hourly collector misattributes it."""
    rows = [_row("MEDCHRON_JOB_SUBMITTED", 1, job_id=J1, request_ref="<chron@firm>", units=3),
            _row("MEDCHRON_JOB_RUNNING", 2, job_id=J1, state="running", reason=TAKEN),
            _row("MEDCHRON_JOB_SUBMITTED", 3, job_id=J1, **note),
            _row("MEDCHRON_JOB_FAILED", 4, job_id=J1, state="failed", reason="vision: x")]  # fmt: skip
    misses = md.Deriver(reg).feed(rows).misses()
    assert {(m.request, m.kind, m.code) for m in misses} == {
        ("<chron@firm>", "medchron", "vision"),
        # The note is the chronology's lane-gate hold, counted as the drafting lane's LANE_HELD row is.
        ("<chron@firm>", "medchron", "lane_unproven"),
    }


def test_a_released_row_keeps_the_jobs_request(reg):
    rows = [_row("RECORDS_JOB_SUBMITTED", 1, job_id=J1, request_ref="<rec@firm>", requested_by="a@firm"),
            _row("RECORDS_JOB_RUNNING", 2, job_id=J1, state="running", reason=TAKEN),
            _row("RECORDS_JOB_RELEASED", 3, job_id=J1, state="queued", prev_state="running", reason=NOTE),
            _row("RECORDS_JOB_FAILED", 4, job_id=J1, state="failed", reason="scope_unresolved: x")]  # fmt: skip
    misses = md.Deriver(reg).feed(rows).misses()
    assert {(m.request, m.kind, m.code) for m in misses} == {
        ("<rec@firm>", "records", "scope_unresolved"),
        ("<rec@firm>", "records", "lane_unproven"),  # handed back to the lane gate's wait: a hold there
    }
