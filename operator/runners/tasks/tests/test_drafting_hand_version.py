"""A later version keeps what the firm already has, or stops before it is sent
(2026-12-02, the runner's half). Every name, id and number is invented.

G3: SMD's hand filing names who filed it on its delivered audit row.
G4: a set SMD filed by hand keeps its served sets, so a later change pins each
filed response to the request numbers served.
"""

from __future__ import annotations

import json
import sqlite3

from test_drafting_deliver_by_smd import _ended, _rec, _row, seat  # noqa: F401 - ``seat`` is a fixture

from tasks.drafting import deliver_by_smd as dbs
from tasks.drafting.forms import saved

SERVED = [{"set_type": "special_interrogatories", "set_number": 1, "propounding_party": "D", "responding_party": "P",
           "request_count": 2, "request_text": "SPECIAL INTERROGATORY NO. 1: a\nSPECIAL INTERROGATORY NO. 2: b",
           "drafted_by": "operator"}]  # fmt: skip


def _delivered_meta(db: str) -> dict:
    conn = sqlite3.connect(db)
    try:
        row = conn.execute(
            "SELECT metadata FROM audit_log WHERE action_type='DRAFTING_TASK_DELIVERED' ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    return json.loads(row[0])


def test_a_hand_filing_names_who_filed_it_and_keeps_its_served_sets(seat) -> None:
    """FALSIFIER: record the fixed "smd" and nobody can say who filed the
    version the next change starts from; skip the keep and the next change's
    numbering pin is gone (``set_units.served_numbers`` reads None)."""
    broker, _client, work_kind, db, _q = seat
    jid = _ended(seat, "stopped")
    data = work_kind.task_dir(jid) / "data"
    data.mkdir(parents=True)
    (data / "served-plan.json").write_text(json.dumps({"sets": SERVED}))
    (data / saved.UNIT_FILE).write_text(json.dumps({"label": "x", "answers": [{"number": "1.1"}]}))
    dbs.apply(work_kind, dbs.plan(work_kind, jid, _rec(), by="pat"))
    assert _row(broker, jid)["state"] == "delivered"
    assert _delivered_meta(db)["by"] == "smd:pat"
    kept = json.loads((work_kind.run_dir / saved.STORE / f"{jid}.json").read_text())
    assert kept["served"] == SERVED
    assert kept["units"] == []  # the task's own form values are not what SMD filed by hand


def test_a_hand_filing_without_a_person_records_none(seat) -> None:
    _broker, _client, work_kind, db, _q = seat
    jid = _ended(seat, "failed")
    dbs.apply(work_kind, dbs.plan(work_kind, jid, _rec()))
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
