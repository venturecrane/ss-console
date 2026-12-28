"""The free trial of the negotiation readers' instructions (negotiation_check.py ``collect``, ``give``,
``decide``): what a read is given is what a real slot gives it, and answers put beside it are held to the seat's
own code and to a file of right answers. Made-up documents only."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import direct_model, negotiation_check as nc
from workrunner_adapters.tests import test_negotiation_direct_reads as dr, test_negotiation_sitting as ns


def _saved(tmp: Path, plan: dict[str, Any] | None = None) -> Path:
    path = tmp / "saved.json"
    path.write_text(json.dumps(plan or ns.PLAN))
    return path


def _answer(to: Path, by_read: dict[int, dict[int, list[dict[str, Any]]]]) -> None:
    for r, said in by_read.items():
        docs = [{"doc": n, "events": events} for n, events in said.items()]
        (to / f"read-{r}" / "batch-1" / "events.json").write_text(json.dumps({"documents": docs}))


def _run(capsys: Any, *argv: Any) -> dict[str, Any]:
    assert nc.main([str(a) for a in argv]) == 0
    return json.loads(capsys.readouterr().out)


def test_each_read_is_given_word_for_word_what_a_real_slot_gives_it(tmp_path, monkeypatch, capsys) -> None:
    model = dr.Model({r: {1: [ns.offer()], 2: [ns.RECITED]} for r in (1, 2, 3)})
    monkeypatch.setattr(direct_model, "for_workspace", lambda *_a, **_k: (model, direct_model.route(True, [])))
    assert ns._run(tmp_path / "slot", ns.Seat(), ns.Readers({})) == "delivered"
    to = tmp_path / "trial"
    assert _run(capsys, "give", "--saved", _saved(tmp_path), "--to", to) == {"documents": 2, "batches": 1}
    assert len(model.calls) == 3
    for r, asked in enumerate((asked for _key, asked in model.calls), start=1):
        folder = to / f"read-{r}" / "batch-1"
        assert (folder / "system.txt").read_text() == asked["system"]
        said = "\n\n".join(b["text"] for b in asked["messages"][0]["content"])
        assert (folder / "message.txt").read_text() == said


def test_answers_are_decided_by_the_seats_code_and_scored_printing_no_document(tmp_path, capsys) -> None:
    saved, to = _saved(tmp_path), tmp_path / "trial"
    nc.give(saved, to)
    _answer(to, {r: {1: [ns.offer()], 2: [ns.RECITED]} for r in (1, 2, 3)})
    right = tmp_path / "right.json"
    offer = {"side": "theirs", "kind": "offer", "amount": 15000, "date": "2026-10-05"}
    right.write_text(json.dumps({"documents": [{"file_id": "f-offer", "events": [offer]}, {"file_id": "f-lien"},
                                               {"file_id": "f-gone"}]}))  # fmt: skip
    got = _run(capsys, "decide", "--saved", saved, "--to", to, "--right", right)
    assert got == {
        "documents": 2, "named_nothing": 0, "outcomes": {"enter": 1, "not_an_event:between_others": 1},
        "score": {"right": 1, "wrong": 0, "missed": 0, "left_alone": 1, "not_given": 1},
    }  # fmt: skip
    # The score can fail: another figure is one missed and one wrong; an entry where none belongs is wrong.
    right.write_text(json.dumps({"documents": [{"file_id": "f-offer", "events": [{**offer, "amount": 18000}]}]}))
    assert _run(capsys, "decide", "--saved", saved, "--to", to, "--right", right)["score"] == {
        "right": 0, "wrong": 1, "missed": 1, "left_alone": 0, "not_given": 0}  # fmt: skip
    right.write_text(json.dumps({"documents": [{"file_id": "f-offer", "events": []}]}))
    assert _run(capsys, "decide", "--saved", saved, "--to", to, "--right", right)["score"]["wrong"] == 1


def test_a_missing_answer_stops_with_its_code(tmp_path) -> None:
    saved, to = _saved(tmp_path), tmp_path / "trial"
    nc.give(saved, to)
    with pytest.raises(SystemExit, match="answer_missing: read 1, batch 1"):
        nc.main(["decide", "--saved", str(saved), "--to", str(to)])


def test_a_saved_runs_kept_documents_are_collected_and_given_as_they_were(tmp_path, monkeypatch, capsys) -> None:
    """A run's plan leaves the workspace at its end; its numbered documents stay with its state."""
    monkeypatch.setattr(direct_model, "for_workspace", lambda *_a, **_k: (None, direct_model.route(False, [])))
    chain = f"Pat | Lawyer wrote.\n\nFrom: Ann Adjuster <ann.adjuster@samplemutual.example>\nSent: Monday, October 5, 2026 3:12 PM\nTo: Pat Lawyer <pat@firmlaw.example>\nSubject: Claim EX-0001\n\n{ns.OFFER_15}\n"
    plan = {**ns.PLAN, "documents": [ns.PLAN["documents"][0], {**ns.PLAN["documents"][1], "text": chain}]}
    readers = ns.Readers({r: {} for r in (1, 2, 3)})
    assert ns._run(tmp_path / "home", ns.Seat(plan), readers) == "delivered"
    (state,) = {p.parent for p in (tmp_path / "home").rglob("state.db")}
    matters = tmp_path / "matters.json"
    matters.write_text(json.dumps({"firm": plan["firm"], "matters": plan["matters"]}))
    saved, to = tmp_path / "saved.json", tmp_path / "trial"
    assert _run(capsys, "collect", "--state", state, "--matters", matters, "--to", saved) == {"documents": 2, "runs": 1}
    nc.give(saved, to)
    message = (to / "read-1" / "batch-1" / "message.txt").read_text()
    for name in ("doc-1.txt", "doc-2.txt"):
        assert readers.seen[0][name] in message
    _answer(to, {r: {1: [ns.offer()], 2: [ns.offer(message=1)]} for r in (1, 2, 3)})
    got = _run(capsys, "decide", "--saved", saved, "--to", to)
    assert got["outcomes"] == {"already_present": 1, "enter": 1}  # one event in two files: one row


def test_a_document_kept_in_parts_is_collected_without_the_email_each_part_repeats(tmp_path, monkeypatch) -> None:
    from jobs.negotiation import messages as msgs
    from packs.law_ca.negotiation import job

    monkeypatch.setattr(direct_model, "for_workspace", lambda *_a, **_k: (None, direct_model.route(False, [])))
    monkeypatch.setattr(job, "BATCH_CHARS", 4000)
    first = ns.PLAN["documents"][0]
    long = "\n\n".join(f"[ATTACHMENT] Page {n}.pdf\n" + "Nothing is offered here.\n" * 110 for n in range(3))
    text = first["text"] + "\n\n" + long
    plan = {**ns.PLAN, "documents": [{**first, "text": text}]}
    readers = ns.Readers({r: {} for r in (1, 2, 3)})
    assert ns._run(tmp_path / "home", ns.Seat(plan), readers) == "delivered"
    (state,) = {p.parent for p in (tmp_path / "home").rglob("state.db")}
    matters, saved = tmp_path / "matters.json", tmp_path / "saved.json"
    matters.write_text(json.dumps({"firm": plan["firm"], "matters": plan["matters"]}))
    nc.collect([state], matters, saved)
    (kept,) = json.loads(saved.read_text())["documents"]
    assert kept["text"].count("=== MESSAGE 0 |") == 1
    assert msgs.render(nc._messages(kept)) == msgs.render(msgs.split(text, first["ext"]))
