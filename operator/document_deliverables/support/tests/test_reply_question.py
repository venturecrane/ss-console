"""A reply that delivers work asks nothing (reply_question.py, 2026-12-23): the checking agent reads the lead's reply
for every sentence that asks the person for something, and a reply it names is refused before anything is filed or
sent; a reply with no clean read of its exact text is never staged. At $0: the reader is a stub (check_support), as
the checking agent's own tests use. Every name, file, matter and sentence here is invented.
"""

from __future__ import annotations

import functools
import json
import os
import time
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import check_agent, check_bound, handover_from_worker, handover_job, handover_staged
from document_deliverables.support import lead_says
from document_deliverables.support import reply_question, result_check, verify_wait
from document_deliverables.support.check_questions import Unit
from document_deliverables.support.tests import test_result_check as rc
from document_deliverables.support.tests.check_support import Confirm, Model, home_of, run, world

assert world  # the fixture, used by name below

#: The stub's own reading of an ask, for the sentences these tests write: the reader is a model; this stands in.
ASKING = ("confirm", "should be requested", "let us know", "?", "\uff1f")


def reader(unit: Unit, _round: int) -> dict[str, Any]:
    """The stub reader: on the reply's unit, every numbered sentence that asks (by :data:`ASKING`); elsewhere none."""
    if not unit.key.startswith("reply:"):
        return {"findings": [], "asks": []}
    lines = [line.partition("] ")[::2] for line in unit.text.splitlines()]
    return {"findings": [{"n": int(n[1:])} for n, s in lines if any(a in s.lower() for a in ASKING)]}


DELIVERED = (
    "We filed the draft discovery responses as Responses to Requests.docx in the Discovery folder.\n\n"
    "Points for you before filing:\n"
    "- The verification is signed by the client on the date the file shows.\n"
    "- Please confirm both dates of service with the client.\n"
    "- The imaging report should be requested from the clinic."
)
CLEAN = (
    "We filed the draft discovery responses as Responses to Requests.docx in the Discovery folder.\n\n"
    "The draft gives both dates of service as the records on file print them. The imaging report is not on file, "
    "so response 4 says it is being gathered. We took the signer to be the attorney on the case; a reply saying "
    "otherwise gets it changed."
)


def _unread(home: Path, row: dict[str, Any], result: dict[str, Any], noted: Any = ()) -> list[dict[str, Any]]:
    refusals, notes = reply_question.unread(home, row, result, noted)
    assert not notes
    return refusals


def _result(message: str, **more: Any) -> dict[str, Any]:
    return {"form": "new_document", "message": message, **more}


def _home(tmp_path: Path) -> Path:
    return home_of(tmp_path, {"Records.pdf": ["Visit of March 3, 2025."]})


def _codes(found: list[dict[str, Any]]) -> list[str]:
    return [f["code"] for f in found]


def _quoted(home: Path) -> str:
    path = home / check_bound.QUOTES
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def test_a_reply_with_no_question_mark_that_asks_is_refused_and_each_ask_is_quoted(tmp_path, world: Confirm) -> None:
    home = _home(tmp_path)
    found, _notes, _skipped = run(home, [], Model(reader), result=_result(DELIVERED), row={"matter_id": "m-1"})
    asks = [f for f in found if f["code"] == reply_question.ASKS]
    assert len(asks) == 2  # "please confirm", "should be requested": no question mark in either
    assert "?" not in DELIVERED
    quoted = _quoted(home)
    assert "Please confirm both dates" in quoted and "should be requested" in quoted
    assert "signed by the client" not in quoted  # a statement of fact is not an ask
    for f in asks:
        assert f["say"].startswith(reply_question.ASKS_SAY) and "Line " in f["say"] and f["fixable"] is True
        assert f["say"] != lead_says.GENERIC and lead_says.said(f)["say"] == f["say"]
        assert "Please confirm" not in f["say"]  # the reply's own words are in the quote file, never in check.json


def test_a_clean_reply_passes_and_its_exact_text_is_recorded_as_read(tmp_path, world: Confirm) -> None:
    home = _home(tmp_path)
    found, _notes, _skipped = run(home, [], Model(reader), result=_result(CLEAN), row={"matter_id": "m-1"})
    assert reply_question.ASKS not in _codes(found)
    assert reply_question.read_clean(home, CLEAN)
    assert reply_question.unread(home, {"matter_id": "m-1"}, _result(CLEAN)) == ([], [])
    changed = CLEAN + "\n\nWe also filed the cover letter."
    assert _codes(_unread(home, {"matter_id": "m-1"}, _result(changed))) == [reply_question.NOT_READ]


def test_an_ask_in_a_list_item_after_the_file_list_is_found(tmp_path, world: Confirm) -> None:
    """A variation the fix was not built from: the ask is the last item of a list that follows the files named."""
    message = (
        "We filed these on the case:\n- Mediation Brief.docx in Pleadings\n- Exhibit A.pdf in Pleadings\n"
        "- Exhibit B.pdf in Pleadings\n\nThe brief follows the firm's mediation brief of last spring.\n"
        "- Let us know which mediator the parties chose before it goes out"
    )
    home = _home(tmp_path)
    found, _n, _s = run(home, [], Model(reader), result=_result(message), row={"matter_id": "m-1"})
    (ask,) = [f for f in found if f["code"] == reply_question.ASKS]
    assert ask["paragraph"] == len(reply_question.sentences(message))
    assert "which mediator" in _quoted(home)


def test_a_full_width_or_doubled_question_mark_mid_line_splits_and_is_found(tmp_path, world: Confirm) -> None:
    message = "We filed the letter as Letter.docx in Correspondence. Is the date right\uff1f The rest is done."
    said = reply_question.sentences(message)
    assert said[1].endswith("\uff1f") and said[2] == "The rest is done."
    home = _home(tmp_path)
    found, _n, _s = run(home, [], Model(reader), result=_result(message), row={"matter_id": "m-1"})
    assert [f["paragraph"] for f in found if f["code"] == reply_question.ASKS] == [2]
    assert reply_question.sentences("Done. Truly?? Yes.") == ["Done.", "Truly??", "Yes."]


ACT_LINE = "[act 7Q2X] Order the records from the invented clinic for the case? Reply yes to confirm."


def _seat_note(home: Path, act: str = ACT_LINE) -> None:
    """The row's seat note as row_tools ``thread`` lays it out, with one act waiting for a go-ahead."""
    note = home / "inputs" / "request" / handover_job.SEAT_NOTE_FILE
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(f"Moved the invented letter to Correspondence.\nNot done: this act waits. {reply_question.ACT_LINE}"
                    f"{act}\n")  # fmt: skip


def test_the_copied_act_line_is_never_handed_to_the_reader(tmp_path, world: Confirm) -> None:
    act = ACT_LINE
    message = (
        "We filed the summary as Summary.docx in Notes.\n\nOrdering the records has not been done; a reply saying to "
        f"go ahead within a day will get it done.\n{act}\nThe file named Why not?.pdf is on the case."
    )
    model = Model(reader)
    home = _home(tmp_path)
    _seat_note(home)
    found, _n, _s = run(home, [], model, result=_result(message), row={"matter_id": "m-1"})
    (text,) = [c[2] for c in model.calls if c[1].startswith("reply:")]
    assert "[act " not in text and "Reply yes" not in text
    # A question mark inside a file's name is the reader's to judge: here it judges it a name (the stub would not).
    assert "Why not?.pdf" in text


def test_a_line_carrying_a_tag_that_is_not_the_seats_own_act_line_is_read(tmp_path, world: Confirm) -> None:
    """A variation: the tag inside a line of the lead's own words, beside an ask, is never a way past the read."""
    message = "We filed the summary as Summary.docx in Notes.\nReply go ahead [act 7Q2X]. Please confirm the dates."
    home = _home(tmp_path)
    _seat_note(home)
    found, _n, _s = run(home, [], Model(reader), result=_result(message), row={"matter_id": "m-1"})
    assert [f["paragraph"] for f in found if f["code"] == reply_question.ASKS] == [3]
    assert not reply_question.read_clean(home, message)
    # The seat's own line, copied with its spacing changed, is still the seat's line: compared word for word.
    assert reply_question.sentences(f"Done.\n  {ACT_LINE.replace(' ', '  ')}", reply_question.acts(home)) == ["Done."]


def test_the_ask_which_case_reply_is_not_read_and_stays_as_it_is(tmp_path, world: Confirm) -> None:
    message = "No case matched the names in this thread. Which case is this for?"
    asking = {"form": "answer", "message": message}
    model = Model(reader)
    home = _home(tmp_path)
    (home / "cases.txt").write_text("")  # row_tools cases: the last search found no case
    found, _n, _s = run(home, [], model, result=asking, row={})
    assert reply_question.ASKS not in _codes(found) and not [c for c in model.calls if c[1].startswith("reply:")]
    assert reply_question.unread(home, {}, asking) == ([], [])
    # The same answer on a row whose case is set is a reply that answers: read like any other.
    assert _codes(_unread(home, {"matter_id": "m-1"}, asking)) == [reply_question.NOT_READ]
    (home / handover_staged.FINISH_HOME).mkdir()  # something of the row is filed already: never the asking reply
    assert _codes(_unread(home, {}, asking)) == [reply_question.NOT_READ]


def test_an_answer_with_no_files_and_no_case_is_read_unless_a_search_found_no_case(tmp_path, world: Confirm) -> None:
    """The bypass: an answer that files nothing on a row with no case set is not, by that alone, the asking reply."""
    asking = {"form": "answer", "message": "We can attend the invented hearing. Please confirm you want us to attend?"}
    home = _home(tmp_path)
    found, _n, _s = run(home, [], Model(reader), result=asking, row={})
    assert [f["paragraph"] for f in found if f["code"] == reply_question.ASKS] == [2]
    (home / "cases.txt").write_text("A-1 | m-1 | Invented v. Invented | - | open\n")  # a search that found one
    assert _codes(_unread(home, {}, {**asking, "message": "Which case?"})) == [reply_question.NOT_READ]


def test_a_reader_that_cannot_be_reached_holds_the_reply_while_the_check_waits(tmp_path, world: Confirm) -> None:
    home = _home(tmp_path)
    found, notes, _s = run(home, [], Model(down=True), result=_result(CLEAN), row={"matter_id": "m-1"})
    assert reply_question.ASKS not in _codes(found)
    (refused,) = _unread(home, {"matter_id": "m-1"}, _result(CLEAN), notes)
    assert refused["fixable"] is False and refused["say"] == reply_question.NOT_READ_SAY
    assert refused["code"] in handover_from_worker.UNREAD  # held and tried again next tick, the lead not sent back


def test_the_reply_is_not_read_where_the_checking_agent_is_off(tmp_path, monkeypatch) -> None:
    from document_deliverables.support import check_questions

    monkeypatch.setattr(check_questions, "mode", lambda *a, **k: check_questions.READERS)
    assert reply_question.unread(_home(tmp_path), {"matter_id": "m-1"}, _result(DELIVERED)) == ([], [])


# -- through the stage: refused before anything is filed or sent --------------------------------------------------


@pytest.fixture
def staged(monkeypatch: pytest.MonkeyPatch, world: Confirm) -> Model:
    model = Model(reader, catches=True)  # about the reply: the facts reader catches its planted errors
    monkeypatch.setattr(check_agent, "check", functools.partial(check_agent.check, call=model))
    return model


def _staged_home(tmp_path: Path) -> Path:
    home = rc._home(tmp_path)
    (home / "cap_usd").write_text("50")  # the row's cap: the check's reads are paid inside it
    return home


def test_a_delivering_reply_that_asks_is_refused_at_staging_and_nothing_is_filed(tmp_path, monkeypatch, staged) -> None:
    home = _staged_home(tmp_path)
    result = rc._new(tmp_path, rc._brief(*rc.GOOD_TEXT), rc.CLAIMS, message=DELIVERED.replace("Responses to Requests",
                                                                                              "Its Own Name"))  # fmt: skip
    end, seat = rc._stage(tmp_path, home, rc._row(), result, monkeypatch)
    rc._refused(end, seat, home)  # nothing held, nothing filed, nothing sent
    assert reply_question.ASKS in rc._codes(home)


def test_a_clean_delivering_reply_stages(tmp_path, monkeypatch, staged) -> None:
    home = _staged_home(tmp_path)
    message = CLEAN.replace("Responses to Requests", "Its Own Name")
    result = rc._new(tmp_path, rc._brief(*rc.GOOD_TEXT), rc.CLAIMS, message=message)
    end, _seat = rc._stage(tmp_path, home, rc._row(), result, monkeypatch)
    assert end == handover_staged.ENDING, rc._check(home)
    assert [c for c in staged.calls if c[1].startswith("reply:")]


def _reader(monkeypatch: pytest.MonkeyPatch, model: Any) -> None:
    monkeypatch.setattr(check_agent, "check", functools.partial(check_agent.check, call=model))


def _clean_result(tmp_path: Path) -> dict[str, Any]:
    message = CLEAN.replace("Responses to Requests", "Its Own Name")
    return rc._new(tmp_path, rc._brief(*rc.GOOD_TEXT), rc.CLAIMS, message=message)


def _bound_passes(home: Path) -> None:
    """The facts' own wait (verify_wait ``WAIT_S``) passed since the first check that could not read."""
    old = time.time() - verify_wait.WAIT_S - 60
    os.utime(home / verify_wait.MARK, (old, old))


def _filed_unread(end: str, home: Path, why: str) -> None:
    assert end == handover_staged.ENDING, rc._check(home)
    notes = [n for n in rc._check(home)["notes"] if n["code"] == reply_question.UNREAD]
    assert [n["was"] for n in notes] == [why]  # in check.json beside the facts' own note: the triage reads it there
    record = reply_question.record(home)
    assert list(record["unread"].values()) == [why] and record["read"] == {}


def test_an_unread_reply_holds_the_stage_and_does_not_send_the_lead_back(tmp_path, monkeypatch, world) -> None:
    _reader(monkeypatch, Model(down=True))
    home = _staged_home(tmp_path)
    end, seat = rc._stage(tmp_path, home, rc._row(), _clean_result(tmp_path), monkeypatch)
    assert end == handover_from_worker.VERIFY_UNAVAILABLE
    assert not {"file", "file_version", "handover_deliver", "handover_stage"} & set(seat.ops)
    assert rc._codes(home) <= set(handover_from_worker.UNREAD)  # the facts and the reply wait together


def test_a_reader_down_past_the_facts_own_bound_files_and_sends_the_reply_unread(tmp_path, monkeypatch, world) -> None:
    _reader(monkeypatch, Model(down=True))
    home = _staged_home(tmp_path)
    end, _seat = rc._stage(tmp_path, home, rc._row(), _clean_result(tmp_path), monkeypatch)
    assert end == handover_from_worker.VERIFY_UNAVAILABLE  # waits as the facts do, tried again each tick
    _bound_passes(home)
    end, seat = rc._stage(tmp_path, home, rc._row(), _clean_result(tmp_path), monkeypatch)
    _filed_unread(end, home, "verify_unreached")
    assert "handover_stage" in seat.ops


def test_a_reader_that_will_not_answer_by_waiting_files_the_reply_unread_at_once(tmp_path, monkeypatch, world) -> None:
    _reader(monkeypatch, Model(down="for good"))
    home = _staged_home(tmp_path)
    end, _seat = rc._stage(tmp_path, home, rc._row(), _clean_result(tmp_path), monkeypatch)
    _filed_unread(end, home, "verify_unreached")


def test_a_spent_cap_files_and_sends_the_reply_unread_at_once(tmp_path, monkeypatch, staged) -> None:
    home = rc._home(tmp_path)  # no room left in the row's cap: no read is paid
    end, _seat = rc._stage(tmp_path, home, rc._row(), _clean_result(tmp_path), monkeypatch)
    _filed_unread(end, home, "spend_cap")
    assert not [c for c in staged.calls if c[1].startswith("reply:")]
    assert not (home / verify_wait.MARK).exists()  # never a wait


def test_a_reply_the_reader_finds_asking_is_never_filed_by_the_bound(tmp_path, monkeypatch, world) -> None:
    _reader(monkeypatch, Model(down=True))
    home = _staged_home(tmp_path)
    asking = rc._new(tmp_path, rc._brief(*rc.GOOD_TEXT), rc.CLAIMS,
                     message=DELIVERED.replace("Responses to Requests", "Its Own Name"))  # fmt: skip
    end, _seat = rc._stage(tmp_path, home, rc._row(), asking, monkeypatch)
    assert end == handover_from_worker.VERIFY_UNAVAILABLE
    _bound_passes(home)
    _reader(monkeypatch, Model(reader))
    for _ in range(3):
        end, seat = rc._stage(tmp_path, home, rc._row(), asking, monkeypatch)
        rc._refused(end, seat, home)
        assert rc._codes(home) & {reply_question.ASKS, reply_question.BOUND}  # refused, at the bound SMD's
        _bound_passes(home) if (home / verify_wait.MARK).exists() else None


def test_a_reply_restaged_after_a_new_email_is_read_and_one_that_asks_is_not_kept(tmp_path, staged) -> None:
    home = _home(tmp_path)
    finish = home / handover_staged.FINISH_HOME
    finish.mkdir()
    (finish / "awaiting-message").write_text("1\n")
    from document_deliverables.support.finish_from import FINISH_FILED

    (finish / FINISH_FILED).write_text(json.dumps({"x": {"name": "Responses to Requests.docx"}}))
    end = handover_from_worker.restage_message(home, {"form": "new_document", "message": DELIVERED})
    assert end == reply_question.ASKS
    assert not (home / "message.json").exists()  # nothing kept for the finish to send
    assert "Please confirm" in _quoted(home)
    assert handover_from_worker.restage_message(home, {"form": "new_document", "message": CLEAN}) == (
        handover_staged.ENDING
    )


def test_the_say_for_a_restaged_reply_is_printed_by_the_module(capsys) -> None:
    assert reply_question.main(["say"]) == 0
    assert capsys.readouterr().out.strip() == reply_question.ASKS_SAY


def test_result_check_refuses_before_staging_when_the_reply_was_never_read(tmp_path, monkeypatch, world) -> None:
    """The guard alone: a check whose read was skipped (another check of the row held the lock) does not pass the
    reply."""
    monkeypatch.setattr(check_agent, "check", lambda *a, **k: ([], [], []))
    home = rc._home(tmp_path)
    message = CLEAN.replace("Responses to Requests", "Its Own Name")
    done = result_check.run(home, rc._row(), rc._new(tmp_path, rc._brief(*rc.GOOD_TEXT), rc.CLAIMS, message=message))
    assert done.ok is False and _codes(done.findings) == [reply_question.NOT_READ]


# -- what must pass the read: the reader's own instruction draws the line ------------------------------------------

#: Words a reader with no instruction would take for an ask: both sentences below carry one.
LOOKS_ASKING = ("reply", "go ahead")


def contract(unit: Unit, question: Any, **_k: Any) -> str:
    """A stub reader held to the instruction it is given (``question.brief``): a sentence that looks like an ask
    passes only where the brief itself names its kind as a statement of fact, never by a list in this test."""
    exempt = {
        "it changed": "what was assumed and that a reply saying otherwise gets it changed",
        "it done": "has not been done and a reply saying to go ahead gets it done",
    }
    brief = " ".join(question.brief.split())
    out = []
    for line in unit.text.splitlines():
        n, _, sentence = line.partition("] ")
        if any(w in sentence.lower() for w in LOOKS_ASKING) and not any(
            end in sentence and words in brief for end, words in exempt.items()
        ):
            out.append({"n": int(n[1:])})
    return json.dumps({"findings": out})


@pytest.mark.parametrize(
    "sentence",
    [
        "We took the signer to be the attorney on the case; a reply saying otherwise gets it changed.",
        "Not done: ordering the records from the clinic has not been done, and a reply saying to go ahead within a "
        "day will get it done.",
    ],
)
def test_a_stated_assumption_and_the_not_done_go_ahead_pass_the_read(tmp_path, world: Confirm, sentence: str) -> None:
    message = f"We filed the summary as Summary.docx in Notes.\n\n{sentence}"
    home = _home(tmp_path)
    found, _n, _s = run(home, [], contract, result=_result(message), row={"matter_id": "m-1"})
    assert reply_question.ASKS not in _codes(found)
    assert reply_question.read_clean(home, message)
    # The same stub flags the sentence when the reader's instruction does not name its kind: the line is the brief's.
    asked = message.replace("gets it changed", "can change that").replace("will get it done", "will start that")
    found, _n, _s = run(_home(tmp_path / "b"), [], contract, result=_result(asked), row={"matter_id": "m-1"})
    assert reply_question.ASKS in _codes(found)


def test_an_ask_found_again_and_again_is_refused_every_time_never_standing_as_a_note(tmp_path, world) -> None:
    """The facts' bound lets a refusal stand as a note after two send-backs; an ask never stands, so it never goes
    out. The lead's way past it is always to restate the sentence."""
    home = _home(tmp_path)
    for n in range(4):
        message = DELIVERED + f"\n\nWe also filed the cover letter, version {n + 1}."
        found, notes, _s = run(home, [], Model(reader), result=_result(message), row={"matter_id": "m-1"})
        code = reply_question.ASKS if n < 2 else reply_question.BOUND  # past the bound: SMD's, never sent
        assert _codes(found) == [code, code], n
        assert all(f["fixable"] is (n < 2) for f in found)
        assert not [x for x in notes if x.get("was") in (reply_question.ASKS, reply_question.BOUND)]


def test_a_suggestion_or_recommendation_is_an_ask_by_the_readers_instruction(tmp_path, world: Confirm) -> None:
    """Today's miss in other words: a sentence whose point is that the person should act, worded as a suggestion."""
    for n, sentence in enumerate(["The attorney may wish to request the imaging report from the invented clinic.",
                                  "We recommend obtaining the invented billing ledger before mediation."]):  # fmt: skip
        message = f"We filed the summary as Summary.docx in Notes.\n\n{sentence}"
        home = _home(tmp_path / str(n))
        found, _n, _s = run(home, [], suggests, result=_result(message), row={"matter_id": "m-1"})
        assert [f["paragraph"] for f in found if f["code"] == reply_question.ASKS] == [2], sentence


def suggests(unit: Unit, question: Any, **_k: Any) -> str:
    """A stub reader held to its instruction: a suggestion is an ask only where the brief names suggestions and
    recommendations as ways an ask is worded; never by a list of phrases in this test alone."""
    brief = " ".join(question.brief.split())
    named = "a suggestion or a recommendation" in brief and "obtain" in brief
    out = []
    for line in unit.text.splitlines():
        n, _, sentence = line.partition("] ")
        if named and any(w in sentence for w in ("may wish to", "recommend")):
            out.append({"n": int(n[1:])})
    return json.dumps({"findings": out})


# -- a text read as asking never goes out, by any path; the disagreement is bounded --------------------------------


def _asking_result(tmp_path: Path, text: str = rc.GOOD_TEXT[0]) -> dict[str, Any]:
    message = DELIVERED.replace("Responses to Requests", "Its Own Name")
    return rc._new(tmp_path, rc._brief(text, *rc.GOOD_TEXT[1:]), rc.CLAIMS, message=message)


def test_a_reply_read_as_asking_is_refused_when_the_next_check_has_no_money(tmp_path, monkeypatch, world) -> None:
    _reader(monkeypatch, Model(reader))
    home = _staged_home(tmp_path)
    end, seat = rc._stage(tmp_path, home, rc._row(), _asking_result(tmp_path), monkeypatch)
    rc._refused(end, seat, home)
    assert not reply_question.read_clean(home, DELIVERED.replace("Responses to Requests", "Its Own Name"))
    (home / "cap_usd").unlink()  # the row's cap is spent
    model = Model(reader)
    _reader(monkeypatch, model)
    for cause in ("spend_cap", "for good"):  # no money; then the reader down past any wait
        if cause == "for good":
            _reader(monkeypatch, Model(down="for good"))
            (home / "cap_usd").write_text("50")
        end, seat = rc._stage(tmp_path, home, rc._row(), _asking_result(tmp_path, rc.GOOD_TEXT[0] + " Again."),
                              monkeypatch)  # fmt: skip  # the lead changed the document, not the reply
        rc._refused(end, seat, home)
        assert rc._codes(home) & {reply_question.ASKS, reply_question.BOUND}, cause
        assert not [n for n in rc._check(home)["notes"] if n["code"] == reply_question.UNREAD], cause
        assert "Please confirm both dates" in _quoted(home), cause
        rec = reply_question.record(home)
        assert list(rec["read"].values()) == [[4, 5]] and rec["unread"] == {}, cause  # never overwritten
    assert not [c for c in model.calls if c[1].startswith("reply:")]


def test_a_reply_still_asking_past_the_bound_is_smds_and_never_filed(tmp_path, monkeypatch, world) -> None:
    _reader(monkeypatch, Model(reader))
    home = _staged_home(tmp_path)
    for n in range(3):
        message = DELIVERED.replace("Responses to Requests", "Its Own Name") + f"\n\nVersion {n + 1} of the cover."
        result = rc._new(tmp_path, rc._brief(*rc.GOOD_TEXT), rc.CLAIMS, message=message)
        end, seat = rc._stage(tmp_path, home, rc._row(), result, monkeypatch)
        rc._refused(end, seat, home)
    bound = [f for f in rc._check(home)["findings"] if f["code"] == reply_question.BOUND]
    assert len(bound) == 2 and all(f["fixable"] is False for f in bound)  # the monitor takes it to SMD (ops-monitor)
    assert "Please confirm both dates" in _quoted(home)


def test_the_replys_estimate_holds_no_confirming_picture_read_it_never_makes(tmp_path) -> None:
    from types import SimpleNamespace

    from packs.law_ca.documents import models as model_table
    from document_deliverables.support import check_spend
    from document_deliverables.support.check_questions import Ctx

    ctx = Ctx(_home(tmp_path), {"matter_id": "m-1"}, _result(CLEAN), [], None, {}, {})
    (unit,) = reply_question.whole(ctx)
    run = SimpleNamespace(q=reply_question.QUESTION, model=model_table.of(reply_question.MODEL_KEY), prefix="",
                          cache=SimpleNamespace(get=lambda _k: None))  # fmt: skip
    (first,) = check_spend.first_costs(run, [unit])
    assert first > 0 and check_spend.projected(run, [unit]) == [2 * first]  # asked twice at most, nothing else


@pytest.mark.parametrize("change", [" ", "\n\nAlso, please confirm the hearing date."])
@pytest.mark.parametrize("cause", ["spend_cap", "for good"])
def test_once_a_reply_asked_no_reply_of_the_row_goes_out_unread(tmp_path, monkeypatch, world, change, cause) -> None:
    """A trailing space, or a reworded ask: a new text, never read, on a row whose reply asked before."""
    _reader(monkeypatch, Model(reader))
    home = _staged_home(tmp_path)
    end, seat = rc._stage(tmp_path, home, rc._row(), _asking_result(tmp_path), monkeypatch)
    rc._refused(end, seat, home)
    if cause == "spend_cap":
        (home / "cap_usd").unlink()
    else:
        _reader(monkeypatch, Model(down="for good"))
    message = DELIVERED.replace("Responses to Requests", "Its Own Name") + change
    result = rc._new(tmp_path, rc._brief(rc.GOOD_TEXT[0] + " Again.", *rc.GOOD_TEXT[1:]), rc.CLAIMS, message=message)
    end, seat = rc._stage(tmp_path, home, rc._row(), result, monkeypatch)
    rc._refused(end, seat, home)  # nothing filed, nothing sent
    # Never read now: SMD's (ops-monitor unfixable). Read now (the same sentences answer from the cache): asking.
    assert rc._codes(home) & {reply_question.CLOSED, reply_question.ASKS, reply_question.BOUND}, rc._codes(home)
    if change.strip():  # a new ask: its sentences are new, so it is never read from the cache
        assert rc._codes(home) == {reply_question.CLOSED}
    assert not [n for n in rc._check(home)["notes"] if n["code"] == reply_question.UNREAD]


def test_the_same_asking_text_ended_again_and_again_reaches_the_bound(tmp_path, monkeypatch, world) -> None:
    _reader(monkeypatch, Model(reader))
    home = _staged_home(tmp_path)
    codes = []
    for _ in range(3):
        end, seat = rc._stage(tmp_path, home, rc._row(), _asking_result(tmp_path), monkeypatch)
        rc._refused(end, seat, home)
        codes.append(sorted(rc._codes(home)))
    assert codes == [[reply_question.ASKS]] * 2 + [[reply_question.BOUND]]
    assert reply_question.record(home)["sent"] == 3


def test_saying_whose_decision_something_is_passes_the_read(tmp_path, world: Confirm) -> None:
    message = (
        "We filed the brief as Brief.docx in Pleadings.\n\nThis is the attorney's decision; the draft takes position A."
    )
    home = _home(tmp_path)
    found, _n, _s = run(home, [], decides, result=_result(message), row={"matter_id": "m-1"})
    assert reply_question.ASKS not in _codes(found) and reply_question.read_clean(home, message)
    asked = message.replace("This is the attorney's decision", "Please decide and tell us")
    found, _n, _s = run(_home(tmp_path / "b"), [], decides, result=_result(asked), row={"matter_id": "m-1"})
    assert reply_question.ASKS in _codes(found)


def decides(unit: Unit, question: Any, **_k: Any) -> str:
    """A stub reader held to its instruction: a sentence about a decision passes only where the brief names whose
    decision something is as a fact and asking them to decide and tell us as an ask."""
    brief = " ".join(question.brief.split())
    fact = "whose decision something is" in brief and "saying that something is theirs to decide is not" in brief
    out = []
    for line in unit.text.splitlines():
        n, _, sentence = line.partition("] ")
        if "decide" in sentence or ("decision" in sentence and not fact):
            out.append({"n": int(n[1:])})
    return json.dumps({"findings": out})
