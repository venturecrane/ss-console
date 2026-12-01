"""Closing a held paper the attorney was told we are reviewing, and the review's other fixes (2026-11-30).

* ``deliver_by_smd --set '<label>' --reviewed '<outcome line>'`` marks a review
  row ``status: reviewed`` with its outcome; it leaves what SMD owes.
* SMD's owed line for a review row names the paper and why, and says review it.
* A set held after its audit names that on its owed line; ``--set`` still closes it.
* Two rows under one label are refused, never guessed.
* A frozen plan with no holds is byte for byte main's, and a plan from a newer
  release reads after a rollback.

Every value is invented.
"""

from __future__ import annotations

import json
from dataclasses import asdict

import pytest
from test_drafting_deliver_by_smd import _ended, _rec, _row, seat  # noqa: F401 - the real broker fixture
from test_drafting_served import FORM, HAND, SROG_SET, _owed_alerts

from jobs import job_notes
from jobs.drafting import deliver_by_smd as dbs, served, served_holds as holds, unit_holds

PAPER = '"Other Case SROGs.pdf"'
FOREIGN_LABEL = 'Responses to Special Interrogatories, Set One ("Other Case SROGs.pdf")'
REVIEW = {"set": FOREIGN_LABEL, "drafted_by": "smd", "status": served.BEING_PREPARED, "document": None,
          "review": PAPER, "reason": holds.FOREIGN.format(theirs="99-0042", ours="30-0001")}  # fmt: skip
OUTCOME = '"Other Case SROGs.pdf" was served in another case; no response is owed on this matter.'


def _delivered(seat, rows: list[dict]) -> str:
    _broker, _client, lane, _db, _q = seat
    jid = _ended(seat, "failed")
    dbs.apply(lane, dbs.plan(lane, jid, _rec(), quiet=True))
    jd = lane.job_dir(jid)
    proof = [{"file_id": f["file_id"], "size": f["bytes"], "sha256": f["sha256"]} for f in _rec()["files"]]
    (jd / "verdict.json").write_text(json.dumps([{"outcome": "delivered", "proof": {"files": proof}}]))
    (jd / "data").mkdir(exist_ok=True)
    served.write_outcomes(jd / "data", [{"set": SROG_SET, "drafted_by": "operator", "status": "filed",
                                         "document": "A.docx"}, *rows])  # fmt: skip
    return jid


# ---- --reviewed -------------------------------------------------------------------------------


def test_a_review_row_is_owed_as_a_review_with_its_reason_never_as_a_draft():
    (line,) = job_notes.owed_sets([REVIEW])
    assert line.startswith(f"review {PAPER} before any response") and "another case's number" in line


def test_reviewed_marks_the_row_reviewed_with_its_outcome_and_it_is_owed_nothing(seat):
    broker, client, lane, _db, _q = seat
    jid = _delivered(seat, [dict(REVIEW)])
    p = dbs.plan_reviewed(lane, jid, FOREIGN_LABEL, OUTCOME)
    assert p["still_owed"] == [] and p["outcome"] == OUTCOME
    dbs.apply_reviewed(lane, p)
    row = json.loads(_row(broker, jid)["delivery_json"])["served_sets"][1]
    assert (row["status"], row["outcome"], row["told"]) == ("reviewed", OUTCOME, True)
    local = json.loads((lane.job_dir(jid) / "data" / served.OUTCOMES).read_text())["sets"][1]
    assert local["status"] == "reviewed"
    assert job_notes.owed_sets(json.loads(_row(broker, jid)["delivery_json"])["served_sets"]) == []
    with pytest.raises(dbs.Refused, match="already reviewed"):
        dbs.plan_reviewed(lane, jid, FOREIGN_LABEL, OUTCOME)


def test_reviewed_is_refused_for_a_set_that_is_not_under_review_or_with_no_outcome(seat):
    _broker, _client, lane, _db, _q = seat
    jid = _delivered(seat, [dict(REVIEW), {"set": FORM, "drafted_by": "smd", "status": served.BEING_PREPARED}])
    with pytest.raises(dbs.Refused, match="not a held paper under review"):
        dbs.plan_reviewed(lane, jid, FORM, OUTCOME)
    with pytest.raises(dbs.Refused, match="outcome line"):
        dbs.plan_reviewed(lane, jid, FOREIGN_LABEL, "  ")


def test_the_cli_takes_reviewed_with_set_and_no_record():
    with pytest.raises(SystemExit):
        dbs.main(["01JOB", "--reviewed", OUTCOME])  # no --set
    with pytest.raises(SystemExit):
        dbs.main(["01JOB", "--set", FOREIGN_LABEL, "--reviewed", OUTCOME, "--told"])


# ---- a set held after its audit (``unit_holds``) ----------------------------------------------


def test_a_set_held_after_its_audit_names_why_on_its_owed_line_and_set_closes_it(seat):
    _broker, client, lane, _db, _q = seat
    reason = f"{unit_holds.CODE}: 1 audit finding(s) (DRIFTS) in the {FORM} could not be repaired; see audit-v3.md"
    held = {"set": FORM, "drafted_by": "smd", "status": served.BEING_PREPARED, "document": None,
            "held": unit_holds.why("set-2", reason)}  # fmt: skip
    (line,) = job_notes.owed_sets([held])
    assert line == f"{FORM} (held: its quality check could not be repaired, see set-2/audit-v3.md)"
    jid = _delivered(seat, [held])
    dbs.apply_set(lane, dbs.plan_set(lane, jid, json.loads(json.dumps(HAND)), FORM, quiet=True))
    assert _owed_alerts(client)[-1] == f'1 owed by SMD: tell the attorney: {FORM} filed as "Form Responses.docx"'


def test_mark_carries_the_held_reason_on_the_row(tmp_path):
    (tmp_path / unit_holds.HOLDS).write_text(json.dumps({"set-2": {"label": FORM, "reason": "x; see audit-v1.md"}}))
    rows = unit_holds.mark([{"set": SROG_SET}, {"set": FORM}], [{"served": 1, "key": "set-2"}], tmp_path)
    assert rows[0] == {"set": SROG_SET}
    assert rows[1]["held"] == "its quality check could not be repaired, see set-2/audit-v1.md"


# ---- one label, two rows ----------------------------------------------------------------------


def test_two_rows_under_one_label_are_refused_never_guessed(seat):
    _broker, _client, lane, _db, _q = seat
    same = {"set": FORM, "drafted_by": "smd", "status": served.BEING_PREPARED, "document": None}
    jid = _delivered(seat, [dict(same), dict(same)])
    with pytest.raises(dbs.Refused, match="2 served sets named"):
        dbs.plan_set(lane, jid, json.loads(json.dumps(HAND)), FORM, quiet=True)


# ---- the frozen plan across a rollback -------------------------------------------------------


def _set(n: int = 1, **more) -> served.ServedSet:
    text = "\n".join(f"SPECIAL INTERROGATORY NO. {i}:\nState example fact {i}." for i in range(1, 4))
    return served.ServedSet("special_interrogatories", n, "Defendant DELTA EXAMPLE CORPORATION", "Gamma Example", 3,
                            text, "operator", **more)  # fmt: skip


#: ``ServedSet``'s fields on main before the holds (what a rolled-back release constructs from).
_MAIN_FIELDS = {f for f in asdict(_set()) if f not in ("held", "paper")}


def _main_plan_text(got: list[served.ServedSet]) -> str:
    """main's ``plan_text`` (51cc09b22), verbatim, over main's fields."""
    rows = [{k: v for k, v in asdict(s).items() if k in _MAIN_FIELDS and not (k == "first_number" and v == 1)}
            for s in got]  # fmt: skip
    return json.dumps({"sets": rows}, indent=1)


def test_a_plan_with_no_holds_is_byte_for_byte_mains_and_old_code_reads_it():
    got = [_set(1), _set(2, first_number=26)]
    text = served.plan_text(got)
    assert text == _main_plan_text(got)
    assert all(set(r) <= _MAIN_FIELDS for r in json.loads(text)["sets"])  # ServedSet(**s) on main takes every row


def test_a_plan_written_by_a_newer_release_reads_with_unknown_keys_dropped():
    row = {**json.loads(served.plan_text([_set()]))["sets"][0], "a_later_field": "x"}
    assert served.from_plan(row) == _set()
