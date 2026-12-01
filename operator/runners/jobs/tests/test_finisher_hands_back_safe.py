"""The finisher's hand-back, review round 2 (2026-12-01): a re-ask while the
lane runs the job, what the lane's notes say of each item, a hand-back cut
short after its pin, and filing only the text that was checked. The world is
``handback_testkit.py``'s: the real broker, lane, resume and finisher verbs.
Every name, matter, date and figure is invented (Example / Exampletown)."""

from __future__ import annotations

import io
import json
import threading
import time
from typing import Any

import docx
import pytest
from handback_testkit import (
    GOOD_CONCLUSION,
    KEY,
    REQUEST,
    World,
    _asks,
    _block,
    _kw,
    assert_handed_back,
    hand_back,
    lane_runs,
    rows,
    stuck,
    world,  # noqa: F401 - world is the pytest fixture these tests use by name
)
from jobs.drafting.finisher import handback, serve
from test_drafting_deliver_by_smd import GATEWAY_PID
from test_drafting_revise import RunClient, scripted_edit, scripted_read


def _inline(fn: Any, args: tuple[Any, ...]) -> None:
    fn(*args)


# ---- a re-ask while the lane runs the job -------------------------------------------------
def test_a_reask_while_the_lane_runs_the_job_hears_its_kept_answer_through_the_broker(world: World) -> None:
    """The workspace's inputs verb, asked while the lane runs the handed-back
    job (ledger ``running``), reaches the daemon and hears the kept
    ``handed_back``: done, never mailed. MUTATION: put back the broker's state
    filter in ``drafting_finish._job`` and it answers ``not_eligible``, which
    the ops wrapper mails to SMD."""
    w = world
    jid = stuck(w)
    assert_handed_back(w, jid, hand_back(w, jid))
    w.broker.drafting.finish_inputs_wait = 20.0
    heard: dict[str, Any] = {}

    def during(job_id: str) -> None:
        assert w.row(job_id)["state"] == "running"
        req = {"action": "drafting_job_finish_inputs", "job_id": job_id}
        t = threading.Thread(target=lambda: heard.update(w.broker.handle(req, peer_pid=GATEWAY_PID, peer_uid=0)))
        t.start()
        end = time.monotonic() + 20
        while t.is_alive() and time.monotonic() < end:
            serve.take(w.lane, spawn=_inline, **_kw(w))
            time.sleep(0.02)
        t.join()

    w.during = during
    assert lane_runs(w, jid) == "delivered"
    assert heard == {"ok": True, "accepted": True, "outcome": "handed_back", "job_id": jid}, heard


# ---- what the lane's notes say of each item -----------------------------------------------
def test_the_lanes_notes_never_say_made_for_an_item_code_cannot_decide_or_one_declared(world: World) -> None:
    """Ask 1 is made (code checks it: "Yes"); ask 2 is declared not made by the
    session (``{ask, none}``): the lane's notes say "No" with the stated reason
    and how ("left as filed"), and the reply carries no per-item claim.
    MUTATION: drop the declaration in ``handback.statuses`` and the notes say
    the declared ask is to be read, or (with the old upgrade) "Yes"."""
    w = world
    jid = stuck(w)
    why = "the conclusion already asks the mediator to resolve the case"
    edits = [rows(w)[0], {"ask": 2, "none": why}]
    got = hand_back(w, jid, edits=edits)
    assert_handed_back(w, jid, got)
    rev = json.loads((w.data(jid) / "revision.json").read_text())
    by = {s["id"]: s for s in rev["statuses"]}
    assert (by["c1"]["status"], by["c2"]["status"], by["c2"]["how"]) == ("met", "not_met", "declared")
    assert by["c2"]["detail"] == why
    assert lane_runs(w, jid) == "delivered"
    filed = docx.Document(io.BytesIO(w.matter.files["notes-0001"][-1]))
    table = [[c.text for c in r.cells] for r in filed.tables[0].rows]
    assert table[1][0] == "c1" and table[1][2] == "Yes"
    assert table[2][0] == "c2" and table[2][2:] == ["No", "left as filed, for the reason given below"], table
    assert f"c2: {why}" in "\n".join(w.matter.texts("notes-0001"))
    reply = w.verdicts[-1].to_list()
    assert "not_met" not in json.dumps(reply) and why not in json.dumps(reply)  # no per-item claim in the reply


def test_an_item_code_cannot_decide_stays_to_be_read() -> None:
    """MUTATION: put back the read-to-met upgrade in ``handback.statuses`` and
    an item code cannot decide is recorded, and printed, as made."""
    from jobs.drafting.revise import checklist as ck, notes as notes_mod
    from test_drafting_revise import BRIEF

    edited = BRIEF.replace("recognize the strength of her case", "value her case fairly")
    tone = "Make the conclusion warmer in tone"  # kind "other", nothing code can test
    items = [ck.Item(**KEY["items"][0]), ck.Item("c2", tone, "other", "Conclusion")]
    untouched = [{"i": 1, "text": REQUEST.splitlines()[0], "edited": True, "none": None}]
    sts, not_made = handback.statuses(BRIEF, edited, items, untouched)
    assert not_made == [] and [(s["status"], s["how"]) for s in sts] == [("met", "code"), ("read", "reading")]
    md = notes_mod.write(
        title="mediation brief", job_tail="ABC123", requester="admin@firm.example", items=items,
        revision={"statuses": sts}, markers=[], prior_notes="", across=notes_mod.HANDOFF_ACROSS,
    )  # fmt: skip
    row = next(line for line in md.splitlines() if line.startswith("| c2 |"))
    assert "| See below | read against your request |" in row
    assert "- c2: code cannot decide this item; read against the request" in md
    # An ask the session neither edited nor declared is never "made" either.
    none = [{"i": 2, "text": f"{tone}.", "edited": False, "none": None}]
    sts, _ = handback.statuses(BRIEF, edited, items, untouched + none)
    assert (sts[1]["status"], sts[1]["detail"]) == ("not_met", "no edit was made for it")


def test_a_short_declared_ask_inside_another_items_words_leaves_that_item_to_code() -> None:
    """A declared ask whose few words sit inside a changed item's quote is not
    that item's ask: the item stays decided by code ("met"). MUTATION: match by
    substring again and the changed item is printed "left as filed"."""
    from jobs.drafting.revise import checklist as ck
    from test_drafting_revise import BRIEF

    edited = BRIEF.replace("recognize the strength of her case", "value her case fairly")
    item = ck.Item(**KEY["items"][0])
    short = " ".join(item.quote.split()[:2])
    assert short and short != item.quote
    declared = [{"i": 2, "text": short, "edited": False, "none": "an invented reason"}]
    sts, _ = handback.statuses(BRIEF, edited, [item], declared)
    assert (sts[0]["status"], sts[0]["how"]) == ("met", "code"), sts
    exact = [{"i": 2, "text": item.quote.upper() + ".", "edited": False, "none": "an invented reason"}]
    sts, _ = handback.statuses(BRIEF, edited, [item], exact)
    assert (sts[0]["status"], sts[0]["how"], sts[0]["detail"]) == ("not_met", "declared", "an invented reason")


def test_the_handed_back_notes_claim_nothing_the_cautions_contradict() -> None:
    """The unconditional "every value is word for word in your email, the brief
    or the file" is gone: the cautions list unfound words and shortened
    quotations. MUTATION: put the sentence back."""
    from jobs.drafting.revise import notes as notes_mod

    across = " ".join(notes_mod.HANDOFF_ACROSS)
    assert "word for word" not in across.split("unchanged, word for word.", 1)[1]
    assert "Each new value is listed below with where else it appears." in notes_mod.HANDOFF_ACROSS


# ---- a hand-back cut short after its pin --------------------------------------------------
def test_a_hand_back_cut_short_after_its_pin_is_re_edited_by_a_hand_resume(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lane had made its own edit (revise-edit done, its revised.md on disk)
    before it stopped; the hand-back stops right after the base pin. SMD resumes
    the job by hand: the lane edits again against the pinned base, and never
    renders the old revised.md over it. MUTATION: clear the stages with the
    marks (last) instead of first and the old text files as reviewed."""
    w = world
    jid = stuck(w)
    old = "Plaintiff asks the mediator to OLD LANE TEXT."
    st_path = w.data(jid) / "state.json"
    st = json.loads(st_path.read_text())
    st["revise-edit"] = {"status": "done", "at": "2026-11-30T10:00:00"}
    st_path.write_text(json.dumps(st))
    base = (w.data(jid) / "base" / "base.md").read_text()
    (w.data(jid) / "revised.md").write_text(
        base.replace("Plaintiff asks the mediator to recognize the strength of her case.", old)
    )
    real = handback._pin

    def crash(*a: Any, **k: Any) -> None:
        real(*a, **k)
        raise OSError("the seat stopped")

    monkeypatch.setattr(handback, "_pin", crash)
    req = {"op": "finish", "job_id": jid, "edits": rows(w), "asks": _asks()}
    assert serve.answer(w.lane, {"op": "inputs", "job_id": jid}, **_kw(w)).get("ok")
    out = serve.answer(w.lane, req, **_kw(w))
    assert out.get("ok") is False and not w.marker(jid).exists(), out
    assert "revise-edit" not in json.loads(st_path.read_text())
    # SMD resumes it by hand.
    got = w.broker.handle(
        {"action": "drafting_job_resume", "job_id": jid, "reason": "resumed after the seat stopped"},
        peer_pid=GATEWAY_PID,
        peer_uid=0,
    )
    assert got.get("ok"), got
    w.model = RunClient(scripted_edit({"XI. CONCLUSION": GOOD_CONCLUSION}), scripted_read(), KEY)
    assert lane_runs(w, jid) == "delivered"
    assert "edit" in w.model.stages  # the lane edited again
    filed = "\n".join(w.matter.texts("draft-0001"))
    assert "OLD LANE TEXT" not in filed and "value her case fairly" in filed


# ---- filing only the text that was checked ------------------------------------------------
def test_a_figure_the_render_reserves_is_never_filed_as_checked(world: World) -> None:
    """The rows put a settlement figure in the attorney's value section; the
    lane's render reserves it for the attorney (``render.reserve_judgment``), so
    the rendered brief is not the text the finisher's gate and reader checked:
    failed closed (``handoff_unchecked``), nothing filed, nothing sent.
    MUTATION: drop ``_filed_is_checked`` in ``ReviseRun._render_revise`` and a
    brief nobody checked files."""
    w = world
    jid = stuck(w)
    n = _block(w, "{{ATTORNEY")
    figure = {"ask": 2, "op": "insert", "after": f"block:{n}", "new": "The settlement range is $49,300.00."}
    got = hand_back(w, jid, edits=[*rows(w), figure])
    assert_handed_back(w, jid, got)
    kept = json.loads((w.lane.job_dir(jid) / "finisher" / "handback.json").read_text())["checked_sha256"]
    assert kept == handback.checked_sha((w.data(jid) / "revised.md").read_text())
    assert lane_runs(w, jid) == "failed"
    assert w.row(jid)["reason"].startswith("handoff_unchecked: the rendered brief is not the text"), w.row(jid)
    assert w.matter.uploads == 0 and w.audits("DELIVERY_PROVEN", jid) == []
