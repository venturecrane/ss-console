"""The finisher hands a stuck revision back to the revise lane (step A of the
handoff plan, 2026-12-01): one test per example in the plan's "Examples".

THE ACT. A revision of a filed draft that the revise lane could not finish is
finished in the client's ops workspace: the session proposes edit rows, the
seat's code checks them (``drafting/finisher/accept.py`` and the reader) and,
on its yes, writes the accepted edits as the revise lane's own ``revise-edit``
artifact (``data/revised.md`` and ``data/revision.json``), drops the lane's
resume marker (``queue/.resume-<id>.json``) under ``flight_guard``, and
answers ``handed_back``. The finisher files nothing and sends nothing: the
lane's own stages render, write the attorney notes, file the new versions and
send the one normal reply, as for any revision it finishes alone.

THE SEAT HERE IS REAL: the real broker in process (its drafting verbs, ledger
and audit log; ``test_drafting_deliver_by_smd.py``'s wiring), the real
``DraftingLane`` claiming from its queue and recording through the broker, the
real ``resume.take_requests``, the real finisher verbs (``finish.inputs``,
``serve.answer``) and the real ``ReviseRun`` (the lane's child, run inline the
way ``lifecycle_matrix.py`` runs one: the same ``runner_for`` and verdict file
as ``jobs draft``). Only the outside is faked: Smokeball's files by id
(``Matter``, a ``VersionSeat`` with dates) and the model vendor's client
(``RunClient``), and the finisher's reader (its doorway, as the finisher's own
tests fake it).

Lifecycle cells (the drafting lane's lifecycle evidence is these tests, the
finisher's own and the host-matrix goldens; ``lifecycle_matrix.py`` is the
chronology's, generated from its dag, and holds no drafting cell). They
replace the filing cells of ``test_finisher_finish.py`` (``finisher_unfiled``,
``finisher_partial``, the flight), which go with ``filing.py``:

* failed  + accepted rows        -> failed, ``handed_back``, resume marker
                                    -> running -> delivered by the lane (review ``handoff_check``), one reply   [1, 7]
* failed  + accepted rows, then the firm saves the file
                                    -> running -> held ``filing_refused`` by the lane, nothing written over      [5]
* failed  + the firm saved before inputs -> delivered from the base the finisher handed out (the pin)         [5b]
* failed  + rows refused twice   -> failed, unchanged; a third submission ``rounds_spent``; nothing
                                    written, filed or sent (ops mails SMD once)                                 [2]
* failed  + session died after inputs -> failed, unchanged, nobody told; the attempt is ops' to count          [3]
* failed  + restart mid-acceptance -> the same rows again -> one hand-back, one delivery                       [4]
* failed  + a lane filing sent and not proven, or its record unreadable
                                    -> refused ``may_have_been_sent`` at inputs and finish, nothing touched   [6]
* lane alone                     -> delivered (review ``passed``) as on main; proof mode stops at ``file``     [8]
* form set: ``record_for`` decided when taken, the resumed run fails closed on a disagreement
                                    (the builder's test: not one of the plan's eight examples)

THE OUTCOME KEY. These tests read the answer's ``outcome`` field as
``handed_back``; the builder names it in ``finish.py`` and these tests follow.

Every name, matter, date and figure is invented (Example / Exampletown); no
test makes a network call or a model call.
"""

from __future__ import annotations

import json
import os
import pathlib
from pathlib import Path
from typing import Any

import pytest
from handback_testkit import (
    ADDED,
    BRIEF,
    FOLDER,
    GOOD_CONCLUSION,
    KEY,
    OPEN,
    Matter,
    RunClient,
    World,
    _asks,
    _block,
    _docx_bytes,
    _kw,
    assert_handed_back,
    hand_back,
    lane_runs,
    replied,
    rows,
    scripted_edit,
    scripted_read,
    stuck,
    submit,
    world,  # noqa: F401 - world is the pytest fixture these tests use by name
)
from jobs import proof_mode, resume
from jobs.drafting import endings
from jobs.drafting.finisher import finish, serve


# ---- 1 ------------------------------------------------------------------------------
def test_1_a_stuck_revision_is_handed_back_and_the_lane_files_and_replies_once(world: World) -> None:
    """Example 1. The attorney gets new versions of the same files and the
    Operator's one normal reply with the lane's attorney notes; SMD gets
    nothing. The delivery proof says ``handoff_check``, never ``passed``."""
    w = world
    jid = stuck(w)
    got = hand_back(w, jid)
    assert_handed_back(w, jid, got)

    assert lane_runs(w, jid) == "delivered"
    assert w.matter.sent == ["draft-0001", "notes-0001"]  # new versions of the same ids, brief first, once each
    text = w.matter.texts("draft-0001")
    assert any("value her case fairly" in t for t in text) and text.count(ADDED) == 1
    assert not any("recognize the strength of her case" in t for t in text)
    notes = "\n".join(w.matter.texts("notes-0001"))
    assert "The filed draft's notes." in notes  # the lane's notes, carried from the filed draft
    assert "Revision of the filed" in notes  # written by the lane (revise/notes.py), not the workspace
    row = w.row(jid)
    assert row["state"] == "delivered" and row["folder_id"] == FOLDER
    assert w.wakes() == [jid]  # one normal reply
    assert "Outcome: delivered." in w.lane._daemon_state(jid)["wake"]["task"]
    v = w.verdicts[-1]
    assert v.outcome == "delivered" and v.proof["mode"] == "revise"
    assert v.proof["review"] == "handoff_check"  # the code's check, never the review the lane runs
    proven = w.audits("DELIVERY_PROVEN", jid)
    assert len(proven) == 1 and proven[0]["review"] == "handoff_check"
    assert [f["file_id"] for f in proven[0]["files"]] == ["draft-0001", "notes-0001"]


# ---- 2 ------------------------------------------------------------------------------
def test_2_edits_with_a_figure_found_nowhere_are_refused_twice_and_nothing_moves(world: World) -> None:
    """Example 2. Two rounds of rows each carrying a figure in no source are
    refused by code; a third is refused unread. Nothing was written, filed or
    sent: the job is exactly as the lane left it, and the finisher's own
    ledger endings are gone (the hold is the workspace's, by its codes)."""
    w = world
    jid = stuck(w)
    before = w.row(jid)
    n = _block(w, "$49,300.00")
    bad = [*rows(w), {"ask": 2, "region": f"block:{n}", "old": "$49,300.00", "new": "$94,300.00"}]
    bad2 = [*rows(w), {"ask": 2, "region": f"block:{n}", "old": "$49,300.00 billed", "new": "$93,400.00 billed"}]
    for edits in (bad, bad2):
        got = hand_back(w, jid, edits)
        assert got.get("ok") is True and got.get("accepted") is False, got
        assert got.get("outcome") != "handed_back" and got["reasons"]
    third = serve.answer(w.lane, {"op": "finish", "job_id": jid, "edits": rows(w), "asks": _asks()}, **_kw(w))
    assert third.get("error") == "rounds_spent", third

    assert not (w.data(jid) / "revised.md").exists()  # nothing written
    assert not w.marker(jid).exists() and not (w.lane.queue / f"{jid}.json").exists()
    assert w.matter.uploads == 0 and w.audits("DELIVERY_PROVEN", jid) == []  # nothing filed
    assert w.wakes() == []  # nothing sent
    assert {k: w.row(jid)[k] for k in ("state", "reason")} == {k: before[k] for k in ("state", "reason")}
    assert not (w.lane.job_dir(jid) / "finisher" / "flight.json").exists()
    assert "finisher_partial" not in endings.ENDINGS and "finisher_unfiled" not in endings.ENDINGS


# ---- 3 ------------------------------------------------------------------------------
def test_3_a_session_that_stops_after_reading_changes_nothing_and_tells_no_one(world: World) -> None:
    """Example 3. The session read the job and stopped (minute 20). Nobody is
    told, the job stays the lane's as it was, every tick leaves it, and a
    second attempt reads it again from the start."""
    w = world
    jid = stuck(w)
    before = w.row(jid)
    assert serve.answer(w.lane, {"op": "inputs", "job_id": jid}, **_kw(w)).get("ok")
    for _ in range(3):  # the lane's own ticks, markers and the old 60 s scan's place
        w.lane.poll_requests()
        assert w.lane.tick() is None
    assert not hasattr(serve, "scan")  # no timer acts on a finisher job
    assert w.wakes() == [] and w.matter.uploads == 0 and w.audits("DELIVERY_PROVEN", jid) == []
    assert {k: w.row(jid)[k] for k in ("state", "reason")} == {k: before[k] for k in ("state", "reason")}
    assert not w.marker(jid).exists() and not (w.data(jid) / "revised.md").exists()
    again = serve.answer(w.lane, {"op": "inputs", "job_id": jid}, **_kw(w))  # attempt 2
    assert again.get("ok") and again["blocks"]
    assert_handed_back(w, jid, hand_back(w, jid))


# ---- 4 ------------------------------------------------------------------------------
class _MarkerLost:
    """The Operator dies at the resume marker's write, once: the marker never
    lands (whatever write the builder uses: a write, a rename, an os.replace)."""

    def __init__(self, mp: pytest.MonkeyPatch) -> None:
        self.armed = True
        real_write, real_replace, real_os_replace = pathlib.Path.write_text, pathlib.Path.replace, os.replace

        def hit(*names: Any) -> None:
            if self.armed and any(resume.MARKER_PREFIX in Path(str(n)).name for n in names):
                self.armed = False
                raise OSError("the Machine stopped")

        def write_text(p: Path, *a: Any, **k: Any) -> Any:
            hit(p)
            return real_write(p, *a, **k)

        def replace(p: Path, target: Any) -> Any:
            hit(p, target)
            return real_replace(p, target)

        def os_replace(src: Any, dst: Any, *a: Any, **k: Any) -> Any:
            hit(src, dst)
            return real_os_replace(src, dst, *a, **k)

        mp.setattr(pathlib.Path, "write_text", write_text)
        mp.setattr(pathlib.Path, "replace", replace)
        mp.setattr(os, "replace", os_replace)


@pytest.mark.parametrize("cut", ["before_the_marker", "after_the_lane_took_it"])
def test_4_a_restart_mid_acceptance_applies_the_edits_once_and_delivers_once(
    world: World, monkeypatch: pytest.MonkeyPatch, cut: str
) -> None:
    """Example 4. The Operator restarts halfway through accepting. The same
    rows asked again are applied once (the added sentence appears once), the
    lane runs once and the attorney gets one delivery: one version per file,
    one delivered row, one reply."""
    w = world
    jid = stuck(w)
    if cut == "before_the_marker":
        _MarkerLost(monkeypatch)
        first = hand_back(w, jid)
        assert first.get("outcome") != "handed_back", first  # it never said it was done
        assert not w.marker(jid).exists() and w.matter.uploads == 0
        again = serve.answer(
            w.lane, {"op": "finish", "job_id": jid, "edits": rows(w), "asks": _asks()}, **_kw(w)
        )  # the session asks again with the same rows: not a new round
        assert_handed_back(w, jid, again)
        assert lane_runs(w, jid) == "delivered"
    else:
        first = hand_back(w, jid)
        assert_handed_back(w, jid, first)
        assert resume.take_requests(w.lane) == [jid]
        again = serve.answer(w.lane, {"op": "finish", "job_id": jid, "edits": rows(w), "asks": _asks()}, **_kw(w))
        assert again == first  # the kept answer: nothing written again
        assert not w.marker(jid).exists()  # no second marker for a job the lane holds
        assert w.lane.tick() == "delivered"
    assert w.lane.tick() is None  # nothing left to run
    assert w.matter.sent == ["draft-0001", "notes-0001"]
    assert w.matter.texts("draft-0001").count(ADDED) == 1
    assert len(w.audits("DELIVERY_PROVEN", jid)) == 1 and w.wakes() == [jid]
    assert len([v for v in w.verdicts if v.outcome == "delivered"]) == 1


# ---- 5 ------------------------------------------------------------------------------
def test_5_a_file_the_firm_saved_after_the_hand_back_is_never_written_over(world: World) -> None:
    """Example 5. After the hand-back the firm edits the filed brief. The
    lane's own compare-and-stop holds the job (``filing_refused``): nothing is
    written over and nothing is sent."""
    w = world
    jid = stuck(w)
    assert_handed_back(w, jid, hand_back(w, jid))
    theirs = _docx_bytes(
        BRIEF.replace("She was admitted.", "She was admitted overnight."), w.inputs, w.data(jid).parent / "t.docx"
    )
    w.matter.save_by_hand("draft-0001", theirs)

    assert lane_runs(w, jid) == "held"
    assert w.row(jid)["reason"].startswith("filing_refused: ")
    assert w.matter.uploads == 0 and w.matter.files["draft-0001"][-1] == theirs
    assert len(w.matter.files["notes-0001"]) == 1  # the notes describe the brief still filed
    assert w.audits("DELIVERY_PROVEN", jid) == []


def test_5b_a_file_the_firm_saved_before_the_session_read_it_is_the_base_the_lane_files_from(world: World) -> None:
    """Example 5, the pin (the plan's named risk). The firm saved the brief
    after the lane stopped and before the session read it: the session's rows
    are written against the newer file, so the lane files from the base the
    finisher handed out (its sha and version), never its own older download,
    and the firm's own words stay in the new version."""
    w = world
    jid = stuck(w)
    theirs = _docx_bytes(
        BRIEF.replace("She was admitted.", "She was admitted overnight."), w.inputs, w.data(jid).parent / "t.docx"
    )
    w.matter.save_by_hand("draft-0001", theirs)
    assert_handed_back(w, jid, hand_back(w, jid))

    assert lane_runs(w, jid) == "delivered"
    text = w.matter.texts("draft-0001")
    assert any("She was admitted overnight." in t for t in text)  # the firm's edit is kept
    assert any("value her case fairly" in t for t in text) and text.count(ADDED) == 1
    assert w.matter.sent == ["draft-0001", "notes-0001"]


# ---- 6 ------------------------------------------------------------------------------
@pytest.mark.parametrize("record", ["sent_not_proven", "unreadable"])
def test_6_a_filing_that_may_have_been_sent_is_never_taken(world: World, record: str) -> None:
    """Example 6. The lane's own filing died after an upload with no read-back
    (or its record cannot be read). The workspace never takes the job: inputs
    are refused ``may_have_been_sent`` (SMD's "read the thread first" email is
    the ops side's), and nothing is downloaded, written or sent."""
    w = world
    jid = submit(w)
    w.model = RunClient(scripted_edit({"XI. CONCLUSION": GOOD_CONCLUSION}), scripted_read(), KEY)
    w.matter.swallow = True
    assert w.lane.tick() == "failed"
    w.model = None
    replied(w, jid)
    assert w.row(jid)["reason"].startswith("stage_unfinished: file: ")
    state = json.loads((w.data(jid) / "versions.json").read_text())
    assert state["draft"]["sent"] and not state["draft"].get("proven")
    if record == "unreadable":
        (w.data(jid) / "versions.json").write_text("{not json")
    uploads = w.matter.uploads

    got = serve.answer(w.lane, {"op": "inputs", "job_id": jid}, **_kw(w))
    assert got.get("ok") is False and got.get("error") == "may_have_been_sent", got
    with pytest.raises(finish.Stop) as exc:
        finish.inputs(w.lane, jid, seat_factory=lambda: w.matter)
    assert exc.value.error == "may_have_been_sent"
    fin = serve.answer(w.lane, {"op": "finish", "job_id": jid, "edits": rows(w), "asks": _asks()}, **_kw(w))
    assert fin.get("ok") is False and fin.get("error") == "may_have_been_sent", fin
    assert not (w.lane.job_dir(jid) / "finisher" / "inputs.json").exists()
    assert not w.marker(jid).exists() and w.matter.uploads == uploads and w.wakes() == []


# ---- 7 ------------------------------------------------------------------------------
def test_7_an_open_question_the_edits_leave_is_listed_open_counted_by_code(world: World) -> None:
    """Example 7. The accepted edits leave a question for the attorney (an
    ATTORNEY marker). The delivered reply's open list is the lane's render
    count of the checked draft: the filed brief's own open item and the new
    one, two, in the delivered row and the verdict alike; the workspace
    supplies no count."""
    w = world
    jid = stuck(w)
    got = hand_back(w, jid, rows(w, added=f"{ADDED} {OPEN}"))
    assert_handed_back(w, jid, got)
    assert lane_runs(w, jid) == "delivered"
    open_items = [m["text"] for m in w.verdicts[-1].markers]
    assert open_items == [
        "settlement authority, the target figure, and any bracket",
        "confirm the bracket with the client before the session",
    ]
    rendered = json.loads((w.data(jid) / "state.json").read_text())["render"]["markers"]
    assert [m["text"] for m in rendered] == open_items  # counted by the lane's render, from the checked draft
    stored = json.loads(w.row(jid)["delivery_json"])[
        "markers"
    ]  # what the DELIVER turn lists (drafting_ledger.REPORT_LISTS)
    assert [m["text"] for m in stored] == open_items
    assert any("confirm the bracket with the client" in t for t in w.matter.texts("draft-0001"))


# ---- 8 ------------------------------------------------------------------------------
def test_8_a_revision_the_lane_finishes_alone_finishes_exactly_as_today(world: World) -> None:
    """Example 8. A revision the lane finishes on its own: no finisher dir, no
    marker, the lane's own review status (``passed``), one version per file
    and one reply; the finisher's markers on the lane's ticks touch nothing.
    In proof mode the same revision reaches ``file`` and sends nothing."""
    from jobs.drafting.revise.run import ReviseRun

    w = world
    filed = {fid: list(v) for fid, v in w.matter.files.items()}
    w.model = RunClient(scripted_edit({"XI. CONCLUSION": GOOD_CONCLUSION}), scripted_read(), KEY)
    jid = submit(w)
    w.lane.poll_requests()
    assert w.lane.tick() == "delivered"
    w.lane.poll_requests()
    v = w.verdicts[-1]
    assert v.proof["review"] == "passed"  # never handoff_check: no workspace touched it
    assert [p["review"] for p in w.audits("DELIVERY_PROVEN", jid)] == ["passed"]
    assert w.matter.sent == ["draft-0001", "notes-0001"] and w.wakes() == [jid]
    assert not (w.lane.job_dir(jid) / "finisher").exists() and not w.marker(jid).exists()

    w.matter = Matter({fid: v[0] for fid, v in filed.items()})  # the same revision asked again, in proof mode
    proof = submit(w, ref="<revise-proof@mail.firm.example>")
    jd = w.lane.job_dir(proof)
    jd.mkdir(parents=True)
    (w.lane.queue / f"{proof}.json").replace(jd / "envelope.json")  # the claim moves it into the job dir
    w.lane._write_job(proof)
    os.environ[proof_mode.PROOF_ENV] = "1"
    try:
        pv = ReviseRun(
            jd, inputs_dir=str(w.inputs), pricing=str(w.pricing), seat_factory=lambda: w.matter,
            client=w.model, log=lambda _m: None,
        ).run()  # fmt: skip
    finally:
        os.environ.pop(proof_mode.PROOF_ENV, None)
    assert (pv.outcome, pv.stage) == (proof_mode.OUTCOME, "file") and w.matter.sent == []
