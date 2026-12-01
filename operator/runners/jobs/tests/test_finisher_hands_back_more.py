"""The finisher's hand-back, beyond the plan's eight examples
(``test_finisher_hands_back.py``): one hand-back per job and its kept answer,
the form-set decision, the checklist it stands on, who finished the job, and
the cautions the attorney is told. The world is ``handback_testkit.py``'s.
Every name, matter, date and figure is invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from handback_testkit import (
    ADDED,
    BRIEF,
    World,
    _asks,
    _docx_bytes,
    _kw,
    assert_handed_back,
    hand_back,
    lane_runs,
    rows,
    stuck,
    world,  # noqa: F401 - world is the pytest fixture these tests use by name
)
from jobs.drafting.finisher import serve


# ---- 9 ------------------------------------------------------------------------------
def _kept_answer(w: World, jid: str) -> dict[str, Any]:
    return {"ok": True, "accepted": True, "outcome": "handed_back", "job_id": jid}


#: New rows (block 1: the gate never reads them, the kept answer comes first).
OTHER = [{"ask": 2, "op": "insert", "after": "block:1", "new": "Plaintiff asks for a fair resolution of the claim."}]


def _reask(w: World, jid: str, other: Any = OTHER) -> list[dict[str, Any]]:
    """The workspace asks again (its submit timed out): inputs, then new rows."""
    return [
        serve.answer(w.lane, {"op": op, "job_id": jid, "edits": other, "asks": _asks()}, **_kw(w))
        for op in ("inputs", "finish")
    ]


def test_9_a_job_the_lane_stops_again_after_a_hand_back_is_never_taken_again(world: World) -> None:
    """One hand-back per job. The lane takes the hand-back and stops again
    (here the firm saved the brief meanwhile): inputs and finish, with new
    rows, answer the kept ``handed_back`` answer (done for the workspace,
    nobody mailed), and nothing is written. MUTATION: drop ``handback.kept``
    in ``serve.answer`` and ``finish.inputs`` and the re-ask is refused
    (ops mails SMD)."""
    w = world
    jid = stuck(w)
    assert_handed_back(w, jid, hand_back(w, jid))
    theirs = _docx_bytes(BRIEF.replace("She was admitted.", "She was seen."), w.inputs, w.data(jid).parent / "t.docx")
    w.matter.save_by_hand("draft-0001", theirs)
    assert lane_runs(w, jid) == "held"
    state = (w.data(jid) / "state.json").read_bytes()
    assert _reask(w, jid) == [_kept_answer(w, jid)] * 2
    assert (w.data(jid) / "state.json").read_bytes() == state and not w.marker(jid).exists()
    assert w.matter.uploads == 0 and w.row(jid)["state"] == "held"


def test_9b_a_reask_while_the_lane_runs_and_after_it_delivers_hears_the_kept_answer(world: World) -> None:
    """The workspace's submit timed out (pending), the lane took the marker and
    is running the job: the re-ask (and ops' settle, which asks for inputs)
    hears ``handed_back``, never ``not_eligible``. After the lane delivered,
    the same. Nothing is written and the job is delivered once. MUTATION:
    drop ``handback.kept`` and the running re-ask answers ``not_eligible``."""
    w = world
    jid = stuck(w)
    assert_handed_back(w, jid, hand_back(w, jid))
    seen: list[Any] = []

    def reask(job_id: str) -> None:
        seen.append(w.row(job_id)["state"])
        seen.append(_reask(w, job_id))

    w.during = reask
    assert lane_runs(w, jid) == "delivered"
    w.during = None
    assert seen == ["running", [_kept_answer(w, jid)] * 2]
    assert _reask(w, jid) == [_kept_answer(w, jid)] * 2  # delivered since
    assert not w.marker(jid).exists() and w.lane.tick() is None
    assert w.matter.sent == ["draft-0001", "notes-0001"] and len(w.audits("DELIVERY_PROVEN", jid)) == 1


# ---- the cautions -------------------------------------------------------------------
def test_the_cautions_the_gate_computed_are_listed_in_the_lanes_notes(world: World) -> None:
    """What the attorney used to be told by the finisher's own notes reaches
    the lane's notes: the gate's code-computed cautions, kept with the
    hand-back and rendered under "Across the brief". MUTATION: drop
    ``cautions=`` in ``ReviseRun._revise_notes`` and the notes lose them."""
    w = world
    jid = stuck(w)
    got = hand_back(w, jid, rows(w, added=f"{ADDED} Quillfeather will preside."))
    assert_handed_back(w, jid, got)
    kept = json.loads((w.lane.job_dir(jid) / "finisher" / "handback.json").read_text())["cautions"]
    assert lane_runs(w, jid) == "delivered"
    notes = "\n".join(w.matter.texts("notes-0001"))
    for sec in kept:
        assert sec["heading"] in notes
        assert all(line in notes for line in sec["lines"])
    assert "Words not found in the file" in [s["heading"] for s in kept]
    assert any("Quillfeather" in line for s in kept for line in s["lines"])


def test_each_caution_is_written_by_code_from_the_gate_report() -> None:
    """One of each: a value changed (with where else it appears and where the
    old one stays), a word that may be a name found nowhere in the file, and a
    shortened quotation with the words it leaves out. Rendered by the lane's
    notes as code text."""
    from jobs.drafting.finisher import cautions, handback
    from jobs.drafting.revise import notes as notes_mod

    report = {
        "values": [
            {"block": 4, "kind": "money", "old": "$49,300.00", "new": "$51,200.00", "also": [9], "old_also": [12]}
            | {"from_email": True, "quoted_from": None},
            {"block": 7, "kind": "possible name", "old": "", "new": "Quillfeather", "also": [], "old_also": []},
        ],
        "quotes": [
            {
                "quote": "the pain ... never left",
                "found_in": "quote:Exampletown Clinic note.pdf",
                "omits": ["in her neck"],
            }
        ],
    }
    got = cautions.sections(report)
    assert got == [
        {
            "heading": "Values changed",
            "lines": [
                'Block 4: "$49,300.00" is now "$51,200.00" (the value is in your email). The new value also '
                "appears in block 9. The old value still appears in block 12."
            ],
        },
        {"heading": "Words not found in the file", "lines": ['Block 7: "Quillfeather"']},
        {
            "heading": "Quotations shortened",
            "lines": ['"the pain ... never left" (from Exampletown Clinic note.pdf) leaves out: "in her neck"'],
        },
    ]
    assert cautions.sections({"values": [], "quotes": []}) == []
    assert handback.cautions_for(Path("/nonexistent")) == []
    md = notes_mod.write(
        title="mediation brief", job_tail="ABC123", requester="admin@firm.example", items=[],
        revision={}, markers=[], prior_notes="", across=notes_mod.HANDOFF_ACROSS,
        cautions=cautions.valid(got),
    )  # fmt: skip
    across = md.index("## Across the brief")
    for sec in got:
        assert md.index(f"## {sec['heading']}") > across
        assert all(f"- {line}" in md for line in sec["lines"])


# ---- 10 -----------------------------------------------------------------------------
def test_10_a_resumed_run_that_reads_the_form_set_decision_otherwise_files_nothing(world: World) -> None:
    """The form-set decision is taken once, at inputs, and recorded on the
    handed-back edit stage. A resumed run that reads the job otherwise (a saved
    form record appeared meanwhile) fails closed (``handoff_mismatch``):
    nothing filed, nothing sent. MUTATION: drop the check in ``ReviseRun._walk``
    and the lane revises the set from its saved values instead."""
    from jobs.drafting.forms.saved import PRIOR as SAVED

    w = world
    jid = stuck(w)
    assert_handed_back(w, jid, hand_back(w, jid))
    edit = json.loads((w.data(jid) / "state.json").read_text())["revise-edit"]
    assert edit["by"] == "finisher" and edit["form_set"] is False
    units = [{"draft_name": "Brief.docx", "paper_template": "example"}]
    (w.data(jid) / SAVED).write_text(json.dumps({"units": units}), encoding="utf-8")
    assert lane_runs(w, jid) == "failed"
    assert w.row(jid)["reason"].startswith("handoff_mismatch: ")
    assert w.matter.uploads == 0 and w.audits("DELIVERY_PROVEN", jid) == []


def test_10b_a_form_set_is_never_handed_back(world: World) -> None:
    """A form set the Operator drafted is revised from its saved values, not by
    edit rows: refused at inputs (``form_set``), nothing written."""
    from jobs.drafting.forms.saved import PRIOR as SAVED

    w = world
    jid = stuck(w)
    units = [{"draft_name": "Brief.docx", "paper_template": "example"}]
    (w.data(jid) / SAVED).write_text(json.dumps({"units": units}), encoding="utf-8")
    got = serve.answer(w.lane, {"op": "inputs", "job_id": jid}, **_kw(w))
    assert got.get("ok") is False and got.get("error") == "form_set", got
    assert not (w.lane.job_dir(jid) / "finisher" / "inputs.json").exists() and not w.marker(jid).exists()


# ---- 11 -----------------------------------------------------------------------------
def test_11_a_job_stopped_before_its_checklist_is_refused(world: World) -> None:
    """The hand-back stands on the lane's checklist: a job with none is refused
    at inputs (``no_checklist``), nothing written. MUTATION: drop the
    ``has_checklist`` test in ``finish.check``."""
    w = world
    jid = stuck(w)
    (w.data(jid) / "checklist.json").unlink()
    got = serve.answer(w.lane, {"op": "inputs", "job_id": jid}, **_kw(w))
    assert got.get("ok") is False and got.get("error") == "no_checklist", got
    assert not (w.lane.job_dir(jid) / "finisher" / "inputs.json").exists() and not w.marker(jid).exists()


# ---- 12 -----------------------------------------------------------------------------
def test_12_a_handed_back_delivery_is_recorded_as_finished_by_the_operator(world: World) -> None:
    """Work health reads who finished a job delivered after it stopped: a
    hand-back is the Operator's, never "a person stepped in". MUTATION: drop
    ``finished_by`` in ``DraftingLane._report`` and the line names a person."""
    w = world
    jid = stuck(w)
    assert_handed_back(w, jid, hand_back(w, jid))
    assert lane_runs(w, jid) == "delivered"
    rows_ = w.audits("DRAFTING_JOB_DELIVERED", jid)
    assert len(rows_) == 1 and rows_[0].get("finished_by") == "operator", rows_
