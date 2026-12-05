"""The finisher's revision passes the revise lane's own checks before anything
is filed (drafting/finisher/lane.py, wired in finish.finish).

WHY. The finisher was switched off (#4305): its gate accepted 7 to 15 of 22
revisions known to be wrong. The gate proved the rows' mechanics and that no
fact was made up, and judged nothing a lane delivery is held to. Each wrong
revision below is ACCEPTED by the gate as it stands (asserted first, so the
gap is shown, not assumed) and, before the fix, filed by ``finish``; now the
lane's checks refuse it and nothing is filed, nothing sent. A good revision
still files, so the checks do not refuse everything.

The asks are code's, read as the revise lane reads the email: its reading
model is faked (``tf.reading``: each line naming a response one change unless
a test gives the items), the lane's own check of it is real, the real
``finish.preflight`` runs at the pull, and the agent submits rows alone.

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
from jobs.drafting.finisher import accept as gate, asks as asks_mod, finish
from jobs.drafting.revise import numbers as revise_numbers

RFP = "REQUEST FOR PRODUCTION"
ASKED = {
    1: "Produce every invented ledger about the example account.",
    2: "Produce every invented letter sent to the example clinic.",
    3: "Produce every invented photograph of the example lot.",
    4: "Produce every invented receipt for the example repairs.",
    **{n: f"Produce every invented record number {n} of the example shop." for n in range(5, 9)},
}
ANSWERS = {
    1: "Responding party will produce the example ledger.",
    2: "None were sent.",
    3: "None were taken.",
    4: "Responding party has no such receipts. After a diligent search, none were found.",
    **{n: f"Responding party will produce record {n}." for n in range(5, 9)},
}
RULE_WORDS = "After a diligent search, none were found."
CLOSING = "Dated this example day at Exampletown."


def _responses(answers: dict[int, str] | None = None, closing: str = CLOSING, count: int = 4) -> bytes:
    """A filed set of ``count`` production responses: caption, each request
    restated under its heading, each response under its own, a closing."""
    d = docx.Document()
    d.add_paragraph("SUPERIOR COURT OF THE STATE OF EXAMPLE")
    d.add_paragraph("PLAINTIFF'S RESPONSES TO REQUESTS FOR PRODUCTION, SET ONE")
    for n in range(1, count + 1):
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
    def make(
        request: str,
        *,
        rules: list[dict[str, Any]] | None = None,
        book: bool = False,
        base: bytes = BASE,
        firm: dict[str, Any] | None = None,
        **kw: Any,
    ) -> Any:
        lane, seat = tf.Lane(tmp_path / "w", dict(_ROW)), tf.Seat()
        seat.blobs["D1"] = base
        jd = lane.job_dir(tf.JOB)
        jd.mkdir(parents=True)
        (jd / "envelope.json").write_text(json.dumps(_envelope(request, kw.get("kind", "discovery_response"))))
        _rules(jd / "data", rules or [])
        root = tmp_path / "inputs"
        lane.inputs_dir = str(_book_inputs(root, ["revise"]) if book else make_inputs(root, **(firm or {})))
        return lane, seat

    return make


_ROW = {"id": tf.JOB, "state": "failed", "reason": "revise_unchecked: the checklist was refused", "cents": 120}


def _kw(seat: Any, ask: Any = None, items: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """``tf._kw`` with the real preflight and the lane's real checks."""
    return {
        **tf._kw(seat),
        "read_factory": tf.reading(items),
        "preflight_fn": finish.preflight,
        "lane_check_fn": functools.partial(finish.lane_check, ask_factory=ask or _never),
    }


def _finish(lane: Any, seat: Any, rows: list[dict[str, Any]], ask: Any = None, **kw: Any) -> Any:
    finish.inputs(lane, tf.JOB, **_kw(seat, ask, **kw))
    return _again(lane, seat, rows, ask)


def _again(lane: Any, seat: Any, rows: list[dict[str, Any]], ask: Any = None) -> Any:
    """Another round on the asks already frozen."""
    return finish.finish(lane, tf.JOB, rows, **tf._fkw(seat, **{"lane_check_fn": _kw(seat, ask)["lane_check_fn"]}))


def _pull_held(lane: Any, seat: Any, **kw: Any) -> str:
    with pytest.raises(finish.Stop) as exc:
        finish.inputs(lane, tf.JOB, **_kw(seat, **kw))
    assert not (lane.job_dir(tf.JOB) / "finisher" / "inputs.json").exists()
    return exc.value.error


def _one(req: str) -> list[asks_mod.Ask]:
    nums = tuple(n for _at, _e, ns in revise_numbers.mentions(req) for n in ns)
    return [asks_mod.Ask(1, req, 1, nums)]


def _codes(got: dict[str, Any]) -> set[str]:
    assert got["ok"] and not got["accepted"], got
    return {r["code"] for r in got["reasons"]}


def _gate_accepts(request: str, rows: list[dict[str, Any]], asks: list[asks_mod.Ask]) -> None:
    """The gate as it stands accepts the wrong revision: the gap is real."""
    assert isinstance(gate.accept(BASE, request, rows, {}, asks=asks), gate.Accepted)


def _nothing_filed(lane: Any, seat: Any) -> None:
    assert seat.sent == [] and lane.broker.records == []
    assert not (lane.job_dir(tf.JOB) / "finisher" / "flight.json").exists()


# ---- the good revision files ------------------------------------------------------------------
def test_a_revision_the_lane_would_deliver_is_filed(world: Any) -> None:
    req = "For No. 2, please say there are no letters."
    lane, seat = world(req)
    rows = [{"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."}]
    got = _finish(lane, seat, rows)
    assert got["ok"] and got["accepted"] and got["filed"], got
    assert seat.sent == ["D1", "N1"]


# ---- wrong revisions the gate accepted, refused by the lane's checks ---------------------------
def test_a_response_no_ask_names_is_refused(world: Any) -> None:
    req = "For No. 2, please say there are no letters."
    lane, seat = world(req)
    asks = _one(req)
    rows = [
        {"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."},
        {"ask": 1, "region": "block:14", "old": "None were taken.", "new": "There are no photographs."},
    ]
    _gate_accepts(req, rows, asks)
    assert "response_unasked" in _codes(_finish(lane, seat, rows))
    _nothing_filed(lane, seat)


def test_an_ask_only_partly_done_is_refused(world: Any) -> None:
    req = "For Nos. 2 and 3, please say N/A."
    lane, seat = world(req)
    asks = _one(req)
    rows = [{"ask": 1, "region": "block:10", "old": "None were sent.", "new": "Not applicable."}]
    _gate_accepts(req, rows, asks)
    assert "ask_partly_done" in _codes(_finish(lane, seat, rows))
    _nothing_filed(lane, seat)


def test_an_ask_with_no_row_is_refused(world: Any) -> None:
    """No row may say an ask needs no change: an ask with no row is undone."""
    req = "For No. 2, please say there are no letters.\nLook at No. 3 again."
    lane, seat = world(req)
    rows = [{"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."}]
    assert "ask_uncovered" in _codes(_finish(lane, seat, rows))
    _nothing_filed(lane, seat)


def test_a_restated_request_reworded_is_refused(world: Any) -> None:
    req = "For No. 1, please make clear it covers the example account."
    lane, seat = world(req)
    asks = _one(req)
    rows = [{"ask": 1, "region": "block:4", "old": "every invented ledger", "new": "the invented ledgers"}]
    _gate_accepts(req, rows, asks)
    assert "revise_layout_lost" in _codes(_finish(lane, seat, rows))
    _nothing_filed(lane, seat)


def test_a_change_outside_the_responses_is_refused(world: Any) -> None:
    req = "For No. 1, please tidy the closing line."
    lane, seat = world(req)
    asks = _one(req)
    rows = [
        {"ask": 1, "region": "block:6", "old": "the example ledger", "new": "the invented ledger"},
        {"ask": 1, "region": "block:19", "old": "this example day", "new": "the example day"},
    ]
    _gate_accepts(req, rows, asks)
    assert "region_change" in _codes(_finish(lane, seat, rows))
    _nothing_filed(lane, seat)


def test_a_response_number_the_email_names_outside_every_ask_is_held_at_the_pull(world: Any) -> None:
    """Example 5: the reading omits "Redo No. 4."; the lane's own check refuses it. No session is paid for."""
    req = "For No. 2, please say there are no letters. Redo No. 4."
    lane, seat = world(req)
    items = [tf.item("For No. 2, please say there are no letters.", ["2"])]
    assert _pull_held(lane, seat, items=items) == "ask_unread"
    _nothing_filed(lane, seat)


def test_an_objection_not_in_the_firms_words_is_refused(world: Any) -> None:
    req = "For No. 2, please add a privacy objection."
    lane, seat = world(req, book=True)
    asks = _one(req)
    new = "Responding party objects to this request as an invasion of the example privacy. None were sent."
    rows = [{"ask": 1, "region": "block:10", "old": "None were sent.", "new": new}]
    _gate_accepts(req, rows, asks)
    assert "revise_layout_lost" in _codes(_finish(lane, seat, rows))
    _nothing_filed(lane, seat)


def test_a_rules_words_taken_out_are_refused(world: Any) -> None:
    req = "For No. 4, please shorten the response."
    lane, seat = world(req, rules=[RULE])
    asks = _one(req)
    rows = [{"ask": 1, "region": "block:18", "old": f" {RULE_WORDS}", "new": ""}]
    _gate_accepts(req, rows, asks)
    assert "rule_removed" in _codes(_finish(lane, seat, rows))
    _nothing_filed(lane, seat)


def test_a_rule_in_force_left_off_is_refused(world: Any) -> None:
    req = "For No. 2, please say there are no letters."
    lane, seat = world(req, rules=[RULE])
    asks = _one(req)
    rows = [{"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."}]
    _gate_accepts(req, rows, asks)
    ask = _values([{"request": "3", "rule": "wr-example", "action": "end", "phrase": 1}])
    assert "rule_not_applied" in _codes(_finish(lane, seat, rows, ask))
    _nothing_filed(lane, seat)


def test_a_rule_the_revision_already_carries_passes(world: Any) -> None:
    req = "For No. 2, please say there are no letters."
    lane, seat = world(req, rules=[RULE])
    rows = [{"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."}]
    ask = _values([{"request": "4", "rule": "wr-example", "action": "end", "phrase": 1}])
    got = _finish(lane, seat, rows, ask)
    assert got["ok"] and got["accepted"] and got["filed"], got


def test_a_change_that_only_adds_a_rules_words_where_the_reader_puts_them_needs_no_ask(world: Any) -> None:
    req = "For No. 2, please say there are no letters."
    lane, seat = world(req, rules=[RULE])
    rows = [
        {"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."},
        {"ask": 1, "region": "block:14", "old": "None were taken.", "new": f"None were taken. {RULE_WORDS}"},
    ]
    placed = [{"request": n, "rule": "wr-example", "action": "end", "phrase": 1} for n in ("3", "4")]
    got = _finish(lane, seat, rows, _values(placed))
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
    assert _pull_held(lane, seat) == "lane_unread"
    _nothing_filed(lane, seat)


def test_rules_never_frozen_on_a_seat_with_rules_on_is_held(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    req = "For No. 2, please say there are no letters."
    lane, seat = world(req)
    (lane.job_dir(tf.JOB) / "data" / firm_wording.FILE).unlink()
    monkeypatch.setattr(firm_wording, "switched_on", lambda: True)
    assert _pull_held(lane, seat) == "rules_unread"
    _nothing_filed(lane, seat)


# ---- the $0 rehearsal reads the same checks (replay --wrong --asks) ---------------------------
def _key(quote: str, numbers: list[str]) -> dict[str, Any]:
    """One change of a hand answer key, in the revise lane's reading shape."""
    return tf.item(quote, numbers)


def _keys(*items: dict[str, Any]) -> dict[str, Any]:
    return {"items": list(items)}


GOOD = _responses({2: "There are no letters."})
WRONG = _responses({2: "There are no letters.", 3: "There are no photographs."})


def test_the_rehearsal_reads_the_lanes_checks_on_the_frozen_asks() -> None:
    from jobs.drafting.finisher import lane

    req = "For No. 2, please say there are no letters."
    key = _keys(_key(req, ["2"]))
    assert lane.rehearse(BASE, GOOD, req, key) == {"accepted": True, "named": ["2"]}
    assert "response_unasked" in lane.rehearse(BASE, WRONG, req, key)["refused"]
    assert lane.rehearse(BASE, GOOD, req, _keys()) == {"held": "ask_unread"}


def test_the_rehearsal_passes_only_a_case_every_check_holds_on() -> None:
    """Exit 0: control passes gate and lane, the wrong round is refused, and
    the control with No. 2 put back is refused ``ask_partly_done``."""
    from jobs.drafting.finisher import replay

    req = "For No. 2, please say there are no letters."
    rep = replay.rehearsal(BASE, GOOD, WRONG, req, {}, _keys(_key(req, ["2"])))
    assert rep["exit"] == 0 and rep["gate"]["accepted"], rep
    assert [(d["reverted"], d["lane"]["refused"]) for d in rep["reverted"]] == [("2", ["ask_partly_done"])]


def test_a_wrong_round_the_checks_accept_fails_the_rehearsal() -> None:
    """MUTATION: count a wrong round the lane accepts as anything but a failure."""
    from jobs.drafting.finisher import replay

    req = "For No. 2, please say there are no letters."
    rep = replay.rehearsal(BASE, GOOD, GOOD, req, {}, _keys(_key(req, ["2"])))
    assert (rep["exit"], rep["verdict"]) == (1, "accepted"), rep


def test_a_control_the_checks_refuse_fails_the_rehearsal() -> None:
    """A key that misses a response the correct final changed: the control is
    refused, so the case proves nothing (review of #4351, finding 3)."""
    from jobs.drafting.finisher import replay

    req = "For No. 3, please say there are no photographs."
    rep = replay.rehearsal(BASE, GOOD, WRONG, req, {}, _keys(_key(req, ["3"])))
    assert (rep["exit"], rep["verdict"]) == (1, "control_failed"), rep


def test_a_revert_the_checks_accept_fails_the_rehearsal(monkeypatch: pytest.MonkeyPatch) -> None:
    """MUTATION: count a revert the lane accepts as anything but a failure.
    Here the revert keeps every row (``lane.changed`` reads nothing), so the
    "reverted" control is the correct final and the lane accepts it."""
    from jobs.drafting.finisher import lane, replay

    req = "For No. 2, please say there are no letters."
    monkeypatch.setattr(lane, "changed", lambda *_a: set())
    rep = replay.rehearsal(BASE, GOOD, WRONG, req, {}, _keys(_key(req, ["2"])))
    assert (rep["exit"], rep["verdict"]) == (1, "revert_not_refused"), rep


def _with_rules(data: Path) -> Any:
    import jobs.drafting.finisher.lane as lane_mod

    real = lane_mod.rehearse
    return real, lambda *a, **k: real(*a, **{**k, "data": data})


def test_a_failed_control_is_exit_1_even_where_the_paid_reader_would_be_needed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control is judged first: a control the lane refuses never reads as
    "not rehearsable" (first review of the redesign). MUTATION: judge the
    exit-2 branch first and this is exit 2."""
    import jobs.drafting.finisher.lane as lane_mod
    from jobs.drafting.finisher import replay

    data = tmp_path / "data"
    _rules(data, [RULE])
    monkeypatch.setattr(lane_mod, "rehearse", _with_rules(data)[1])
    req = "For No. 3, please say there are no photographs."
    rep = replay.rehearsal(BASE, GOOD, GOOD, req, {}, _keys(_key(req, ["3"])))
    assert (rep["exit"], rep["verdict"]) == (1, "control_failed"), rep


def test_a_case_that_needs_the_paid_rules_reader_is_not_rehearsable(tmp_path: Path) -> None:
    from jobs.drafting.finisher import replay

    req = "For No. 2, please say there are no letters."
    data = tmp_path / "data"
    _rules(data, [RULE])
    import jobs.drafting.finisher.lane as lane_mod

    real = lane_mod.rehearse

    def with_rules(*a: Any, **k: Any) -> Any:
        return real(*a, **{**k, "data": data})

    rep_ = None
    try:
        lane_mod.rehearse = with_rules  # type: ignore[assignment]
        rep_ = replay.rehearsal(BASE, GOOD, WRONG, req, {}, _keys(_key(req, ["2"])))
    finally:
        lane_mod.rehearse = real  # type: ignore[assignment]
    assert (rep_["exit"], rep_["verdict"]) == (2, "not_rehearsable"), rep_


def test_the_rehearsal_cli_needs_the_answer_key_and_returns_its_exit(tmp_path: Path) -> None:
    from jobs.drafting.finisher import replay

    req = "For No. 2, please say there are no letters."
    for name, blob in (("p.docx", BASE), ("f.docx", GOOD), ("w.docx", WRONG)):
        (tmp_path / name).write_bytes(blob)
    (tmp_path / "r.txt").write_text(req)
    (tmp_path / "asks.json").write_text(json.dumps(_keys(_key(req, ["2"]))))
    args = ["--prior", str(tmp_path / "p.docx"), "--final", str(tmp_path / "f.docx"), "--request"]
    args += [str(tmp_path / "r.txt"), "--wrong", str(tmp_path / "w.docx")]
    with pytest.raises(SystemExit):
        replay.main(args)
    assert replay.main(args + ["--asks", str(tmp_path / "asks.json")]) == 0
    (tmp_path / "w.docx").write_bytes(GOOD)
    assert replay.main(args + ["--asks", str(tmp_path / "asks.json")]) == 1


# ---- review of #4351 ------------------------------------------------------------------------
def test_rule_words_pasted_into_a_response_the_rules_reader_does_not_name_are_refused(world: Any) -> None:
    """The ask is No. 2; the agent also ends No. 1, which says the ledger WILL be
    produced, with the rule's "none were found" sentence. The reader puts the
    rule in No. 4 only: No. 1's change is unasked (finding 2)."""
    req = "For No. 2, please say there are no letters."
    lane, seat = world(req, rules=[RULE])
    asks = _one(req)
    rows = [
        {"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."},
        {"ask": 1, "region": "block:6", "old": "the example ledger.", "new": f"the example ledger. {RULE_WORDS}"},
    ]
    _gate_accepts(req, rows, asks)
    ask = _values([{"request": "4", "rule": "wr-example", "action": "end", "phrase": 1}])
    assert "response_unasked" in _codes(_finish(lane, seat, rows, ask))
    _nothing_filed(lane, seat)


def test_rule_words_of_a_rule_for_another_set_type_are_not_rule_words_here(world: Any) -> None:
    """A rule scoped to interrogatories does not make its sentence a rule-only
    change in a production set: the change is unasked before any model call."""
    req = "For No. 2, please say there are no letters."
    scoped = {**RULE, "set_types": ["special_interrogatories"]}
    lane, seat = world(req, rules=[scoped])
    rows = [
        {"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."},
        {"ask": 1, "region": "block:14", "old": "None were taken.", "new": f"None were taken. {RULE_WORDS}"},
    ]
    assert "response_unasked" in _codes(_finish(lane, seat, rows))
    _nothing_filed(lane, seat)


def test_an_ask_to_leave_a_response_as_it_is_is_held_at_the_pull(world: Any) -> None:
    """Example 4. "No. 3" out of "Leave No. 3 as it is." never licenses a change
    to No. 5 (finding 4): the reading lists no change for it, the lane's own
    check finds No. 5 named outside every change, and the email is held
    before any session, as the lane holds it."""
    req = "Update No. 2. Leave No. 5 as it is."
    lane, seat = world(req)
    assert _pull_held(lane, seat, items=[_key("Update No. 2.", ["2"])]) == "ask_unread"


def test_a_rule_with_no_words_does_not_hold_a_revision_with_the_stage_off(world: Any) -> None:
    """As ``set_run._rules`` does, a rule the firm gave no words for is set
    aside when the firm-rules stage is off: it never holds the revision, and
    no model call is made for it."""
    req = "For No. 2, please say there are no letters."
    wordless = {"rule_id": "wr-plain", "text": "Be plain.", "wording": ["Keep responses plain."],
                "doc_kinds": ["discovery_response"], "attorney": None}  # fmt: skip
    lane, seat = world(req, rules=[wordless])
    rows = [{"ask": 1, "region": "block:10", "old": "None were sent.", "new": "There are no letters."}]
    got = _finish(lane, seat, rows)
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


# ---- the examples of the code-owned asks design ----------------------------------------------
SEVEN = _responses(count=8)
BATES = "In Nos. 4 and 7 add the Bates range HART000120-000188. Thanks, Dana."
BATES_ITEMS = [_key("In Nos. 4 and 7 add the Bates range HART000120-000188.", ["4", "7"])]
B4 = {
    "ask": 1,
    "region": "anchor:no such receipts",
    "old": "no such receipts.",
    "new": "no such receipts. See HART000120-000188.",
}
B7 = {"ask": 1, "region": "anchor:produce record 7", "old": "record 7.", "new": "record 7, HART000120-000188."}


def test_an_ask_naming_two_responses_both_edited_is_filed_with_one_reply(world: Any) -> None:
    """Example 2: one ask naming Nos. 4 and 7; both edited, filed, one reply."""
    lane, seat = world(BATES, base=SEVEN)
    got = _finish(lane, seat, [B4, B7], items=BATES_ITEMS)
    assert got["ok"] and got["accepted"] and got["filed"], got
    assert seat.sent == ["D1", "N1"]
    kept = json.loads((lane.job_dir(tf.JOB) / "finisher" / "inputs.json").read_text())
    assert [a["numbers"] for a in kept["asks"]["list"]] == [["4", "7"]]


def test_an_ask_half_done_is_refused_and_the_second_round_files(world: Any) -> None:
    """Example 3. MUTATION: drop ``ask_partly_done`` from ``lane._match`` and No. 7 is never changed."""
    lane, seat = world(BATES, base=SEVEN)
    assert "ask_partly_done" in _codes(_finish(lane, seat, [B4], items=BATES_ITEMS))
    _nothing_filed(lane, seat)
    got = _again(lane, seat, [B4, B7])
    assert got["ok"] and got["accepted"] and got["filed"], got


def test_a_set_carrying_an_uncoded_firm_rule_is_held_at_the_pull(world: Any) -> None:
    """Example 6. MUTATION: drop ``_uncoded`` from ``lane.preflight`` and the agent is paid first."""
    req = "For No. 2, please say there are no letters."
    no_code = {"rules_without_code": [{"rule_id": RULE["rule_id"], "set_types": ["requests_for_production"]}]}
    lane, seat = world(req, rules=[RULE], firm=no_code)
    seen: list[str] = []
    with pytest.raises(finish.Stop) as exc:
        finish.inputs(lane, tf.JOB, **{**_kw(seat), "read_factory": tf.reading(calls=seen)})
    assert exc.value.error == "rule_uncoded" and seen == []


def test_an_unasked_response_reworded_is_refused_both_rounds(world: Any) -> None:
    """Example 7: the agent also rewords No. 8, twice. Both rounds are refused
    ``response_unasked`` and nothing is filed; the seat wrapper then ends the
    claim ``refused_twice`` (tests/ops-finisher.test.ts)."""
    lane, seat = world(BATES, base=SEVEN)
    extra = {"ask": 1, "region": "anchor:produce record 8", "old": "record 8.", "new": "record eight."}
    assert "response_unasked" in _codes(_finish(lane, seat, [B4, B7, extra], items=BATES_ITEMS))
    assert "response_unasked" in _codes(_again(lane, seat, [B4, B7, extra]))
    _nothing_filed(lane, seat)


def test_the_finishable_kinds_on_smd_ops_are_the_lanes() -> None:
    """smd-ops cannot import the seat package: a kind on there and not here is
    a session paid for a job the seat holds ``no_lane_checks``."""
    import importlib.util

    from jobs.drafting.finisher import lane

    path = Path(__file__).resolve().parents[3] / "ops-machine" / "finisher" / "candidates.py"
    spec = importlib.util.spec_from_file_location("finisher_candidates", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.FINISHABLE == lane.KINDS


@pytest.mark.parametrize(
    "text,named",
    [
        ("In Nos. 4-7 add the date.", {"4", "5", "6", "7"}),
        ("In all of 8 add the date.", {"8.1", "8.2"}),
        ("In No. 8.1 and 8.2 add the date.", {"8.1", "8.2"}),
    ],
)
def test_a_series_is_read_the_same_at_the_pull_and_in_the_lane(text: str, named: set[str]) -> None:
    """The numbers the lane's reading freezes (``instructions.check``, through
    ``asks.answered``) are the numbers the lane holds the revision to
    (``lane._named``)."""
    from jobs.drafting.finisher import lane

    known = frozenset({"8.1", "8.2"})
    from jobs.drafting.revise import instructions as ins

    docs = [ins.Doc("00", "", ("4", "5", "6", "7", *sorted(known), "9"))]
    nums = list(named)
    got = asks_mod.answered(_keys(_key(text, nums)), text, docs, None)
    assert lane._named(got, ["4", "5", "6", "7", "8.1", "8.2", "9"]) == (named, [])
