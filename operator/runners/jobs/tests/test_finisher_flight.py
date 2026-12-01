"""The finisher's filing in flight (drafting/finisher/flight.py): one record,
written before the ledger moves, that every other path reads, and the
recovery that finishes a filing from it alone.

THE CRASH MATRIX. The process dies at each write point of a filing (the flight,
the ledger moves, each file's intent, send and read-back, the proof, the
delivered record, the wake, the flight's removal); then one recovery runs (the
daemon's scan). In every cell: exactly one new version per file, one delivered
record and one DELIVER wake, no row left ``running``; and while the flight
stands, ``deliver_by_smd``'s check and a resume are refused.

Each guard is named by the mutation that makes a test here fail. Every name,
date and figure is invented; no test makes a network or model call.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
import test_finisher_finish as tf

from bin.lib import work_health_drafting as triage
from jobs import hand_delivery, resume
from jobs.drafting.finisher import filing, finish, flight, serve
from jobs.drafting.outcome import DraftingFailed

world = tf.world
JOB = tf.JOB


class Crash(BaseException):
    """The process dying: no ``except Exception`` sees it."""


def _inline(fn: Any, args: tuple) -> None:
    fn(*args)


def _check(lane: Any, owner: str | None = None) -> None:
    hand_delivery.check_job(
        lane,
        JOB,
        noun="drafting",
        recordable={"failed"},
        resumable_daemon={"failed", "stopped_by_smd"},
        refused_why="only a failed job is recorded",
        requester_keys=("requester", "message_ref"),
        reply_kind="drafting_job",
        owner=owner,
    )


def _resume_refused(lane: Any) -> bool:
    """A ``.resume-`` marker while the flight stands: removed, nothing queued."""
    (lane.queue / f".resume-{JOB}.json").write_text(json.dumps({"job_id": JOB, "reason": "by hand"}))
    got = resume.take_requests(lane)
    return got == [] and not (lane.queue / f"{JOB}.json").exists() and not (lane.queue / f".resume-{JOB}.json").exists()


def _scan(lane: Any, seat: Any) -> list[str]:
    serve._scanned.clear()
    serve._running.clear()
    return serve.scan(lane, spawn=_inline, now=10_000.0, **tf._kw(seat))


def _delivered(lane: Any) -> list[dict[str, Any]]:
    return [f for s, f in lane.broker.records if s == "delivered"]


def _proofs(lane: Any) -> list[dict[str, Any]]:
    return [c for c in lane.broker.client.calls if c["action"] == "delivery_proof_record"]


# ---- the points a filing writes at -------------------------------------------------------------
def _arm(lane: Any, seat: Any, point: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the process die at ``point`` (``where:before`` or ``where:after``)."""
    where, when = point.rsplit(":", 1)

    def around(fn: Any, name: str) -> Any:
        def wrapped(*a: Any, **k: Any) -> Any:
            if when == "before" and name == where:
                raise Crash(point)
            out = fn(*a, **k)
            if when == "after" and name == where:
                raise Crash(point)
            return out

        return wrapped

    monkeypatch.setattr(flight, "write", around(flight.write, "flight"))
    monkeypatch.setattr(flight, "remove", around(flight.remove, "unflight"))
    real_record = lane.broker.record
    lane.broker.record = lambda j, state, f: around(real_record, f"record_{state}")(j, state, f)
    real_req = lane.broker.client._request
    lane.broker.client._request = lambda req: around(real_req, req["action"])(req)
    real_state = lane._write_state
    lane._write_state = lambda j, **f: around(real_state, "state")(j, **f)
    real_add = seat.add_file_version
    seat.add_file_version = lambda m, fid, data, **k: around(real_add, f"send_{fid}")(m, fid, data, **k)
    real_meta = seat.file_meta
    reads = {"n": 0}

    def meta(m: str, fid: str) -> Any:
        # The read-back of a file: the first meta read after its send.
        if fid in seat.sent and where == f"readback_{fid}" and reads["n"] == 0:
            reads["n"] = 1
            raise Crash(point)
        return real_meta(m, fid)

    seat.file_meta = meta


def _disarm(lane: Any, seat: Any) -> None:
    for obj, names in ((lane.broker, ("record",)), (lane.broker.client, ("_request",)), (lane, ("_write_state",))):
        for n in names:
            obj.__dict__.pop(n, None)
    for n in ("add_file_version", "file_meta"):
        seat.__dict__.pop(n, None)


POINTS = [
    "flight:before",
    "flight:after",
    "record_running:after",
    "send_D1:before",
    "send_D1:after",
    "readback_D1:before",
    "send_N1:before",
    "send_N1:after",
    "readback_N1:before",
    "delivery_proof_record:before",
    "delivery_proof_record:after",
    "record_delivered:before",
    "record_delivered:after",
    "state:after",
    "unflight:before",
]


@pytest.mark.parametrize("start", ["failed", "held"])
@pytest.mark.parametrize("point", POINTS)
def test_a_crash_at_every_write_point_ends_in_one_filing_and_one_reply(
    world: Any, monkeypatch: pytest.MonkeyPatch, point: str, start: str
) -> None:
    """MUTATIONS, each failing a cell: write the flight after the ledger moves
    (``record_running:after`` is stuck at running); key recovery by the agent's
    rows (no recovery without them); skip the scan (every post-flight cell stays
    open); re-send an already-proven file (two versions); record the delivery
    without checking the ledger first (two delivered records)."""
    lane, seat = world
    prior = {"state": start, "reason": "revise_unchecked: the checklist was refused"}
    lane.broker.row.update(prior)
    if start == "held":
        lane.states[JOB].update(state="held", wake={"pending": False, "task": "Outcome: held."})
    finish.inputs(lane, JOB, **tf._kw(seat))
    _arm(lane, seat, point, monkeypatch)
    with pytest.raises(Crash):
        tf._fin(lane, seat)
    _disarm(lane, seat)
    monkeypatch.undo()

    standing = flight.read(lane, JOB)
    if standing is not None:  # every other path is refused while the flight stands
        with pytest.raises(hand_delivery.Refused, match="filing in flight"):
            _check(lane)
        assert _resume_refused(lane)
        with pytest.raises(finish.Stop) as exc:
            finish.inputs(lane, JOB, **tf._kw(seat))
        assert exc.value.error == "filing_in_flight"

    _scan(lane, seat)
    assert flight.read(lane, JOB) is None, "the scan finished the flight"
    row = lane.broker.row
    assert row["state"] != "running", "no row is left in hand"
    if row["state"] != "delivered":
        # Nothing was sent: the job is back exactly as it was, and the finisher runs again.
        assert seat.sent == [] and row == {**row, **prior}
        assert tf._fin(lane, seat)["filed"]
    assert seat.version == {"D1": 2, "N1": 2} and sorted(seat.sent) == ["D1", "N1"], seat.sent
    # The proof is an audit row (append-only, its files re-read by hash): a crash between it and
    # the delivered record writes it again, the same files; the delivery itself is recorded once.
    assert len(_delivered(lane)) == 1 and 1 <= len(_proofs(lane)) <= 2
    assert len({json.dumps(p["files"], sort_keys=True) for p in _proofs(lane)}) == 1
    st = lane.states[JOB]
    assert st["state"] == "delivered" and st["wake"]["pending"] and "Outcome: delivered." in st["wake"]["task"]
    assert lane.broker.row["state"] == "delivered"


# ---- one reader, every caller -------------------------------------------------------------------
def _flying(lane: Any, seat: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A flight that sent the draft and then failed on the notes: ``finisher_partial``."""
    finish.inputs(lane, JOB, **tf._kw(seat))
    real = seat.add_file_version

    def add(m: str, fid: str, data: bytes, **k: Any) -> Any:
        if fid == "N1" and not getattr(seat, "dropped", False):
            seat.dropped = True
            raise RuntimeError("the vendor dropped the connection")
        return real(m, fid, data, **k)

    monkeypatch.setattr(seat, "add_file_version", add)
    got = tf._fin(lane, seat)
    assert got == {"ok": True, "accepted": True, "filed": False, "reason": "finisher_partial"}


def test_a_partial_filing_is_labelled_partial_and_kept_for_the_root_verb(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MUTATION: end a filing that sent with ``finisher_unfiled`` and triage says "run again"."""
    lane, seat = world
    _flying(lane, seat, monkeypatch)
    assert lane.broker.row["state"] == "failed" and lane.broker.row["reason"].startswith("finisher_partial: ")
    assert flight.read(lane, JOB)["phase"] == flight.SENDING
    step = triage.next_step("drafting", "finisher_partial")
    assert "Do not run the finisher or the lane again" in step and "drafting_job_finish_resume" in step
    assert not finish.eligible_code("finisher_partial")


def test_the_scan_leaves_a_partial_flight_and_the_root_verb_finishes_it(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MUTATION: let the scan advance a partial flight and a vendor refusal is retried every minute;
    let the root verb skip the ledger move and the delivered record is refused (failed -> delivered)."""
    lane, seat = world
    _flying(lane, seat, monkeypatch)
    assert _scan(lane, seat) == [] and seat.sent == ["D1"]
    out = serve.answer(lane, {"op": "resume", "job_id": JOB, "key": "r1"}, **tf._kw(seat))
    assert out["filed"], out
    assert seat.version == {"D1": 2, "N1": 2} and seat.sent == ["D1", "N1"]  # the draft is never sent again
    assert [s for s, _f in lane.broker.records][-2:] == ["running", "delivered"]
    assert len(_delivered(lane)) == 1 and flight.read(lane, JOB) is None
    again = serve.answer(lane, {"op": "resume", "job_id": JOB, "key": "r2"}, **tf._kw(seat))
    assert again["error"] == "no_flight"


def test_deliver_by_smd_is_refused_while_a_flight_stands_and_the_owner_is_not(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MUTATION: drop the flight test in ``hand_delivery.check_job`` and a running row with an ended
    daemon reads as the hand tool's own half-finished write: it records over the finisher's filing."""
    lane, seat = world
    _flying(lane, seat, monkeypatch)
    lane.broker.row = {**lane.broker.row, "state": "running"}
    with pytest.raises(hand_delivery.Refused, match="filing in flight"):
        _check(lane)
    _check(lane, owner=flight.OWNER)  # the flight's own owner is let through


def test_a_resume_is_refused_and_its_marker_removed_while_a_flight_stands(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MUTATION: drop the flight test in ``resume.take_requests`` and the daemon runs the job again:
    a second filing and a second reply."""
    lane, seat = world
    _flying(lane, seat, monkeypatch)
    assert _resume_refused(lane)


def test_a_resume_with_no_flight_is_requeued(world: Any) -> None:
    lane, _seat = world
    (lane.queue / f".resume-{JOB}.json").write_text(json.dumps({"job_id": JOB, "reason": "by hand"}))
    assert resume.take_requests(lane) == [JOB] and (lane.queue / f"{JOB}.json").exists()


def test_a_resume_asked_while_filing_is_removed_after_the_send(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """MUTATION: drop ``unqueue_resume`` after the filing and the daemon re-runs a delivered job."""
    lane, seat = world
    finish.inputs(lane, JOB, **tf._kw(seat))
    real = filing.versions.file_versions

    def file_then_mark(*a: Any, **k: Any) -> Any:
        out = real(*a, **k)
        (lane.queue / f".resume-{JOB}.json").write_text("{}")  # a marker the broker wrote meanwhile
        return out

    monkeypatch.setattr(filing.versions, "file_versions", file_then_mark)
    assert tf._fin(lane, seat)["filed"]
    assert not (lane.queue / f".resume-{JOB}.json").exists() and not (lane.queue / f"{JOB}.json").exists()


def test_a_job_queued_before_the_flight_is_never_filed(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """MUTATION: drop the queue test in ``flight.write`` and the finisher files over a queued run."""
    lane, seat = world
    finish.inputs(lane, JOB, **tf._kw(seat))
    real = filing._checked

    def checked_then_queue(*a: Any, **k: Any) -> Any:
        out = real(*a, **k)
        (lane.queue / f"{JOB}.json").write_text("{}")  # queued after the checks, before the flight
        return out

    monkeypatch.setattr(filing, "_checked", checked_then_queue)
    got = tf._fin(lane, seat)
    assert got["error"] == "queued_meanwhile" and seat.sent == [] and lane.broker.records == []
    assert flight.read(lane, JOB) is None


def test_the_flight_is_written_before_the_ledger_moves(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """MUTATION: move ``flight.write`` after ``flight.in_hand`` and the running row has no flight."""
    lane, seat = world
    finish.inputs(lane, JOB, **tf._kw(seat))
    seen: list[bool] = []
    real = lane.broker.record

    def spy(j: str, state: str, f: dict[str, Any]) -> Any:
        if state == "running":
            seen.append(flight.read(lane, JOB) is not None)
        return real(j, state, f)

    lane.broker.record = spy  # type: ignore[method-assign]
    assert tf._fin(lane, seat)["filed"] and seen == [True]


def test_the_phase_is_derived_from_the_filings_own_intent(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """MUTATION: trust a stored phase and a stale "planned" restores a job whose draft was sent."""
    lane, seat = world
    _flying(lane, seat, monkeypatch)
    p = flight.path(lane, JOB)
    rec = json.loads(p.read_text())
    p.write_text(json.dumps({**rec, "phase": "planned"}))
    assert flight.read(lane, JOB)["phase"] == flight.SENDING


def test_an_unreadable_flight_still_blocks(world: Any) -> None:
    lane, seat = world
    p = flight.path(lane, JOB)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{not json")
    with pytest.raises(finish.Stop) as exc:
        finish.inputs(lane, JOB, **tf._kw(seat))
    assert exc.value.error == "filing_in_flight"
    assert flight.advance(lane, JOB, lambda: seat)["error"] == "flight_unreadable"


def test_a_planned_flight_is_handed_back_as_it_was(world: Any) -> None:
    """MUTATION: complete a planned flight instead of restoring it and recovery files
    rows nobody re-checked against the current base."""
    lane, seat = world
    lane.broker.row.update(state="running", reason=None)
    flight.write(
        lane,
        JOB,
        {
            "key": "k0",
            "moved": True,  # in_hand marks the flight before it moves the ledger
            "owner": flight.OWNER,
            "plan": [{"role": "draft"}],
            "report": {},
            "prior": {"state": "held", "reason": "request_incomplete: no kind named"},
        },
    )
    out = flight.advance(lane, JOB, lambda: seat)
    assert out == {"ok": True, "restored": True, "filed": False}
    assert lane.broker.row["state"] == "held" and lane.broker.row["reason"] == "request_incomplete: no kind named"
    assert flight.read(lane, JOB) is None and seat.sent == []


def test_drafting_job_resume_refuses_a_partial_filing() -> None:
    """MUTATION: drop the ``finisher_partial`` test in the broker's ``refuse_partial``."""
    from workspace_broker import drafting_finish

    assert drafting_finish.FINISHER_PARTIAL == flight.PARTIAL
    with pytest.raises(ValueError, match="drafting_job_finish_resume"):
        drafting_finish.refuse_partial(JOB, {"reason": "finisher_partial: the notes did not read back"})
    drafting_finish.refuse_partial(JOB, {"reason": "finisher_unfiled: nothing was filed"})


def test_unfiled_is_raised_by_a_failure_before_any_send(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    lane, seat = world
    finish.inputs(lane, JOB, **tf._kw(seat))
    monkeypatch.setattr(filing, "file_plan", lambda *a, **k: (_ for _ in ()).throw(DraftingFailed("x: y")))
    assert tf._fin(lane, seat)["reason"] == "finisher_unfiled"


def test_the_daemons_tick_runs_the_scan(world: Any) -> None:
    """MUTATION: drop the scan from ``serve.take`` and a flight left by a crash is never finished."""
    lane, seat = world
    lane.broker.row.update(state="running", reason=None)
    flight.write(
        lane,
        JOB,
        {
            "key": "k0",
            "moved": True,  # in_hand marks the flight before it moves the ledger
            "owner": flight.OWNER,
            "plan": [{"role": "draft"}],
            "report": {},
            "prior": {"state": "failed", "reason": "revise_unchecked: the checklist was refused"},
        },
    )
    serve._scanned.clear()
    serve._running.clear()
    serve.take(lane, spawn=_inline, **tf._kw(seat))
    assert flight.read(lane, JOB) is None and lane.broker.row["state"] == "failed"


def test_only_the_root_verb_advances_a_partial_flight(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """MUTATION: drop the partial test in ``flight.advance`` and any caller retries a vendor refusal."""
    lane, seat = world
    _flying(lane, seat, monkeypatch)
    out = flight.advance(lane, JOB, lambda: seat)
    assert out["error"] == flight.PARTIAL and seat.sent == ["D1"]


# ---- two filers: the lane's claim and the finisher's flight (review 2026-11-30) ----------------
def test_a_flight_is_refused_once_the_lane_has_claimed_the_job(world: Any) -> None:
    """MUTATION: drop ``lane_holds`` from ``flight.write`` and a flight is written over a job
    ``claim_next`` has moved into its job dir to run: the lane and the finisher both file."""
    lane, _seat = world
    lane.states[JOB].update(state="submitted", claimed=True)  # what claim_next writes
    with pytest.raises(flight.Queued, match="lane holds"):
        flight.write(lane, JOB, {"key": "k", "owner": flight.OWNER, "plan": []})
    assert flight.read(lane, JOB) is None


def test_a_lane_with_no_daemon_state_reader_is_read_from_its_job_dir(tmp_path: Any) -> None:
    """The reviewer's probe: an envelope claimed into the job dir, no ended daemon state.
    MUTATION: treat a missing daemon state as ended and the flight is written."""

    class Bare:
        queue = tmp_path / "queue"
        jobs = tmp_path / "jobs"

        def job_dir(self, j: str) -> Any:
            return self.jobs / j

    d = Bare()
    d.queue.mkdir()
    d.job_dir(JOB).mkdir(parents=True)
    (d.job_dir(JOB) / "envelope.json").write_text("{}")
    with pytest.raises(flight.Queued):
        flight.write(d, JOB, {"key": "k", "owner": flight.OWNER, "plan": []})
    (d.job_dir(JOB) / "daemon.json").write_text(json.dumps({"state": "failed"}))
    flight.write(d, JOB, {"key": "k", "owner": flight.OWNER, "plan": []})
    assert flight.read(d, JOB) is not None


def test_an_envelope_newer_than_the_jobs_end_is_the_lanes(world: Any) -> None:
    """MUTATION: drop the envelope-age test and a re-claimed envelope whose state write was lost
    reads as an ended job."""
    lane, _seat = world
    lane.states[JOB].update(finished_at=10.0)  # the epoch's first seconds: the envelope is newer
    with pytest.raises(flight.Queued, match="claimed again"):
        flight.write(lane, JOB, {"key": "k", "owner": flight.OWNER, "plan": []})


def test_a_resume_claimed_while_the_finisher_plans_is_never_filed(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The interleaving: the checks pass, ``_plan`` downloads, and meanwhile the daemon's main
    thread takes a resume and claims it (the envelope moves into the job dir, no queue file is
    left). MUTATION: drop ``lane_holds`` from ``flight.write`` and both file."""
    lane, seat = world
    finish.inputs(lane, JOB, **tf._kw(seat))
    real = filing._plan

    def plan_while_the_lane_resumes(*a: Any, **k: Any) -> Any:
        out = real(*a, **k)
        (lane.queue / f".resume-{JOB}.json").write_text(json.dumps({"job_id": JOB, "reason": "by hand"}))
        assert resume.take_requests(lane) == [JOB]
        (lane.queue / f"{JOB}.json").replace(lane.job_dir(JOB) / "envelope.json")  # claim_next
        lane._write_state(JOB, claimed=True, state="submitted")
        return out

    monkeypatch.setattr(filing, "_plan", plan_while_the_lane_resumes)
    got = tf._fin(lane, seat)
    assert got["error"] == "queued_meanwhile", got
    assert seat.sent == [] and lane.broker.records == [] and flight.read(lane, JOB) is None


def test_the_checks_run_again_under_the_flights_lock(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """MUTATION: drop ``check`` from ``flight.write`` and a twin that went live while ``_plan``
    downloaded is filed beside."""
    lane, seat = world
    finish.inputs(lane, JOB, **tf._kw(seat))
    real = filing._checked
    calls = {"n": 0}

    def twin_on_the_second_look(*a: Any, **k: Any) -> Any:
        calls["n"] += 1
        if calls["n"] > 1:
            raise finish.Stop("not_eligible", "job 01JOBTWIN is live for the same request email")
        return real(*a, **k)

    monkeypatch.setattr(filing, "_checked", twin_on_the_second_look)
    with pytest.raises(finish.Stop):
        tf._fin(lane, seat)
    assert calls["n"] == 2 and seat.sent == [] and lane.broker.records == [] and flight.read(lane, JOB) is None


def test_fail_and_restore_touch_only_a_row_the_flight_moved(world: Any) -> None:
    """MUTATION: drop ``_ours`` from ``flight.fail`` / ``flight.restore`` and they stamp the lane's
    own running row ``finisher_unfiled`` or hand it back to its old state."""
    lane, _seat = world
    flight.write(lane, JOB, {"key": "k1", "owner": flight.OWNER, "plan": [], "prior": {"state": "failed"}})
    lane.broker.row.update(state="running", reason=None)  # a running row the flight never moved
    flight.fail(lane, JOB, flight.UNFILED, "nothing was filed", "k1")
    flight.restore(lane, JOB, {"state": "failed", "reason": "x: y"}, "k1")
    assert lane.broker.records == [] and lane.broker.row["state"] == "running"
    flight.in_hand(lane, JOB, "k1")  # marks the flight moved (the row is already running)
    flight.fail(lane, JOB, flight.UNFILED, "nothing was filed", "another-key")
    assert lane.broker.records == []
    flight.fail(lane, JOB, flight.UNFILED, "nothing was filed", "k1")
    assert [s for s, _f in lane.broker.records] == ["failed"]


def test_claim_next_sets_aside_an_envelope_while_a_flight_stands(tmp_path: Any) -> None:
    """MUTATION: drop the flight guard from ``Daemon.claim_next`` and the lane runs a job the
    finisher is filing: a second version and a second reply."""
    import test_drafting_lane as drafting_t

    from jobs import smd_stop

    dl, client = drafting_t._lane(tmp_path)
    jid = drafting_t._submit(dl, client)
    p = flight.path(dl, jid)
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"key": "k", "owner": flight.OWNER, "plan": []}))
    assert dl.claim_next() is None
    assert not (dl.queue / f"{jid}.json").exists() and (dl.queue / smd_stop.ENDED_DIR / f"{jid}.json").exists()
    assert dl._daemon_state(jid).get("state") != "submitted"
    p.unlink()
    drafting_t._submit(dl, client, "01DRAFTJ0B000000000000000B")
    assert dl.claim_next() == "01DRAFTJ0B000000000000000B"  # a job with no flight is claimed


def test_a_job_reads_at_most_its_rounds_of_distinct_submissions(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """MUTATION: drop ``_round`` from ``serve.answer`` and a caller that varies its rows pays the
    reader without bound; count a repeat as a new round and the wrapper's re-ask is refused."""
    lane, seat = world
    finish.inputs(lane, JOB, **tf._kw(seat))
    ran: list[Any] = []

    def counted(d: Any, job_id: str, edits: Any, **k: Any) -> dict[str, Any]:
        ran.append(edits)
        return {"ok": False, "error": "reader_failed", "message": "invented"}  # never kept

    monkeypatch.setattr(serve.finish_mod, "finish", counted)
    ask = lambda n: serve.answer(lane, {"op": "finish", "job_id": JOB, "edits": [{"ask": 1, "none": f"r{n}"}]})  # noqa: E731 - a one-line local helper that submits round n of the same finish
    assert ask(1)["error"] == "reader_failed" and ask(1)["error"] == "reader_failed"  # a repeat is no new round
    assert ask(2)["error"] == "reader_failed"
    third = ask(3)
    assert third["error"] == "rounds_spent" and len(ran) == 3, third
