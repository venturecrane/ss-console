"""A later version keeps what the firm already has, or stops before it is sent
(2026-12-02, the runner's half). Every name, id and number is invented.

G3: SMD's hand filing names who filed it on its delivered audit row.
G4: a set SMD filed by hand keeps its served sets, so a later change pins each
filed response to the request numbers served; a whole-number set whose served
numbers are not on record stops before anything is edited or filed.
"""

from __future__ import annotations

import json
import sqlite3

from test_drafting_deliver_by_smd import _ended, _rec, _row, seat  # noqa: F401 - ``seat`` is a fixture
from test_drafting_revise_set import ANSWERS, NAMES, SetSeat, _run, _three, response_doc, world  # noqa: F401

from jobs.drafting import deliver_by_smd as dbs
from jobs.drafting.forms import saved

SERVED = [{"set_type": "special_interrogatories", "set_number": 1, "propounding_party": "D", "responding_party": "P",
           "request_count": 2, "request_text": "SPECIAL INTERROGATORY NO. 1: a\nSPECIAL INTERROGATORY NO. 2: b",
           "drafted_by": "operator"}]  # fmt: skip


def _delivered_meta(db: str) -> dict:
    conn = sqlite3.connect(db)
    try:
        row = conn.execute(
            "SELECT metadata FROM audit_log WHERE action_type='DRAFTING_JOB_DELIVERED' ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    return json.loads(row[0])


def test_a_hand_filing_names_who_filed_it_and_keeps_its_served_sets(seat) -> None:
    """FALSIFIER: record the fixed "smd" and nobody can say who filed the
    version the next change starts from; skip the keep and the next change's
    numbering pin is gone (``set_units.served_numbers`` reads None)."""
    broker, _client, lane, db, _q = seat
    jid = _ended(seat, "stopped")
    data = lane.job_dir(jid) / "data"
    data.mkdir(parents=True)
    (data / "served-plan.json").write_text(json.dumps({"sets": SERVED}))
    (data / saved.UNIT_FILE).write_text(json.dumps({"label": "x", "answers": [{"number": "1.1"}]}))
    dbs.apply(lane, dbs.plan(lane, jid, _rec(), by="pat"))
    assert _row(broker, jid)["state"] == "delivered"
    assert _delivered_meta(db)["by"] == "smd:pat"
    kept = json.loads((lane.run_dir / saved.STORE / f"{jid}.json").read_text())
    assert kept["served"] == SERVED
    assert kept["units"] == []  # the job's own form values are not what SMD filed by hand


def test_a_hand_filing_without_a_person_records_none(seat) -> None:
    _broker, _client, lane, db, _q = seat
    jid = _ended(seat, "failed")
    dbs.apply(lane, dbs.plan(lane, jid, _rec()))
    assert "by" not in _delivered_meta(db)


def test_the_command_requires_who_filed_it(seat, tmp_path) -> None:
    rec = tmp_path / "rec.json"
    rec.write_text(json.dumps(_rec()))
    try:
        dbs.main(["01JANYJOBAAAAAAAAAAAAAAAAA", str(rec), "--dry-run"])
    except SystemExit as exc:
        assert exc.code == 2
    else:
        raise AssertionError("a whole-job record without --by was accepted")


def test_a_whole_number_set_with_no_served_record_stops_before_anything_is_filed(world) -> None:
    """FALSIFIER: accept 1 to N on a guess and a set served 26 to 50 is
    revised against numbers nobody checked."""
    seat = SetSeat({"file-special": (NAMES["special"], response_doc("special"))})
    v, client, _jd = _run(world, seat, ANSWERS, served=False)
    assert v.outcome == "failed" and "served request numbers are not on record" in v.reason, v.reason
    assert client.calls == [] and seat.sent == []


def test_a_form_set_numbered_by_the_form_needs_no_served_record(world) -> None:
    seat = SetSeat({"file-form": (NAMES["form"], response_doc("form"))})
    v, _client, _jd = _run(world, seat, ANSWERS, served=False)
    assert v.outcome != "failed" or "not on record" not in str(v.reason), v.reason


def test_the_served_records_pin_every_set(world) -> None:
    v, _client, _jd = _run(world, _three(), ANSWERS)
    assert v.outcome == "delivered", v.reason


def _notes(tmp_path, line: str):
    import docx

    from jobs.demand import deliver

    filed = deliver.render_plain("# Notes\n\n1. One.\n\n2. Two.\n", tmp_path, "Attorney Notes.docx", "Example Firm")
    d = docx.Document(str(filed))
    d.add_paragraph(line)  # staff's own line, typed in Word after delivery
    d.save(str(filed))
    return filed


def test_staff_notes_that_print_back_are_the_base(tmp_path) -> None:
    from jobs.drafting.revise import prior

    md = prior.proven_notes(_notes(tmp_path, "Call the adjuster Monday."), "Example Firm", tmp_path)
    assert "1. One." in md and "Call the adjuster Monday." in md


def test_staff_notes_the_read_back_would_change_stop_before_anything_is_filed(tmp_path) -> None:
    """FALSIFIER: keep ``notes_md`` unproven and staff's literal "*not*" is
    filed back as italics, a line the firm never wrote."""
    import pytest

    from jobs.drafting.outcome import DraftingFailed
    from jobs.drafting.revise import prior

    with pytest.raises(DraftingFailed, match="revise_base_unproven: the filed attorney notes"):
        prior.proven_notes(_notes(tmp_path, "Offer is 5 * 3 and *not* final."), "Example Firm", tmp_path)
