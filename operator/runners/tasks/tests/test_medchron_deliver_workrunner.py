"""`tasks.medchron.deliver_by_smd --by workrunner`: the workspace's chronology
delivery, recorded once, as the Operator's own, debiting exactly the pages read
and the run's own cost (2026-12-07, the chronology's move onto the rebuilt task
runner).

What each group stands against:

* the digest: a confirm whose answer was lost and is sent again would record
  the delivery twice and wake two replies to the firm;
* the attribution: a delivery the Operator finished stamped ``by: smd`` reads as
  SMD stepping in, and the kind's "finished with nobody" count never moves;
* the pages: a covered file with no pages read is skipped by the next update
  with none of it in the chronology, and an update that re-lists covered files
  debits their pages twice;
* the cost: a run's cost written twice, or a page read at no recorded cost (its
  pages never debit the cycle).

The last tests run on the lifecycle matrix's real seat and real broker, so the
allowance and the month's cost are read from the real ledger.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

import test_deliver_by_smd as base

from tasks import workspace_take
from document_deliverables.seat.wire.broker_client import BrokerError
from tasks.medchron import deliver_by_smd as dbs
from tasks.medchron import work_kind as kind_mod

TASK = base.TASK
SHA = "b" * 64
RECORD: dict[str, Any] = {
    "cents": 2750,
    "folder_id": "folder-7",
    "files": [{"file_id": "file-new", "name": "Chronology.docx", "bytes": 737000, "sha256": SHA}],
    "exhibits": ["ex-1"],
    "covered": {"covered": ["d1", "d2"], "uncovered": ["d3"], "pulled": 3},
    "read": [{"file_id": "d1", "pages": [1, 2, 3]}, {"file_id": "d2", "pages": [4, 7]}],
}
TAKEN = {"claimed": False, "state": dbs.DOCUMENT_DELIVERABLES}
#: The ledger row of a task the firm's workspace took (``workspace_task take``).
TAKEN_ROW = {
    "state": "running",
    "reason": "workrunner: taken by the firm's workspace (medical-chronology-maintainer)",
    "cents": 0,
}


class _Broker(base._Broker):
    """The fake broker, keeping the columns a status read projects, and the
    matter's delivered coverage an update is checked against."""

    def __init__(self) -> None:
        super().__init__()
        self.matter_covered: list[str] = []
        self.fail_proof = False

    def record(self, task_id, state, fields):
        out = super().record(task_id, state, fields)
        row = self.rows[task_id]
        for k in ("folder_id", "pages", "cents", "documents"):
            if k in fields:
                row[k] = fields[k]
        if "covered" in fields:
            row["covered_json"] = json.dumps(fields["covered"], sort_keys=True)
        return out

    def _request(self, req):
        if req["action"] == "medchron_task_status" and "matter_id" in req:
            return {"ok": True, "matter": {"covered_document_ids": list(self.matter_covered)}}
        if req["action"] == "delivery_proof_record" and self.fail_proof:
            self.fail_proof = False
            raise BrokerError("the broker went away")
        return super()._request(req)


def _seat(tmp_path: Path, *, row: dict | None = None, state: dict | None = None):
    d, _ = base._seat(tmp_path, row_state="running", state=dict(state or TAKEN))
    broker = _Broker()
    broker.rows[TASK] = dict(row or TAKEN_ROW)
    d.broker = broker
    return d, broker


def _rec(**over: Any) -> dict[str, Any]:
    return {**json.loads(json.dumps(RECORD)), **over}


def _main(d, monkeypatch, tmp_path, *args: str, record: dict | None = None) -> int:
    path = tmp_path / "record.json"
    path.write_text(json.dumps(record or RECORD))
    monkeypatch.setattr(kind_mod, "build", lambda: d)
    return dbs.main([TASK, str(path), "--by", dbs.DOCUMENT_DELIVERABLES, *args])


def _digest(capsys) -> str:
    out = capsys.readouterr().out
    return json.loads(out[: out.rindex("}") + 1])["digest"]


# -- the digest -------------------------------------------------------------


def test_the_dry_run_prints_the_digest_and_the_confirm_records_it(tmp_path, monkeypatch, capsys):
    d, broker = _seat(tmp_path)
    assert _main(d, monkeypatch, tmp_path, "--dry-run") == 0
    dig = _digest(capsys)
    assert broker.records == []
    assert _main(d, monkeypatch, tmp_path, "--confirm", dig) == 0
    assert [s for _, s, _f in broker.records] == ["delivered"]
    assert d._daemon_state(TASK)["recorded_digest"] == dig


def test_a_live_run_without_the_digest_or_with_another_is_refused(tmp_path, monkeypatch, capsys):
    d, broker = _seat(tmp_path)
    assert _main(d, monkeypatch, tmp_path) == 2
    assert _main(d, monkeypatch, tmp_path, "--confirm", "0" * 16) == 2
    assert "needs --confirm" in capsys.readouterr().err
    assert broker.records == [] and d._daemon_state(TASK)["state"] == dbs.DOCUMENT_DELIVERABLES


def test_the_digest_covers_every_fact_recorded():
    """FALSIFIER: a fact left out of the digest could change between the dry
    run and the confirm without the confirm noticing."""

    def digest(rec: dict[str, Any], **kw: Any) -> str:
        fields = dbs.parse_record(rec, workrunner=True)
        return dbs.record_digest(TASK, fields, **{"update": False, "notify": True, "by": "workrunner", **kw},
                                 read=dbs._page_numbers(rec))  # fmt: skip

    one = digest(_rec())
    changed = [
        _rec(cents=2751),
        _rec(folder_id="folder-8"),
        _rec(files=[{**RECORD["files"][0], "sha256": "c" * 64}]),
        _rec(files=[{**RECORD["files"][0], "bytes": 737001}]),
        _rec(read=[{"file_id": "d1", "pages": [1, 2, 3]}, {"file_id": "d2", "pages": [4, 8]}]),
        _rec(covered={"covered": ["d1", "d2"], "uncovered": ["d4"], "pulled": 3}),
        _rec(exhibits=["ex-2"]),
    ]
    for rec in changed:
        assert digest(rec) != one, rec
    assert digest(_rec(), update=True) != one
    assert digest(_rec(read=list(reversed(RECORD["read"])))) == one  # the order a caller lists them in is not a fact


def test_the_digests_are_the_ones_the_release_before_gives(tmp_path):
    """A delivery planned on one release is confirmed on the next by its digest. The words it is made of ("job" is one)
    are no name of ours to change: both values are what the release of 2026-12-31 gives for the same facts."""
    rec, task = _rec(), "01M1CWACT2NSB1WFSZXD3KQK5F"
    told = {"update": False, "notify": True, "by": "workrunner", "read": dbs._page_numbers(rec)}
    assert dbs.record_digest(task, dbs.parse_record(rec, workrunner=True), **told) == "a4579c38f34734ed"
    d, broker = _seat(tmp_path, row={"state": "delivered", "folder_id": "folder-7"})
    broker.rows[task] = broker.rows[TASK]
    assert dbs.plan_addition(d, task, {"files": rec["files"]}, by="a")["digest"] == "3d797625716aeba4"


def test_a_repeated_confirm_after_a_lost_answer_records_nothing_and_exits_zero(tmp_path, monkeypatch, capsys):
    """Risk 9c: the seat recorded the delivery and its answer was lost; the
    workspace sends the same confirm again."""
    d, broker = _seat(tmp_path)
    _main(d, monkeypatch, tmp_path, "--dry-run")
    dig = _digest(capsys)
    assert _main(d, monkeypatch, tmp_path, "--confirm", dig) == 0
    state = (d.task_dir(TASK) / "daemon.json").read_text()
    proofs = len(broker.proof_requests)
    capsys.readouterr()
    assert _main(d, monkeypatch, tmp_path, "--confirm", dig) == 0
    assert "already recorded" in capsys.readouterr().out
    assert len(broker.records) == 1 and len(broker.proof_requests) == proofs
    assert (d.task_dir(TASK) / "daemon.json").read_text() == state
    # A fresh dry run says the same, with the same digest, so the caller's
    # dry-run-then-confirm also lands on "already recorded".
    assert _main(d, monkeypatch, tmp_path, "--dry-run") == 0
    assert _digest(capsys) == dig


def test_a_confirm_cut_short_is_finished_by_the_same_confirm(tmp_path, monkeypatch, capsys):
    """The delivered row landed and the proof call failed: the same confirm
    writes the proof and the daemon state, and never the ledger rows again."""
    d, broker = _seat(tmp_path)
    _main(d, monkeypatch, tmp_path, "--dry-run")
    dig = _digest(capsys)
    broker.fail_proof = True
    assert _main(d, monkeypatch, tmp_path, "--confirm", dig) == 3
    assert [s for _, s, _f in broker.records] == ["delivered"]
    assert d._daemon_state(TASK)["state"] == dbs.DOCUMENT_DELIVERABLES
    assert _main(d, monkeypatch, tmp_path, "--confirm", dig) == 0
    assert [s for _, s, _f in broker.records] == ["delivered"]  # no second delivered record
    assert [r for r in broker.proof_requests if r["action"] == "delivery_proof_record"]
    st = d._daemon_state(TASK)
    assert st["state"] == "delivered" and st["recorded_digest"] == dig


def test_another_record_on_a_delivered_task_is_refused(tmp_path, monkeypatch, capsys):
    d, broker = _seat(tmp_path)
    _main(d, monkeypatch, tmp_path, "--dry-run")
    assert _main(d, monkeypatch, tmp_path, "--confirm", _digest(capsys)) == 0
    assert _main(d, monkeypatch, tmp_path, "--dry-run", record=_rec(cents=9999)) == 2
    assert len(broker.records) == 1


# -- who delivered it -------------------------------------------------------


def test_the_work_runners_delivery_is_the_operators_own(tmp_path):
    d, broker = _seat(tmp_path)
    p = dbs.plan(d, TASK, _rec(), update=False, by=dbs.DOCUMENT_DELIVERABLES)
    dbs.apply(d, p)
    run = broker.records[-1][2]["run"]
    assert run["event"] == dbs.DOCUMENT_DELIVERABLES_EVENT and run["by"] == "code"
    assert broker.records[-1][2]["delivery"]["by"] == dbs.DOCUMENT_DELIVERABLES
    assert d._daemon_state(TASK)["delivered_by"] == dbs.DOCUMENT_DELIVERABLES


def test_smds_hand_delivery_is_still_stamped_smd(tmp_path):
    d, broker = base._seat(tmp_path)
    dbs.apply(d, dbs.plan(d, TASK, json.loads(json.dumps(base.RECORD)), update=False))
    run = broker.records[-1][2]["run"]
    assert run["event"] == "hand_delivery" and run["by"] == "smd"
    assert d._daemon_state(TASK)["delivered_by"] == "smd"


def test_it_records_a_task_the_workspace_took_and_only_that(tmp_path):
    d, broker = _seat(tmp_path)
    dbs.apply(d, dbs.plan(d, TASK, _rec(), update=False, by=dbs.DOCUMENT_DELIVERABLES))
    assert [s for _, s, _f in broker.records] == ["delivered"]


@pytest.mark.parametrize(
    ("row", "state", "match"),
    [
        ({"state": "submitted", "cents": 0}, TAKEN, "workspace took"),
        ({"state": "failed", "cents": 0}, {"state": "stopped_by_smd"}, "workspace took"),
        ({"state": "held", "cents": 0}, {"state": "held"}, "workspace took"),
        ({"state": "running", "cents": 0}, TAKEN, "no workrunner reason"),
        ({"state": "running", "cents": 0}, {"state": "running", "claimed": True}, "workspace took"),
        ({**TAKEN_ROW, "reason": "workrunner: waiting on page allowance approval: x"}, TAKEN, "waits on SMD"),
    ],
)
def test_anything_but_an_open_take_is_refused(tmp_path, row, state, match):
    d, broker = _seat(tmp_path, row=row, state=state)
    with pytest.raises(dbs.Refused, match=match):
        dbs.plan(d, TASK, _rec(), update=False, by=dbs.DOCUMENT_DELIVERABLES)
    assert broker.records == []


def test_the_takes_envelope_left_readable_in_the_queue_is_set_aside_at_delivery(tmp_path):
    d, broker = _seat(tmp_path)
    (d.queue / f"{TASK}.json").write_text((d.task_dir(TASK) / "envelope.json").read_text())
    dbs.apply(d, dbs.plan(d, TASK, _rec(), update=False, by=dbs.DOCUMENT_DELIVERABLES))
    assert not (d.queue / f"{TASK}.json").exists() and (d.queue / "ended" / f"{TASK}.json").exists()


# -- pages and cost ---------------------------------------------------------


@pytest.mark.parametrize(
    ("over", "match"),
    [
        ({"read": [{"file_id": "d1", "pages": [1]}, {"file_id": "d2", "pages": []}]}, "pages read"),
        ({"read": [{"file_id": "d1", "pages": [1]}]}, "covered with no pages read: d2"),
        ({"read": [{"file_id": "d1", "pages": [1]}, {"file_id": "d2", "pages": [1]}, {"file_id": "d3", "pages": [1]}]},
         "read but not covered: d3"),
        ({"read": [{"file_id": "d1", "pages": [1, 1]}, {"file_id": "d2", "pages": [1]}]}, "each once"),
        ({"read": [{"file_id": "d1", "pages": [0]}, {"file_id": "d2", "pages": [1]}]}, "from 1"),
        ({"pages": 4}, "lists 5 pages"),
        ({"cents": 0}, "on a metered run"),  # a record that does not say how it ran is metered
        ({"cents": 0, "metered": True}, "on a metered run"),
        ({"metered": "no"}, "record.metered"),
        ({"files": [{**RECORD["files"][0], "sha256": ""}]}, "sha256"),
        ({"read": None}, "record.read"),
        ({"covered_unread": ["d2"]}, "which record.read lists read"),
        ({"covered_unread": ["d3"]}, "read but not covered: d3"),
        ({"covered_unread": "d2"}, "covered_unread must list file ids"),
        ({"covered_unread": ["d2", "d2"]}, "covered_unread must list file ids"),
    ],
)  # fmt: skip
def test_what_the_work_runners_record_refuses(tmp_path, over, match):
    d, broker = _seat(tmp_path)
    rec = {k: v for k, v in _rec(**over).items() if v is not None}
    with pytest.raises(dbs.Refused, match=match):
        dbs.plan(d, TASK, rec, update=False, by=dbs.DOCUMENT_DELIVERABLES)
    assert broker.records == []


def test_a_covered_file_no_page_of_which_could_be_read_is_recorded_when_named_and_debits_nothing(tmp_path):
    # The third review (2026-12-08): a file every page of which the workspace could not render is covered
    # (it fails every time), with no page read. Named in covered_unread it is recorded covered, so the next
    # update does not read it again, and debits nothing; a covered file merely missing its reading is still
    # refused (above, "covered with no pages read").
    d, broker = _seat(tmp_path)
    rec = _rec(covered={"covered": ["d1", "d2", "d4"], "uncovered": ["d3"], "pulled": 4}, covered_unread=["d4"])
    dbs.apply(d, dbs.plan(d, TASK, rec, update=False, by=dbs.DOCUMENT_DELIVERABLES))
    fields = broker.records[-1][2]
    assert fields["pages"] == 5 and fields["delivery"]["pages_read"] == {"d1": 3, "d2": 2}
    assert fields["delivery"]["covered_unread"] == ["d4"]
    assert json.loads(broker.rows[TASK]["covered_json"])["covered"] == ["d1", "d2", "d4"]


def test_the_row_carries_the_pages_read_and_the_runs_cost(tmp_path):
    d, broker = _seat(tmp_path)
    dbs.apply(d, dbs.plan(d, TASK, _rec(), update=False, by=dbs.DOCUMENT_DELIVERABLES))
    fields = broker.records[-1][2]
    assert fields["pages"] == 5 and fields["cents"] == 2750 and fields["documents"] == 2
    assert fields["delivery"]["pages_read"] == {"d1": 3, "d2": 2}
    assert "counts" not in fields["delivery"]  # none given: the reply states none


def test_a_run_on_the_subscription_is_recorded_at_no_cost_with_its_pages(tmp_path):
    # The workspace's agent runs on SMD's subscription: no metered cost, and the pages read are recorded
    # all the same (the delivery record step flags the delivery ``pages_debit``: medchron_ledger._DEBITS_SQL).
    d, broker = _seat(tmp_path)
    dbs.apply(d, dbs.plan(d, TASK, _rec(cents=0, metered=False), update=False, by=dbs.DOCUMENT_DELIVERABLES))
    fields = broker.records[-1][2]
    assert fields["pages"] == 5 and fields["cents"] == 0
    assert fields["delivery"]["pages_read"] == {"d1": 3, "d2": 2}
    assert fields["delivery"]["metered"] is False  # the delivery record says how the task ran
    assert fields["pages_debit"] is True  # its pages debit the cycle at 0 cents


def test_how_the_task_ran_is_part_of_what_the_confirm_confirms():
    sub = dbs.parse_record(_rec(cents=0, metered=False), workrunner=True)
    key = dbs.parse_record(_rec(metered=True), workrunner=True)
    assert key["delivery"]["metered"] is True
    one = dbs.record_digest(TASK, sub, update=False, notify=True, by="workrunner")
    other = dbs.record_digest(TASK, {**sub, "delivery": {**sub["delivery"], "metered": True}}, update=False,
                              notify=True, by="workrunner")  # fmt: skip
    assert one != other


def test_the_review_notes_counts_ride_the_delivery_for_the_reply(tmp_path):
    d, broker = _seat(tmp_path)
    rec = _rec(rows_unconfirmed=3, rows_from_images=11, files_not_read=0)
    dbs.apply(d, dbs.plan(d, TASK, rec, update=False, by=dbs.DOCUMENT_DELIVERABLES))
    assert broker.records[-1][2]["delivery"]["counts"] == {
        "rows_unconfirmed": 3,
        "rows_from_images": 11,
        "files_not_read": 0,
    }
    fields = dbs.parse_record(_rec(), workrunner=True)
    one = dbs.record_digest(TASK, fields, update=False, notify=True, by="workrunner")
    other = dbs.record_digest(TASK, dbs.parse_record(rec, workrunner=True), update=False, notify=True, by="workrunner")
    assert one != other  # the counts are part of what the confirm confirms


#: The bar a chronology met before it was filed, as the workspace's record carries it (one per client).
BAR = {"visits": 6, "pages": 58, "rows": 412, "missing": 2, "sentences": 233, "wrong": 0, "readings": 1,
       "control": "caught", "met": True, "checked_by_smd": False, "basis": "rate"}  # fmt: skip
#: A hold a person at SMD cleared: filed as it was left, said so.
CHECKED = {**BAR, "missing": 9, "met": False, "checked_by_smd": True, "readings": 2}


def test_the_bar_the_chronology_met_rides_the_delivery_and_the_confirm(tmp_path):
    d, broker = _seat(tmp_path)
    dbs.apply(d, dbs.plan(d, TASK, _rec(bar=[BAR, CHECKED]), update=False, by=dbs.DOCUMENT_DELIVERABLES))
    assert broker.records[-1][2]["delivery"]["bar"] == [BAR, CHECKED]
    plain = dbs.parse_record(_rec(), workrunner=True)
    barred = dbs.parse_record(_rec(bar=[BAR]), workrunner=True)
    one = dbs.record_digest(TASK, plain, update=False, notify=True, by="workrunner")
    assert one != dbs.record_digest(TASK, barred, update=False, notify=True, by="workrunner")
    assert "bar" not in plain["delivery"], "a record from before the bar keeps its digest"


@pytest.mark.parametrize(
    "bar",
    [
        {**BAR, "met": False},
        {**BAR, "control": "missed"},
        {**BAR, "basis": "void"},
        {**BAR, "missing": -1},
        {**BAR, "rows": "412"},
        {**BAR, "basis": "guess"},
        [],
        "x",
    ],
)
def test_a_chronology_that_did_not_meet_the_bar_is_never_recorded_delivered(tmp_path, bar):
    """FALSIFIER: a NOT MET or void measure carried on the record would be recorded as a delivery."""
    d, broker = _seat(tmp_path)
    with pytest.raises(dbs.Refused, match="bar"):
        dbs.plan(d, TASK, _rec(bar=[bar] if isinstance(bar, dict) else bar), update=False, by=dbs.DOCUMENT_DELIVERABLES)
    assert broker.records == []


@pytest.mark.parametrize("bad", [-1, True, "3", 1.5])
def test_a_count_that_is_not_a_whole_number_is_refused(tmp_path, bad):
    d, broker = _seat(tmp_path)
    with pytest.raises(dbs.Refused, match="rows_unconfirmed"):
        dbs.plan(d, TASK, _rec(rows_unconfirmed=bad), update=False, by=dbs.DOCUMENT_DELIVERABLES)
    assert broker.records == []


def test_a_cost_the_work_runner_did_not_record_is_refused(tmp_path):
    """The row's cost is SET at delivery: a cost the old route wrote would vanish."""
    d, broker = _seat(tmp_path, row={**TAKEN_ROW, "cents": 1200})
    with pytest.raises(dbs.Refused, match="did not record"):
        dbs.plan(d, TASK, _rec(), update=False, by=dbs.DOCUMENT_DELIVERABLES)


def test_the_work_runners_own_running_cost_is_replaced_by_the_final_cost(tmp_path):
    """``progress --cents`` kept 1,200 on the row and in the daemon state: the delivery's
    2,750 replaces it (a set, never an add), dated for its debit now."""
    d, broker = _seat(tmp_path, row={**TAKEN_ROW, "cents": 1200}, state={**TAKEN, "cents": 1200})
    dbs.apply(d, dbs.plan(d, TASK, _rec(), update=False, by=dbs.DOCUMENT_DELIVERABLES))
    fields = broker.records[-1][2]
    assert fields["cents"] == 2750 and fields["debit_now"] is True


@pytest.mark.parametrize(("left", "approved", "ok"), [(4, 0, False), (2, 3, True), (5, 0, True), (0, 4, False)])
def test_pages_past_the_cycles_left_plus_approved_are_refused(tmp_path, left, approved, ok):
    from tasks.medchron import allowance

    d, broker = _seat(tmp_path)
    broker.month.update(remaining=left, pages_remaining=left)
    if approved:
        allowance.write_approval(d.task_dir(TASK), pages=approved, by="Scott", attempt=1)
    if ok:
        dbs.apply(d, dbs.plan(d, TASK, _rec(), update=False, by=dbs.DOCUMENT_DELIVERABLES))
        assert broker.records[-1][1] == "delivered"
        return
    with pytest.raises(dbs.Refused, match="^over_allowance_unapproved: "):
        dbs.plan(d, TASK, _rec(), update=False, by=dbs.DOCUMENT_DELIVERABLES)
    assert broker.records == [] and broker.allowance_calls[-1] == TASK  # this task's own work left out


def test_notes_carry_the_same_counts():
    rec = _rec(notes={"unconfirmed": 3, "from_image": 11})
    assert dbs.parse_record(rec, workrunner=True)["delivery"]["counts"] == {
        "rows_unconfirmed": 3,
        "rows_from_images": 11,
    }
    with pytest.raises(dbs.Refused, match="record.notes"):
        dbs.parse_record(_rec(notes={"names": 1}), workrunner=True)


# -- the read-back, never the filing date (review blocker 1) -----------------------

OLD_FILING = [{"id": "file-new", "name": "Chronology.docx", "size": 737000, "modified": "2026-02-20T22:00:00Z"}]


def test_notify_reads_each_file_back_by_sha_however_long_ago_it_was_filed(tmp_path, monkeypatch):
    """A filing two weeks before the record (a joint matter across two days, a filing
    just before midnight, a retry the next morning): the hand route's today rule would
    refuse it forever; the workspace proves the bytes instead."""
    from tasks.medchron import workspace_delivery

    d, broker = _seat(tmp_path)
    seat = base._MatterSeat(OLD_FILING)
    asked: list[str] = []
    monkeypatch.setattr(
        workspace_delivery.readback, "remote_sha", lambda _s, _m, fid, _scratch: asked.append(fid) or SHA
    )
    p = dbs.plan(
        d,
        TASK,
        _rec(),
        update=False,
        by=dbs.DOCUMENT_DELIVERABLES,
        notify=True,
        seat_factory=lambda: seat,
        now=base.NOW,
    )
    assert p["email"].startswith("the Operator WILL email") and asked == ["file-new"]
    assert p["checked"] == [{"file_id": "file-new", "on_matter": True, "sha256": SHA}]
    dbs.apply(d, p)
    assert d._daemon_state(TASK)["wake"]["pending"] is True


@pytest.mark.parametrize(
    ("rows", "sha", "match"),
    [
        ([], SHA, "not on matter"),
        ([{**OLD_FILING[0], "size": 1}], SHA, "bytes on the matter"),
        (OLD_FILING, "c" * 64, "does not read back"),
        (OLD_FILING, None, "no download"),
    ],
)
def test_notify_refuses_a_file_that_does_not_read_back(tmp_path, monkeypatch, rows, sha, match):
    from tasks.medchron import workspace_delivery

    d, broker = _seat(tmp_path)
    monkeypatch.setattr(workspace_delivery.readback, "remote_sha", lambda *_a: sha)
    monkeypatch.setattr(workspace_delivery.readback, "READBACK_PAUSE_SECONDS", 0)
    seat = base._MatterSeat(rows)
    with pytest.raises(dbs.Refused, match=match):
        dbs.plan(d, TASK, _rec(), update=False, by=dbs.DOCUMENT_DELIVERABLES, notify=True, seat_factory=lambda: seat)
    assert broker.records == []


def test_the_hand_route_keeps_its_today_rule(tmp_path):
    """FALSIFIER: the same old filing is refused on SMD's hand route, as before."""
    d, broker = base._seat(tmp_path)
    seat = base._MatterSeat(OLD_FILING)
    with pytest.raises(dbs.Refused, match="not today"):
        dbs.plan(d, TASK, json.loads(json.dumps(base.RECORD)), update=False, notify=True,
                 seat_factory=lambda: seat, now=base.NOW)  # fmt: skip


def test_an_update_that_reads_a_covered_file_again_is_refused(tmp_path):
    d, broker = _seat(tmp_path)
    broker.matter_covered = ["d0", "d2"]
    with pytest.raises(dbs.Refused, match="debited twice"):
        dbs.plan(d, TASK, _rec(), update=True, by=dbs.DOCUMENT_DELIVERABLES)
    broker.matter_covered = ["d0"]
    dbs.apply(d, dbs.plan(d, TASK, _rec(), update=True, by=dbs.DOCUMENT_DELIVERABLES))
    assert broker.records[-1][1] == "delivered"


# -- the real ledger --------------------------------------------------------


def _take(life: Any, jid: str) -> None:
    """The workspace takes the queued task (``workspace_task take``)."""
    from tasks.medchron import workspace_task

    workspace_take.take(life.work_kind, jid, by=dbs.DOCUMENT_DELIVERABLES, b=workspace_task.BINDING)


def _rows(life: Any) -> list[dict[str, Any]]:
    conn = sqlite3.connect(life.seat.audit_db)
    try:
        got = conn.execute("SELECT id, ts, action_type, metadata FROM audit_log ORDER BY rowid").fetchall()
    finally:
        conn.close()
    return [{"id": i, "ts": t, "action_type": a, "metadata": m} for i, t, a, m in got]


def test_on_the_real_ledger_the_cycle_moves_by_the_pages_read_and_the_cost_lands_once(
    tmp_path, monkeypatch, real_work_kind_gate
):
    from lifecycle_matrix import _envelope, build, teardown

    from bin.lib import work_health_runs as runs_wh

    def body(life: Any) -> dict[str, Any]:
        client = life.client()
        before = client.allowance()
        first = life.submit()
        _take(life, first)
        new = _rec(covered={"covered": ["d1", "d2"], "uncovered": [], "pulled": 2})
        dbs.apply(
            life.work_kind,
            dbs.plan(life.work_kind, first, dict(new, cents=2750), update=False, by=dbs.DOCUMENT_DELIVERABLES),
        )
        after_new = client.allowance()
        again = dbs.plan(life.work_kind, first, dict(new, cents=2750), update=False, by=dbs.DOCUMENT_DELIVERABLES)
        dbs.apply(life.work_kind, again)
        after_repeat = client.allowance()
        # An update on the same matter: one new file, 4 pages; d1 is covered already.
        env = {
            **_envelope("2026-PI-102", "m-1"),
            "update": {"into": "delivered_chronology", "chronology_file_id": "file-new"},
        }
        upd = life.run.broker.medchron._db.submit(env, remaining=40)  # an update is its own work (work_digest)
        _take(life, upd)
        twice = _rec(covered={"covered": ["d1"], "uncovered": [], "pulled": 1}, read=[{"file_id": "d1", "pages": [1]}])
        with pytest.raises(dbs.Refused, match="debited twice"):
            dbs.plan(life.work_kind, upd, twice, update=True, by=dbs.DOCUMENT_DELIVERABLES)
        added = _rec(
            cents=400,
            covered={"covered": ["d9"], "uncovered": [], "pulled": 1},
            read=[{"file_id": "d9", "pages": [1, 2, 3, 4]}],
        )
        dbs.apply(life.work_kind, dbs.plan(life.work_kind, upd, added, update=True, by=dbs.DOCUMENT_DELIVERABLES))
        return {
            "before": before,
            "new": after_new,
            "repeat": after_repeat,
            "update": client.allowance(),
            "again": again,
            "grades": [
                runs_wh.grade(r, runs_wh.runs_from_rows(_rows(life))) for r in runs_wh.runs_from_rows(_rows(life))
            ],
        }

    life, server = build(tmp_path, monkeypatch)
    try:
        with server as port:
            life.run.build(port)
            got = body(life)
    finally:
        teardown(life)
    used = got["before"]["pages_used"]
    cents = got["before"]["cents_used"]
    assert got["new"]["pages_used"] == used + 5 and got["new"]["cents_used"] == cents + 2750
    assert got["again"].get("already_recorded") is True
    assert got["repeat"]["pages_used"] == used + 5 and got["repeat"]["cents_used"] == cents + 2750
    assert got["update"]["pages_used"] == used + 9 and got["update"]["cents_used"] == cents + 3150
    graded = {g["task_id"]: g for g in got["grades"]}
    assert graded and all(g["state"] == "delivered" for g in graded.values())
    # The first task is unaided; the update is aided only by the same-matter rule
    # (another task on the matter within 7 days), never by who delivered it.
    assert any(g["unaided"] for g in graded.values())
    assert all(not any(r.startswith("by_") for r in g["aided"]) for g in graded.values())
