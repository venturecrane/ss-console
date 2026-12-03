"""A later version keeps what the firm already has, or stops before it is sent
(2026-12-02, the runner's half). Every name, id and number is invented.

G3: SMD's hand filing names who filed it on its delivered audit row.
G4: a set SMD filed by hand keeps its served sets, so a later change pins each
filed response to the request numbers served, and one owed set filed later
(``--set``) refreshes them, keeping the job's own form records.
"""

from __future__ import annotations

import json
import sqlite3

from test_drafting_deliver_by_smd import _ended, _rec, _row, seat  # noqa: F401 - ``seat`` is a fixture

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


def test_an_owed_set_filed_later_refreshes_the_kept_served_sets(seat) -> None:
    """FALSIFIER: skip the refresh and the store still says the set is being
    prepared by us, so a later change finds no filed document for it."""
    from test_drafting_served import FORM, HAND, _delivered_with_owed

    from jobs.drafting import served

    _broker, _client, lane, _db, _q = seat
    jid = _delivered_with_owed(seat, [FORM])
    data = lane.job_dir(jid) / "data"
    (data / saved.SERVED_FILES["served"]).write_text(json.dumps({"sets": SERVED}))
    store = lane.run_dir / saved.STORE / f"{jid}.json"
    store.parent.mkdir(parents=True, exist_ok=True)
    unit = {"label": "x", "answers": [{"number": "1.1"}]}
    store.write_text(json.dumps({"job_id": jid, "matter_id": "", "units": [unit]}))
    dbs.apply_set(lane, dbs.plan_set(lane, jid, json.loads(json.dumps(HAND)), FORM, quiet=True))
    kept = json.loads(store.read_text())
    form = [r for r in kept["served_outcomes"] if r["set"] == FORM]
    assert form and form[0]["status"] == served.FILED and form[0]["document"] == "Form Responses.docx"
    assert kept["served"] == SERVED
    assert kept["units"] == [unit]  # the runner's own form records stay as the lane kept them
