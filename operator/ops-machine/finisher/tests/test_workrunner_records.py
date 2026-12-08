"""A records request taken by the firm's workspace (2026-12-07): which of the records lane's seat rows make one
the work runner's, through the same table as the chronology's (``candidates.LANES``)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

# The chronology's rows and its run of candidates.py, from its own test file (importlib mode: no package).
_spec = importlib.util.spec_from_file_location("chron_rows", Path(__file__).with_name("test_workrunner_chronology.py"))
assert _spec is not None and _spec.loader is not None
_chron = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_chron)
CHRON_ROWS, DRAFT_ROWS, _candidates, _line = _chron.CHRON_ROWS, _chron.DRAFT_ROWS, _chron._candidates, _chron._line

WAIT = "01HRWWWWWWWWWWWWWWWWWWWWWW"  # queued, held by the lane gate, past the minutes: the work runner's
PLAIN = "01HRPPPPPPPPPPPPPPPPPPPPPP"  # queued with no hold note: the old route's (it may claim it any moment)
GIVEN = "01HRGGGGGGGGGGGGGGGGGGGGGG"  # taken once, given back to wait (released)
MINE = "01HRMMMMMMMMMMMMMMMMMMMMMM"  # already the workspace's
OLD = "01HRKKKKKKKKKKKKKKKKKKKKKK"  # claimed by the old route
REVIEW = "01HRVVVVVVVVVVVVVVVVVVVVVV"  # in review on the old route
FRESH = "01HRFFFFFFFFFFFFFFFFFFFFFF"  # queued a minute ago
CUT = "01HRCCCCCCCCCCCCCCCCCCCCCC"  # its SUBMITTED row is outside the read

TAKEN = "workrunner: taken by the firm's workspace (matter-records)"


def _r(ts: str, row_state: str, **md: object) -> dict[str, object]:
    return {"ts": ts, "action_type": f"RECORDS_JOB_{row_state}", "metadata": json.dumps(md)}


def _submitted(ts: str, job: str) -> dict[str, object]:
    """records_verbs submit's row: the requester and the request's ref, no state key."""
    return _r(ts, "SUBMITTED", job_id=job, requested_by="staff@firm.test", request_ref="<m@x>", ack="turn")


def _moved(ts: str, job: str, state: str, reason: str) -> dict[str, object]:
    """records_verbs _record's transition row."""
    return _r(ts, state, job_id=job, state=state.lower(), prev_state="x", cents=0, stage="", reason=reason)


def _lane_held(ts: str, job: str) -> dict[str, object]:
    """records_verbs._record's same-state hold note (LANE_HELD_AUDIT_TYPE): the job, its state, the note."""
    md = {"job_id": job, "state": "queued", "reason": "lane_unproven: matter-records"}
    return {"ts": ts, "action_type": "RECORDS_JOB_LANE_HELD", "metadata": json.dumps(md)}


RECORDS_ROWS = [
    _submitted("2031-03-04T11:00:00Z", WAIT),
    _lane_held("2031-03-04T11:00:05Z", WAIT),
    _submitted("2031-03-04T11:10:00Z", PLAIN),
    _submitted("2031-03-04T10:00:00Z", GIVEN),
    _moved("2031-03-04T10:10:00Z", GIVEN, "RUNNING", TAKEN),
    _moved("2031-03-04T10:20:00Z", GIVEN, "SUBMITTED", "lane_unproven: matter-records"),
    _submitted("2031-03-04T10:30:00Z", MINE),
    _moved("2031-03-04T10:31:00Z", MINE, "RUNNING", TAKEN),
    _submitted("2031-03-04T10:40:00Z", OLD),
    _moved("2031-03-04T10:40:05Z", OLD, "RUNNING", ""),
    _submitted("2031-03-04T10:50:00Z", REVIEW),
    _moved("2031-03-04T10:50:05Z", REVIEW, "RUNNING", ""),
    _moved("2031-03-04T10:55:00Z", REVIEW, "REVIEW", ""),
    _submitted("2031-03-04T11:59:30Z", FRESH),
    _lane_held("2031-03-04T11:59:35Z", FRESH),
    _moved("2031-03-04T11:20:00Z", CUT, "SUBMITTED", "lane_unproven: matter-records"),
]


def test_a_held_given_back_or_taken_records_job_is_offered_and_one_the_old_route_has_or_may_claim_is_not(
    tmp_path: Path,
) -> None:
    out = _candidates(tmp_path, RECORDS_ROWS, ["records"]).splitlines()
    assert out == sorted([_line(GIVEN, "records"), _line(MINE, "records"), _line(WAIT, "records")])


def test_records_rows_change_nothing_printed_until_records_is_switched_on(tmp_path: Path) -> None:
    kinds = ["medical_chronology", "revise_medical_chronology"]
    before = _candidates(tmp_path, DRAFT_ROWS + CHRON_ROWS, kinds)
    assert _candidates(tmp_path, DRAFT_ROWS + CHRON_ROWS + RECORDS_ROWS, kinds) == before
    assert _candidates(tmp_path, RECORDS_ROWS, ["discovery_response"]) == ""
    both = _candidates(tmp_path, CHRON_ROWS + RECORDS_ROWS, [*kinds, "records"]).splitlines()
    assert [line for line in both if "\trecords\t" not in line] == before.splitlines()


def test_a_job_held_before_the_lane_held_row_existed_and_a_take_older_than_the_read_are_still_offered(
    monkeypatch, tmp_path: Path
) -> None:
    """The records ledger (the ``records_jobs`` read) carries the gate's note on its row and every take of any
    age, so neither a job noted before RECORDS_JOB_LANE_HELD was written nor a take held past the eight-day
    audit read (a full volume settled on day 9) is stranded."""
    import contextlib
    import io
    import sys

    sys.path.insert(0, str(_chron.FINISHER))
    import candidates

    noted = _chron._ulid_at("2031-02-10T09:00:00Z", "N" * 16)  # held at the gate 22 days ago, before the new row
    old = _chron._ulid_at("2031-02-20T09:00:00Z", "Q" * 16)  # taken 12 days before NOW, waiting on SMD since
    rows = [
        _submitted("2031-02-10T09:00:01Z", noted),
        _submitted("2031-02-20T09:00:01Z", old),
        _moved("2031-02-20T09:10:00Z", old, "RUNNING", TAKEN),
    ]
    ledger = [
        {"id": noted, "state": "queued", "reason": "lane_unproven: matter-records"},
        {"id": old, "state": "running", "reason": TAKEN},
        {"id": PLAIN, "state": "queued", "reason": ""},  # the old route's: no note
    ]
    seen: dict[str, object] = {}

    def rows_since(slug: str, since: object) -> list[dict[str, object]]:
        seen["since"] = since
        return [r for r in rows if candidates._ts(r["ts"]) >= since]

    monkeypatch.setattr(candidates, "_seam_ledger", lambda slug, waiting: ledger)
    monkeypatch.setattr(candidates, "_seam_rows", rows_since)
    ws = {"workspaces": {"acme-law": {"app": "ops-acme-law", "seat_app": "hermes-acme-law",
                                      "workrunner": {"enabled_kinds": ["records"]}}}}  # fmt: skip
    (tmp_path / "ws.json").write_text(json.dumps(ws))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert candidates.main(["--workspaces", str(tmp_path / "ws.json"), "--now", _chron.NOW]) == 0
    assert buf.getvalue().splitlines() == sorted([_line(noted, "records"), _line(old, "records")])
    assert seen["since"] <= candidates.ulid_time(noted)  # the read reaches back to the oldest take or note
    assert candidates.RECORDS.ledger_read == "records_jobs"


def test_a_release_row_is_the_job_waiting_again_in_both_lanes(tmp_path: Path) -> None:
    """The release edge's own row (RECORDS_JOB_RELEASED, MEDCHRON_JOB_RELEASED: running -> waiting, noted
    lane_unproven) reads as the job back in its waiting state: offered once past the minutes, never at once
    as if the workspace still held it."""
    for sub in "rcd":
        (tmp_path / sub).mkdir()
    gone = "01HRYYYYYYYYYYYYYYYYYYYYYY"
    now_gone = "01HRZZZZZZZZZZZZZZZZZZZZZZ"
    rows = [
        _submitted("2031-03-04T10:00:00Z", gone),
        _moved("2031-03-04T10:05:00Z", gone, "RUNNING", TAKEN),
        _r("2031-03-04T10:30:00Z", "RELEASED", job_id=gone, state="queued", prev_state="running",
           cents=3, stage="", reason="lane_unproven: matter-records"),
        _submitted("2031-03-04T11:00:00Z", now_gone),
        _moved("2031-03-04T11:05:00Z", now_gone, "RUNNING", TAKEN),
        _r("2031-03-04T11:59:30Z", "RELEASED", job_id=now_gone, state="queued", prev_state="running",
           cents=0, stage="", reason="lane_unproven: matter-records"),
    ]  # fmt: skip
    assert _candidates(tmp_path / "r", rows, ["records"]).splitlines() == [_line(gone, "records")]
    chron = "01HCYYYYYYYYYYYYYYYYYYYYYY"
    released = {"job_id": chron, "state": "submitted", "prev_state": "running", "cents": 0, "stage": "",
                "reason": "lane_unproven: medical-chronology-maintainer"}  # fmt: skip
    rows = [
        _chron._submitted("2031-03-04T10:00:00Z", chron),
        _chron._note("2031-03-04T10:00:30Z", chron, "SUBMITTED", _chron.KEY_NEW),
        _chron._note("2031-03-04T10:05:00Z", chron, "RUNNING", "workrunner: taken by the firm's workspace "
                     "(medical-chronology-maintainer)"),
        {"ts": "2031-03-04T11:59:40Z", "action_type": "MEDCHRON_JOB_RELEASED", "metadata": json.dumps(released)},
    ]  # fmt: skip
    assert _candidates(tmp_path / "c", rows, ["medical_chronology"]) == ""  # released 20 s ago: not yet
    rows[-1]["ts"] = "2031-03-04T11:50:00Z"
    assert _candidates(tmp_path / "d", rows, ["medical_chronology"]).splitlines() == [
        _line(chron, "medical_chronology")
    ]


def test_a_seat_that_does_not_serve_the_records_ledger_is_read_from_its_audit_rows_and_said_once_a_day(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    import contextlib
    import io
    import sys
    import urllib.error

    sys.path.insert(0, str(_chron.FINISHER))
    import candidates

    class OldSeat:
        def read_page(self, kind: str, **_kw: object) -> dict:
            if kind == "records_jobs":
                raise urllib.error.HTTPError("https://seat/runtime/records_jobs", 404, "unknown kind", None, None)
            if kind == "audit_export":
                return {"entries": RECORDS_ROWS, "cursor": None}
            return {"entries": [], "cursor": None}

    monkeypatch.setattr(candidates, "_seam_client", lambda slug: OldSeat())
    monkeypatch.setenv("HOME", str(tmp_path))
    ws = {"workspaces": {"acme-law": {"app": "ops-acme-law", "seat_app": "hermes-acme-law",
                                      "workrunner": {"enabled_kinds": ["records"]}}}}  # fmt: skip
    (tmp_path / "ws.json").write_text(json.dumps(ws))
    for _ in range(2):  # two ticks, one day
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert candidates.main(["--workspaces", str(tmp_path / "ws.json"), "--now", _chron.NOW]) == 0
        assert "UNREAD" not in buf.getvalue()
        assert sorted(buf.getvalue().splitlines()) == sorted([_line(GIVEN, "records"), _line(MINE, "records"),
                                                              _line(WAIT, "records")])  # fmt: skip
    assert capsys.readouterr().err.count("LEDGER_NOT_SERVED acme-law records_jobs") == 1


def test_the_chronologys_own_lane_held_row_its_cleared_note_and_a_re_take_after_a_release(tmp_path: Path) -> None:
    """2026-12-07: the chronology's gate note is its own row (MEDCHRON_JOB_LANE_HELD), an empty note clears it
    (the lane proven again: the old route's), and a re-take after a release writes MEDCHRON_JOB_PROGRESS with a
    workrunner reason, which is the workspace holding it again, never a job waiting to be offered as new."""
    for sub in "abc":
        (tmp_path / sub).mkdir()
    job = "01HCMMMMMMMMMMMMMMMMMMMMMM"

    def held(ts: str, reason: str) -> dict[str, object]:
        md = {"job_id": job, "state": "submitted", "reason": reason}
        return {"ts": ts, "action_type": "MEDCHRON_JOB_LANE_HELD", "metadata": json.dumps(md)}

    rows = [_chron._submitted("2031-03-04T10:00:00Z", job), held("2031-03-04T10:00:30Z", _chron.KEY_NEW)]
    assert _candidates(tmp_path / "a", rows, ["medical_chronology"]).splitlines() == [_line(job, "medical_chronology")]
    cleared = [*rows, held("2031-03-04T10:30:00Z", "")]
    assert _candidates(tmp_path / "b", cleared, ["medical_chronology"]) == ""  # proven again: the old route's
    retaken = [
        *rows,
        _chron._note("2031-03-04T10:05:00Z", job, "RUNNING", "workrunner: taken by the firm's workspace "
                     "(medical-chronology-maintainer)"),
        {"ts": "2031-03-04T10:30:00Z", "action_type": "MEDCHRON_JOB_RELEASED",
         "metadata": json.dumps({"job_id": job, "state": "submitted", "prev_state": "running",
                                 "reason": _chron.KEY_NEW})},
        {"ts": "2031-03-04T11:59:50Z", "action_type": "MEDCHRON_JOB_PROGRESS",
         "metadata": json.dumps({"job_id": job, "state": "running",
                                 "reason": "workrunner: taken by the firm's workspace (medical-chronology-maintainer)"})},
        {"ts": "2031-03-04T11:59:55Z", "action_type": "MEDCHRON_JOB_PROGRESS",
         "metadata": json.dumps({"job_id": job, "state": "running", "reason": "batches_3_of_9"})},
    ]  # fmt: skip
    # Held again by the workspace seconds ago: offered at once as its open take (RUNNING), not as a job
    # released and waiting its minutes; a plain stage note after it changes nothing.
    assert _candidates(tmp_path / "c", retaken, ["medical_chronology"]).splitlines() == [
        _line(job, "medical_chronology")
    ]
