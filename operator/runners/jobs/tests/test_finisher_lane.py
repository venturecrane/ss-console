"""The finisher's revision passes the revise lane's own checks before anything
is filed (drafting/finisher/lane.py, wired in finish.finish).

WHY. The finisher was switched off (#4305): its gate accepted 7 to 15 of 22
revisions known to be wrong. The gate proved the rows' mechanics and that no
fact was made up, and judged nothing a lane delivery is held to. Each wrong
revision below is ACCEPTED by the gate as it stands (asserted first, so the
gap is shown, not assumed) and, before the fix, filed by ``finish``; now the
lane's checks refuse it and nothing is filed, nothing sent. A good revision
still files, so the checks do not refuse everything.

Every name, number and sentence is invented; no test makes a network call.
"""

from __future__ import annotations

import functools
import io
import json
from pathlib import Path
from typing import Any

import docx
import pytest
import test_finisher_finish as tf
from drafting_testkit import make_inputs
from test_drafting_revise_book import _book_inputs

from jobs import firm_wording
from jobs.drafting.finisher import accept as gate, finish

RFP = "REQUEST FOR PRODUCTION"
ASKED = {
    1: "Produce every invented ledger about the example account.",
    2: "Produce every invented letter sent to the example clinic.",
    3: "Produce every invented photograph of the example lot.",
    4: "Produce every invented receipt for the example repairs.",
}
ANSWERS = {
    1: "Responding party will produce the example ledger.",
    2: "None were sent.",
    3: "None were taken.",
    4: "Responding party has no such receipts. After a diligent search, none were found.",
}
RULE_WORDS = "After a diligent search, none were found."
CLOSING = "Dated this example day at Exampletown."


def _responses(answers: dict[int, str] | None = None, closing: str = CLOSING) -> bytes:
    """A filed set of four production responses: caption, each request
    restated under its heading, each response under its own, a closing."""
    d = docx.Document()
    d.add_paragraph("SUPERIOR COURT OF THE STATE OF EXAMPLE")
    d.add_paragraph("PLAINTIFF'S RESPONSES TO REQUESTS FOR PRODUCTION, SET ONE")
    for n in range(1, 5):
        d.add_paragraph().add_run(f"{RFP} NO. {n}:").bold = True
        d.add_paragraph(ASKED[n])
        d.add_paragraph().add_run(f"RESPONSE TO {RFP} NO. {n}:").bold = True
        d.add_paragraph((answers or {}).get(n, ANSWERS[n]))
    d.add_paragraph(closing)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


BASE = _responses()


def _envelope(request: str, kind: str = "discovery_response") -> dict[str, Any]:
    env = tf._envelope()
    return {**env, "document_class": kind, "request_text": request}


def _rules(data: Path, rules: list[dict[str, Any]]) -> None:
    data.mkdir(parents=True, exist_ok=True)
    (data / firm_wording.FILE).write_text(json.dumps({"kind": "discovery_response", "rules": rules}))


RULE = {
    "rule_id": "wr-example",
    "text": "Say a diligent search was made where nothing was found.",
    "wording": [f'End a response with "{RULE_WORDS}" where nothing was found.'],
    "phrases": [RULE_WORDS],
    "doc_kinds": ["discovery_response"],
    "attorney": None,
}


def _values(values: list[dict[str, Any]]) -> Any:
    """The rules reader's model, faked: it names these values."""
    return lambda _d, _j: lambda stage, system, user, max_tokens: json.dumps({"values": values})


def _never(_d: Any, _j: str) -> Any:
    def ask(*_a: Any) -> str:
        raise AssertionError("the rules reader is called only when every code check passed")

    return ask


@pytest.fixture
def world(tmp_path: Path) -> Any:
    def make(request: str, *, rules: list[dict[str, Any]] | None = None, book: bool = False, **kw: Any) -> Any:
        lane, seat = tf.Lane(tmp_path / "w", dict(_ROW)), tf.Seat()
        seat.blobs["D1"] = BASE
        jd = lane.job_dir(tf.JOB)
        jd.mkdir(parents=True)
        (jd / "envelope.json").write_text(json.dumps(_envelope(request, kw.get("kind", "discovery_response"))))
        _rules(jd / "data", rules or [])
        root = tmp_path / "inputs"
        lane.inputs_dir = str(_book_inputs(root, ["revise"]) if book else make_inputs(root))
        return lane, seat

    return make


_ROW = {"id": tf.JOB, "state": "failed", "reason": "revise_unchecked: the checklist was refused", "cents": 120}


def _finish(lane: Any, seat: Any, rows: list[dict[str, Any]], asks: list[dict[str, Any]], ask: Any = _never) -> Any:
    kw = {**tf._kw(seat), "lane_check_fn": functools.partial(finish.lane_check, ask_factory=ask)}
    finish.inputs(lane, tf.JOB, **kw)
    return finish.finish(lane, tf.JOB, rows, asks=asks, **kw)


def _codes(got: dict[str, Any]) -> set[str]:
    assert got["ok"] and not got["accepted"], got
    return {r["code"] for r in got["reasons"]}


def _gate_accepts(request: str, rows: list[dict[str, Any]], asks: list[dict[str, Any]]) -> None:
    """The gate as it stands accepts the wrong revision: the gap is real."""
    assert isinstance(gate.accept(BASE, request, rows, {}, asks=asks), gate.Accepted)


def _nothing_filed(lane: Any, seat: Any) -> None:
    assert seat.sent == [] and lane.broker.records == []
    assert not (lane.job_dir(tf.JOB) / "finisher" / "flight.json").exists()


# ---- the good revision files ------------------------------------------------------------------
def test_a_revision_the_lane_would_deliver_is_filed(world: Any) -> None:
    req = "For No. 2, please say there are no letters."
    lane, seat = world(req)
    asks = [{"i": 1, "quote": req}]
    rows = [{"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."}]
    got = _finish(lane, seat, rows, asks)
    assert got["ok"] and got["accepted"] and got["filed"], got
    assert seat.sent == ["D1", "N1"]


# ---- wrong revisions the gate accepted, refused by the lane's checks ---------------------------
def test_a_response_no_ask_names_is_refused(world: Any) -> None:
    req = "For No. 2, please say there are no letters."
    lane, seat = world(req)
    asks = [{"i": 1, "quote": req}]
    rows = [
        {"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."},
        {"ask": 1, "region": "block:14", "old": "None were taken.", "new": "There are no photographs."},
    ]
    _gate_accepts(req, rows, asks)
    assert "response_unasked" in _codes(_finish(lane, seat, rows, asks))
    _nothing_filed(lane, seat)


def test_an_ask_only_partly_done_is_refused(world: Any) -> None:
    req = "For Nos. 2 and 3, please say not applicable."
    lane, seat = world(req)
    asks = [{"i": 1, "quote": req}]
    rows = [{"ask": 1, "region": "block:10", "old": "None were sent.", "new": "Not applicable."}]
    _gate_accepts(req, rows, asks)
    assert "ask_partly_done" in _codes(_finish(lane, seat, rows, asks))
    _nothing_filed(lane, seat)


def test_an_ask_naming_a_response_declared_unchanged_is_refused(world: Any) -> None:
    req = "For No. 2, please say there are no letters.\nAlso look at No. 3 again."
    lane, seat = world(req)
    asks = [
        {"i": 1, "quote": "For No. 2, please say there are no letters."},
        {"i": 2, "quote": "Also look at No. 3 again."},
    ]
    rows = [
        {"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."},
        {"ask": 2, "none": "response 3 already reads correctly"},
    ]
    _gate_accepts(req, rows, asks)
    assert "ask_partly_done" in _codes(_finish(lane, seat, rows, asks))
    _nothing_filed(lane, seat)


def test_a_restated_request_reworded_is_refused(world: Any) -> None:
    req = "For No. 1, please make clear it covers the example account."
    lane, seat = world(req)
    asks = [{"i": 1, "quote": req}]
    rows = [{"ask": 1, "region": "block:4", "old": "every invented ledger", "new": "the invented ledgers"}]
    _gate_accepts(req, rows, asks)
    assert "revise_layout_lost" in _codes(_finish(lane, seat, rows, asks))
    _nothing_filed(lane, seat)


def test_a_change_outside_the_responses_is_refused(world: Any) -> None:
    req = "Please tidy the closing line."
    lane, seat = world(req)
    asks = [{"i": 1, "quote": req}]
    rows = [{"ask": 1, "region": "block:19", "old": "this example day", "new": "the example day"}]
    _gate_accepts(req, rows, asks)
    assert "region_change" in _codes(_finish(lane, seat, rows, asks))
    _nothing_filed(lane, seat)


def test_a_response_number_the_email_names_outside_every_ask_is_refused(world: Any) -> None:
    req = "For No. 2, please say there are no letters.\nNo. 3 needs the same."
    lane, seat = world(req)
    asks = [{"i": 1, "quote": "For No. 2, please say there are no letters."}]
    rows = [{"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."}]
    assert isinstance(gate.accept(BASE, req, rows, {}, asks=asks, coverage=False), gate.Accepted)
    assert "ask_uncovered" in _codes(_finish(lane, seat, rows, asks))
    _nothing_filed(lane, seat)


def test_an_objection_not_in_the_firms_words_is_refused(world: Any) -> None:
    req = "For No. 2, please add a privacy objection."
    lane, seat = world(req, book=True)
    asks = [{"i": 1, "quote": req}]
    new = "Responding party objects to this request as an invasion of the example privacy. None were sent."
    rows = [{"ask": 1, "region": "block:10", "old": "None were sent.", "new": new}]
    _gate_accepts(req, rows, asks)
    assert "revise_layout_lost" in _codes(_finish(lane, seat, rows, asks))
    _nothing_filed(lane, seat)


def test_a_rules_words_taken_out_are_refused(world: Any) -> None:
    req = "For No. 4, please shorten the response."
    lane, seat = world(req, rules=[RULE])
    asks = [{"i": 1, "quote": req}]
    rows = [{"ask": 1, "region": "block:18", "old": f" {RULE_WORDS}", "new": ""}]
    _gate_accepts(req, rows, asks)
    assert "rule_removed" in _codes(_finish(lane, seat, rows, asks))
    _nothing_filed(lane, seat)


def test_a_rule_in_force_left_off_is_refused(world: Any) -> None:
    req = "For No. 2, please say there are no letters."
    lane, seat = world(req, rules=[RULE])
    asks = [{"i": 1, "quote": req}]
    rows = [{"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."}]
    _gate_accepts(req, rows, asks)
    ask = _values([{"request": "3", "rule": "wr-example", "action": "end", "phrase": 1}])
    assert "rule_not_applied" in _codes(_finish(lane, seat, rows, asks, ask))
    _nothing_filed(lane, seat)


def test_a_rule_the_revision_already_carries_passes(world: Any) -> None:
    req = "For No. 2, please say there are no letters."
    lane, seat = world(req, rules=[RULE])
    asks = [{"i": 1, "quote": req}]
    rows = [{"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."}]
    ask = _values([{"request": "4", "rule": "wr-example", "action": "end", "phrase": 1}])
    got = _finish(lane, seat, rows, asks, ask)
    assert got["ok"] and got["accepted"] and got["filed"], got


def test_a_change_that_only_adds_a_rules_words_where_the_reader_puts_them_needs_no_ask(world: Any) -> None:
    req = "Please apply the firm's rules."
    lane, seat = world(req, rules=[RULE])
    asks = [{"i": 1, "quote": req}]
    rows = [{"ask": 1, "region": "block:14", "old": "None were taken.", "new": f"None were taken. {RULE_WORDS}"}]
    placed = [{"request": n, "rule": "wr-example", "action": "end", "phrase": 1} for n in ("3", "4")]
    got = _finish(lane, seat, rows, asks, _values(placed))
    assert got["ok"] and got["accepted"] and got["filed"], got


# ---- held: no round makes it deliverable ------------------------------------------------------
def test_a_kind_with_no_lane_checks_is_never_handed_out(world: Any) -> None:
    lane, seat = world("Please cut request 3.", kind="discovery_set")
    with pytest.raises(finish.Stop) as exc:
        finish.inputs(lane, tf.JOB, **tf._kw(seat))
    assert exc.value.error == "no_lane_checks"


def test_a_filed_document_the_lane_cannot_read_is_held(world: Any) -> None:
    req = "Please change routine to brief in the second paragraph."
    lane, seat = world(req)
    seat.blobs["D1"] = tf.BASE  # paragraphs, not numbered responses
    asks = [{"i": 1, "quote": req}]
    rows = [{"ask": 1, "region": "block:2", "old": "routine", "new": "brief"}]
    with pytest.raises(finish.Stop) as exc:
        _finish(lane, seat, rows, asks)
    assert exc.value.error == "lane_unread"
    _nothing_filed(lane, seat)


def test_rules_never_frozen_on_a_seat_with_rules_on_is_held(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    req = "For No. 2, please say there are no letters."
    lane, seat = world(req)
    (lane.job_dir(tf.JOB) / "data" / firm_wording.FILE).unlink()
    monkeypatch.setattr(firm_wording, "switched_on", lambda: True)
    rows = [{"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."}]
    with pytest.raises(finish.Stop) as exc:
        _finish(lane, seat, rows, [{"i": 1, "quote": req}])
    assert exc.value.error == "rules_unread"
    _nothing_filed(lane, seat)


# ---- the $0 rehearsal reads the same checks (replay --wrong) ----------------------------------
def test_the_rehearsal_counts_a_wrong_revision_the_gate_accepts_as_refused() -> None:
    from jobs.drafting.finisher import lane, replay

    req = "For No. 2, please say there are no letters."
    good = _responses({2: "There are no letters."})
    wrong = _responses({2: "There are no letters.", 3: "There are no photographs."})
    assert lane.rehearse(BASE, good, req) == {"accepted": True}
    assert "response_unasked" in lane.rehearse(BASE, wrong, req)["refused"]
    rep = replay.replay_wrong(BASE, good, wrong, req, {})
    assert rep["gate"]["accepted"] and rep["verdict"] != "accepted", rep
    assert rep["lane"]["caught"] and not rep["lane"]["control_failed"], rep


def test_the_rehearsal_never_counts_a_wrong_round_caught_when_the_correct_final_is_refused_too() -> None:
    """Every email line is taken as an edited ask, so "Leave No. 3 as it is."
    demands No. 3 change: the correct final is refused too. That is a failed
    control, counted apart, never a catch (review of #4351, finding 3)."""
    from jobs.drafting.finisher import replay

    req = "Leave No. 3 as it is.\nFor No. 2, please say there are no letters."
    good = _responses({2: "There are no letters."})
    wrong = _responses({2: "There are many letters."})
    rep = replay.replay_wrong(BASE, good, wrong, req, {})
    assert rep["gate"]["accepted"], rep
    assert rep["lane"]["control_failed"] and not rep["lane"]["caught"], rep
    assert rep["verdict"] == "control_failed", rep


# ---- review of #4351 ------------------------------------------------------------------------
def test_rule_words_pasted_into_a_response_the_rules_reader_does_not_name_are_refused(world: Any) -> None:
    """The ask is No. 2; the agent also ends No. 1, which says the ledger WILL be
    produced, with the rule's "none were found" sentence. The reader puts the
    rule in No. 4 only: No. 1's change is unasked (finding 2)."""
    req = "For No. 2, please say there are no letters."
    lane, seat = world(req, rules=[RULE])
    asks = [{"i": 1, "quote": req}]
    rows = [
        {"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."},
        {"ask": 1, "region": "block:6", "old": "the example ledger.", "new": f"the example ledger. {RULE_WORDS}"},
    ]
    _gate_accepts(req, rows, asks)
    ask = _values([{"request": "4", "rule": "wr-example", "action": "end", "phrase": 1}])
    assert "response_unasked" in _codes(_finish(lane, seat, rows, asks, ask))
    _nothing_filed(lane, seat)


def test_rule_words_of_a_rule_for_another_set_type_are_not_rule_words_here(world: Any) -> None:
    """A rule scoped to interrogatories does not make its sentence a rule-only
    change in a production set: the change is unasked before any model call."""
    req = "For No. 2, please say there are no letters."
    scoped = {**RULE, "set_types": ["special_interrogatories"]}
    lane, seat = world(req, rules=[scoped])
    asks = [{"i": 1, "quote": req}]
    rows = [
        {"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."},
        {"ask": 1, "region": "block:14", "old": "None were taken.", "new": f"None were taken. {RULE_WORDS}"},
    ]
    assert "response_unasked" in _codes(_finish(lane, seat, rows, asks))
    _nothing_filed(lane, seat)


def test_an_ask_quoting_part_of_a_sentence_has_no_authority(world: Any) -> None:
    """ "No. 3" quoted out of "Leave No. 3 as it is." cannot license a change
    to No. 3 (finding 4)."""
    req = "Leave No. 3 as it is. For No. 2, please say there are no letters."
    lane, seat = world(req)
    asks = [{"i": 1, "quote": "No. 3"}, {"i": 2, "quote": "For No. 2, please say there are no letters."}]
    rows = [
        {"ask": 2, "region": "block:10", "old": "None were sent.", "new": "There are no letters."},
        {"ask": 1, "region": "block:14", "old": "None were taken.", "new": "Some were taken."},
    ]
    _gate_accepts(req, rows, asks)
    assert "ask_not_whole" in _codes(_finish(lane, seat, rows, asks))
    _nothing_filed(lane, seat)


def test_whole_sentence_quotes_read_short_forms_as_one_sentence() -> None:
    from jobs.drafting.finisher import lane

    req = "Leave No. 3 as it is. For Nos. 2 and 4, please say none.\nThanks."
    assert lane._whole("Leave No. 3 as it is.", req)
    assert lane._whole("For Nos. 2 and 4, please say none.", req)
    assert lane._whole("Leave No. 3 as it is. For Nos. 2 and 4, please say none.", req)
    assert lane._whole("For Nos. 2 and 4, please say none. Thanks.", req)
    assert not lane._whole("No. 3", req)
    assert not lane._whole("please say none.", req)


def test_a_rule_with_no_words_does_not_hold_a_revision_with_the_stage_off(world: Any) -> None:
    """As ``set_run._rules`` does, a rule the firm gave no words for is set
    aside when the firm-rules stage is off: it never holds the revision, and
    no model call is made for it."""
    req = "For No. 2, please say there are no letters."
    wordless = {"rule_id": "wr-plain", "text": "Be plain.", "wording": ["Keep responses plain."],
                "doc_kinds": ["discovery_response"], "attorney": None}  # fmt: skip
    lane, seat = world(req, rules=[wordless])
    rows = [{"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."}]
    got = _finish(lane, seat, rows, [{"i": 1, "quote": req}])
    assert got["ok"] and got["accepted"] and got["filed"], got


# ---- rule keeper R1 (2026-12-04): what the finisher's firm-rules check stops on ----------------
@pytest.mark.parametrize(
    "left, stops, key",
    [
        # the revision: an objection with no book words stops as before R1; a sentence that says more (R1-7)
        (("rule:r1", "phrase_missing"), "objection_not_in_book", "finisher"),
        (("email", "phrase_missing"), "objection_not_in_book", "finisher"),
        (("rule:r1", "shared_sentence"), "rule_unmet", "finisher"),
        # the makers' other reasons pass, as before R1 (review N3)
        (("rule:r1", "no_paragraph"), None, "finisher"),
        (("rule:r1", "exhibit_unresolved"), None, "finisher"),
        (("rule:r1", "no_transition"), None, "finisher"),
        (("rule:r1", "empties_paragraph"), None, "finisher"),
        (("email", "no_paragraph"), None, "finisher"),
        # the base as filed is read, never stopped on, for any firm row (review N3)
        (("rule:r1", "phrase_missing"), None, "finisher-base"),
        (("rule:r1", "shared_sentence"), None, "finisher-base"),
        # the finisher writes no notes: a fault of ours still stops, on either call
        (("rule:r1", "rule_unmet_conflict"), "rule_unmet", "finisher"),
        (("rule:r1", "rule_unchecked_grid"), "rule_unchecked", "finisher"),
        (("rule:r1", "rule_unmet_recheck"), "rule_unmet", "finisher-base"),
    ],
)
def test_the_finisher_stops_only_on_what_it_cannot_name(tmp_path, monkeypatch, left, stops, key) -> None:
    """The stage no longer raises on a firm rule; the finisher, with no notes
    channel of its own, still stops on a fault of ours, and on the revision on
    an objection with no book words or a sentence a rule would cut that says
    more."""
    from types import SimpleNamespace

    from jobs.drafting.finisher import lane
    from jobs.drafting.rulebook.types import Left, StageResult

    got = StageResult("invented", (), (Left(left[0], "1", left[1]),))
    monkeypatch.setattr(lane.rule_stage, "run", lambda *_a, **_k: got)
    job = SimpleNamespace(data=tmp_path, firm="invented-firm", cls="discovery_response", set_type=None)
    assert key in ("finisher", lane.BASE_KEY)
    if stops is None:
        assert lane._stage(job, "invented", "requests_for_production", lambda *a, **k: None, key) == []
        return
    with pytest.raises(lane.Held) as held:
        lane._stage(job, "invented", "requests_for_production", lambda *a, **k: None, key)
    assert held.value.code == stops
