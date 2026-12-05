"""The round-5 review fixes (2026-11-30): nine wrong results an independent
reviewer proved with probes, and two from the $0 replay.

1. a name in a heading written in capitals is looked up, never dropped;
2. a new capitalised word opening a sentence is a name candidate;
3. a replace row may not empty a protected block or take out its name;
4. an ellipsis splice keeps its pieces in order and drops no negation, and
   every accepted splice is listed with the words it leaves out;
5. the notes say which blocks hold the NEW value and which still hold the OLD;
6. a new request number is fact-checked;
7. a number written in words is a fact;
8. an ask quote occurring twice in the email is ``ask_ambiguous``;
9. a reading that answers one ask twice is ``reader_unread``;
10. a transcript's line numbers are cut from a SOURCE, never from a quote;
11. the replay counts a request-number label as showing its moved number.

Each test names the mutation that makes it fail. Every value is invented.
"""

from __future__ import annotations

import io
from typing import Any

import docx
import pytest

from jobs.drafting.finisher import accept as gate, asks as asks_mod, notes, reader, replay


def _doc(paras: list[str]) -> bytes:
    d = docx.Document()
    for t in paras:
        d.add_paragraph(t)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _texts(blob: bytes) -> list[str]:
    return [p.text for p in docx.Document(io.BytesIO(blob)).paragraphs]


BASE = _doc(
    [
        "DECLARATION OF ALMA QUILL",
        "1. The visit was routine and Alma Quill attended.",
        "2. Response to Request No. 7 is attached, served within ten days.",
        "3. The bill was $40.00 on March 3, 2024, and 40 pages were sent.",
        "4. A second bill was $90.00 and was paid in 40 days.",
        "Dated: March 9, 2024",
        "By: Alma Quill",
    ]
)
REQ = "Please fix the document."


def _accept(rows: list[dict[str, Any]], req: str = REQ, sources: dict[str, str] | None = None) -> Any:
    rows = [{"ask": 1, **r} for r in rows]
    return gate.accept(BASE, req, rows, sources or {}, asks=[asks_mod.Ask(1, req)])


def _refused(got: Any, code: str) -> bool:
    return isinstance(got, gate.Refused) and got.codes == [code]


def _notes(report: dict[str, Any]) -> str:
    return notes.write(title="Declaration", job_tail="X1", requester="Pat", report=report, prior_notes="")


# ---- 1. capitals ------------------------------------------------------------------------------
CAPS = {"region": "block:1", "old": "ALMA QUILL", "new": "BRYCE ZANDERFELL"}
MET = {"asks": [{"i": 1, "met": True, "why": "done"}], "residue_instruction": False}


def test_a_fabricated_capitals_name_is_listed_and_reaches_the_reader() -> None:
    """Round 6: a capitals word found nowhere is not refused (real headings hold
    ordinary words found nowhere) but listed as a possible name, put to the
    reader and printed in the notes. MUTATION: drop ``possible_names`` from the
    report (or the reader's input, or ``_unfound_lines`` from the notes) and the
    invented name files unseen."""
    got = _accept([CAPS])
    assert isinstance(got, gate.Accepted), got
    maybe = [v["new"] for v in got.report["values"] if v["kind"] == "possible name"]
    assert maybe == ["BRYCE", "ZANDERFELL"]
    assert [m["word"] for m in got.report["reader"]["possible_names"]] == ["BRYCE", "ZANDERFELL"]
    assert "BRYCE" in reader.user(got.report["reader"])
    md = _notes(got.report)
    assert '## Words not found in the file\n\n- Block 1: "BRYCE"\n- Block 1: "ZANDERFELL"' in md
    assert '"ALMA" is now' not in md


def test_a_reader_naming_a_possible_name_holds() -> None:
    """MUTATION: drop the ``possible_names`` check in ``reader.decide`` and a read name files."""
    reading = _accept([CAPS]).report["reader"]
    yes = {**MET, "possible_names": [{"word": "ZANDERFELL", "is_name": True}]}
    assert [r.code for r in reader.decide(reading, yes)] == ["reader_possible_name"]
    no = {**MET, "possible_names": [{"word": "ZANDERFELL", "is_name": False}]}
    assert reader.decide(reading, no) == [] and reader.decide(reading, MET) == []


def test_a_reader_that_never_answers_holds_a_possible_name() -> None:
    """MUTATION: pass a reading with possible names when the model gives no answer."""
    reading = _accept([CAPS]).report["reader"]
    assert [r.code for r in reader.read(reading, lambda *a: "not json")] == ["reader_unread"]
    assert [r.code for r in reader.read(reading, None)] == ["reader_unread"]


def test_a_mixed_case_name_inside_a_sentence_is_still_refused() -> None:
    """MUTATION: make every name found nowhere a possible name and "Dr. Zanderfell" files."""
    row = {"region": "block:2", "old": "routine", "new": "routine and Dr. Zanderfell attended"}
    assert _refused(_accept([row]), "unsourced_fact")


def test_a_capitals_name_the_email_gives_passes() -> None:
    """MUTATION: compare capitals words case-sensitively in ``Corpus.where`` and the
    emailed name is refused."""
    req = "Please change the declarant to Bryce Zanderfell."
    row = {"region": "block:1", "old": "ALMA QUILL", "new": "BRYCE ZANDERFELL"}
    got = _accept([row], req)
    assert isinstance(got, gate.Accepted), got
    assert _texts(got.docx_bytes)[0] == "DECLARATION OF BRYCE ZANDERFELL"


# ---- 2. a name opening a sentence -------------------------------------------------------------
def test_a_new_name_opening_a_sentence_is_a_possible_name() -> None:
    """MUTATION: drop ``initial_words`` from ``facts._new`` and "Zanderfell drove" files unlisted."""
    row = {"region": "block:2", "old": "attended.", "new": "attended. Zanderfell drove."}
    got = _accept([row])
    assert isinstance(got, gate.Accepted), got
    assert [(v["block"], v["kind"], v["new"]) for v in got.report["values"]] == [(2, "possible name", "Zanderfell")]
    assert got.report["reader"]["possible_names"] == [{"block": 2, "word": "Zanderfell"}]


def test_a_sourced_name_opening_a_sentence_is_listed_in_values() -> None:
    """MUTATION: drop the initial words from ``facts._typed`` and the new name is not in ``values``."""
    req = "Please add that Zanderfell drove."
    row = {"region": "block:2", "old": "attended.", "new": "attended. Zanderfell drove."}
    got = _accept([row], req)
    assert isinstance(got, gate.Accepted), got
    names = [v for v in got.report["values"] if v["kind"] == "name"]
    assert [v["new"] for v in names] == ["Zanderfell"] and names[0]["from_email"] is True


def test_an_ordinary_word_opening_a_sentence_passes() -> None:
    """MUTATION: refuse every initial word without looking it up and "The" is refused."""
    row = {"region": "block:2", "old": "attended.", "new": "attended. The visit was brief."}
    got = _accept([row])
    assert isinstance(got, gate.Accepted), got
    assert not [v for v in got.report["values"] if v["kind"] == "name"]


# ---- 3. a replace in a protected region -------------------------------------------------------
def test_a_replace_emptying_the_signature_line_is_refused() -> None:
    """MUTATION: drop ``structure._replaced`` from ``protect`` and the signature line is blanked."""
    assert _refused(_accept([{"region": "block:7", "old": "By: Alma Quill", "new": ""}]), "delete_protected")


def test_a_replace_taking_out_the_signers_name_is_refused() -> None:
    """MUTATION: check only an emptied block in ``structure._replaced`` and the name goes."""
    assert _refused(_accept([{"region": "block:7", "old": "By: Alma Quill", "new": "By: Alma Q."}]), "delete_protected")


def test_a_replace_of_a_known_date_in_the_signature_block_passes() -> None:
    """MUTATION: refuse every replace in a protected region and the date fix is refused."""
    got = _accept([{"region": "block:6", "old": "March 9", "new": "March 3"}])
    assert isinstance(got, gate.Accepted), got


# ---- 4. ellipsis splices ----------------------------------------------------------------------
def _quote_row(q: str) -> dict[str, Any]:
    return {"op": "insert", "after": "block:5", "new": f'The witness said "{q}".'}


def test_a_splice_dropping_a_negation_is_refused() -> None:
    """MUTATION: drop the ``_negates`` test in ``facts._fit`` and "did ... see" passes."""
    src = {"depo.txt": "The witness testified that she was not able to see the driver run the red light at all."}
    q = "the witness testified that she was ... see the driver run the red light"
    assert _refused(_accept([_quote_row(q)], sources=src), "unsourced_fact")


def test_a_splice_leaving_out_one_word_passes() -> None:
    """Round 6 dropped the three-word minimum gap (it refused a good quote).
    MUTATION: require a minimum gap in ``facts._fit`` and the one-word gap is refused."""
    src = {"depo.txt": "The witness testified that she did really see the driver run the red light at all."}
    q = "the witness testified that she did ... see the driver run the red light"
    got = _accept([_quote_row(q)], sources=src)
    assert isinstance(got, gate.Accepted), got
    assert got.report["quotes"][0]["omits"] == ["really"]


def test_a_splice_leaving_out_denied_is_refused() -> None:
    """MUTATION: drop "denied" from ``facts._NEGATION`` and the splice reverses the testimony."""
    src = {"depo.txt": "The witness testified that she denied that she saw the driver run the red light."}
    q = "the witness testified that she ... saw the driver run the red light"
    assert _refused(_accept([_quote_row(q)], sources=src), "unsourced_fact")


def test_splice_pieces_out_of_order_are_refused() -> None:
    """MUTATION: search each piece from the text's start in ``facts._fit`` and the reversed splice passes."""
    src = {"depo.txt": "First the light turned red for the cars. Then the driver entered the crossing at speed."}
    q = "the driver entered the crossing at speed ... the light turned red for the cars"
    assert _refused(_accept([_quote_row(q)], sources=src), "unsourced_fact")


def test_an_accepted_splice_is_listed_with_the_words_it_leaves_out() -> None:
    """MUTATION: drop ``quotes`` from the report (or ``_quote_lines`` from the notes) and the
    left-out words are shown nowhere."""
    src = {"depo.txt": "The witness testified that on the morning in question she saw the driver run the red light."}
    q = "the witness testified that ... she saw the driver run the red light"
    got = _accept([_quote_row(q)], sources=src)
    assert isinstance(got, gate.Accepted), got
    assert got.report["quotes"] == [
        {"quote": q, "found_in": "source:depo.txt", "omits": ["on the morning in question"]}
    ]
    md = _notes(got.report)
    assert 'leaves out: "on the morning in question"' in md and "(from depo.txt)" in md


# ---- 5. where else a value appears ------------------------------------------------------------
def test_the_notes_say_the_new_value_also_appears_elsewhere() -> None:
    """MUTATION: print ``also`` as "The old value still appears" in ``notes._value_lines``."""
    got = _accept([{"region": "block:4", "old": "$40.00", "new": "$90.00"}])
    assert isinstance(got, gate.Accepted), got
    md = _notes(got.report)
    assert '"$40.00" is now "$90.00". The new value also appears in block 5.' in md
    assert "The old value" not in md


def test_a_removed_value_names_the_blocks_still_holding_it_after_every_edit() -> None:
    """MUTATION: compute ``old_also`` from the base blocks, ignoring the edits, and the
    second removal still names block 4."""
    one = {"region": "block:4", "old": ", and 40 pages were sent", "new": ""}
    got = _accept([one])
    assert isinstance(got, gate.Accepted), got
    row = next(v for v in got.report["values"] if v["kind"] == "number")
    assert row["old"] == "40" and row["new"] == "" and row["old_also"] == [5]
    assert '"40" is removed. The old value still appears in block 5.' in _notes(got.report)
    both = _accept([one, {"region": "block:5", "old": " in 40 days", "new": ""}])
    assert isinstance(both, gate.Accepted), both
    assert all(v["old_also"] == [] for v in both.report["values"] if v["kind"] == "number")


# ---- 6. request numbers -----------------------------------------------------------------------
def test_an_invented_request_number_is_refused() -> None:
    """MUTATION: drop ``_new_request_numbers`` from ``facts.check`` and "No. 77" is filed."""
    assert _refused(_accept([{"region": "block:3", "old": "No. 7", "new": "No. 77"}]), "unsourced_fact")


SET = _doc(
    [
        "EXAMPLE RESPONSES TO REQUESTS FOR PRODUCTION",
        "REQUEST FOR PRODUCTION NO. 8:",
        "Responding party will produce the invoices.",
        "REQUEST FOR PRODUCTION NO. 9:",
        "Responding party has no such documents.",
        "Responding party produced 12 pages on the stated day.",
    ]
)


def _set(rows: list[dict[str, Any]]) -> Any:
    return gate.accept(SET, REQ, [{"ask": 1, **r} for r in rows], {}, asks=[asks_mod.Ask(1, REQ)])


def _ins(after: int, text: str) -> dict[str, Any]:
    return {"op": "insert", "after": f"block:{after}", "new": text}


def test_follow_up_requests_numbered_on_from_the_set_pass() -> None:
    """Round 6: hand finals add requests numbered on from the set's last (194
    false refusals). MUTATION: drop ``facts.continue_sets`` (or the chain through
    the rows' own new numbers) and "NO. 11" after a new "NO. 10" is refused."""
    rows = [
        _ins(5, "REQUEST FOR PRODUCTION NO. 10:"),
        _ins(5, "Responding party will produce the photographs."),
        _ins(5, "REQUEST FOR PRODUCTION NO. 11:"),
    ]
    got = _set(rows)
    assert isinstance(got, gate.Accepted), got


def test_a_request_number_that_continues_nothing_is_refused() -> None:
    """MUTATION: accept any request number above the set's last and "NO. 77" files."""
    assert _refused(_set([_ins(5, "REQUEST FOR PRODUCTION NO. 77:")]), "unsourced_fact")


def test_a_bare_number_moved_into_a_label_is_accepted_and_shown() -> None:
    """The replay's transposition seed. MUTATION: look request numbers up only among
    request numbers in ``Corpus.where`` and "NO. 12" (a bare 12 elsewhere) is refused."""
    got = _set([{"region": "block:4", "old": "NO. 9", "new": "NO. 12"}])
    assert isinstance(got, gate.Accepted), got
    moved = [v for v in got.report["values"] if v["kind"] == "request number"]
    assert moved and replay._shows(moved[0], "12")


def test_a_request_number_the_email_gives_passes() -> None:
    """MUTATION: look request numbers up with the number reader in ``Corpus.where`` and the
    emailed "No. 77" (blanked there) is refused."""
    got = _accept([{"region": "block:3", "old": "No. 7", "new": "No. 77"}], "Please cite Request No. 77 instead.")
    assert isinstance(got, gate.Accepted), got


# ---- 7. numbers in words ----------------------------------------------------------------------
def test_an_invented_number_in_words_is_refused() -> None:
    """MUTATION: drop ``number_words`` from ``facts._new`` and "ninety days" is filed."""
    assert _refused(_accept([{"region": "block:3", "old": "ten days", "new": "ninety days"}]), "unsourced_fact")


def test_a_number_in_words_is_looked_up_by_value_and_listed() -> None:
    """MUTATION: drop ``number_words`` from ``facts._typed`` and the change is not in ``values``."""
    req = "Please change the deadline to 90 days."
    got = _accept([{"region": "block:3", "old": "ten days", "new": "ninety days"}], req)
    assert isinstance(got, gate.Accepted), got
    nums = [v for v in got.report["values"] if v["kind"] == "number"]
    assert [(v["old"], v["new"]) for v in nums] == [("ten", "ninety")] and nums[0]["from_email"] is True


def test_twenty_one_in_words_is_one_number() -> None:
    """MUTATION: read each number word alone and "twenty-one" is 20 and 1."""
    from jobs.drafting.finisher import facts

    assert facts.number_words("within twenty-one days, one of them late") == [("21", "twenty-one")]


# ---- 8. an ask quote that occurs twice --------------------------------------------------------
OWN = ["Paragraph 2: delete the last sentence.", "Paragraph 4: delete the last sentence."]


def test_a_quote_occurring_twice_with_no_number_in_it_is_held() -> None:
    """A quote that names no response cannot say which line it is: the lane's
    reading leaves it (``no_response_named``) and the finisher holds it.
    MUTATION: hand a ``CANNOT`` item out as an ask and either line reads as it."""
    from jobs.drafting.revise import instructions as ins

    raw = {"items": [{"quote": "delete the last sentence", "numbers": [], "mode": "remove", "part": "answer"}]}
    docs = [ins.Doc("00", "", ("2", "4"))]
    with pytest.raises(asks_mod.Hold) as exc:
        asks_mod.answered(raw, "\n".join(OWN), docs, None)
    assert exc.value.code in ("ask_unread", "ask_names_no_response")


def test_an_ambiguous_quote_marks_no_line_edited() -> None:
    """MUTATION: credit every occurrence in ``asks._cover`` and both lines read as edited."""
    got = asks_mod.lines(OWN, [asks_mod.Ask(1, "delete the last sentence")], {1: [2]})
    assert [x["status"] for x in got] == ["not_asked", "not_asked"]


# ---- 9. a repeated answer ---------------------------------------------------------------------
def test_a_reading_that_answers_one_ask_twice_is_unread() -> None:
    """MUTATION: keep the last answer per ask in ``reader.decide`` and a later "met" passes."""
    reading = {"asks": [{"i": 1, "quote": "x", "blocks": []}], "residue": []}
    answer = {"asks": [{"i": 1, "met": False, "why": "partly"}, {"i": 1, "met": True, "why": "ok"}]}
    got = reader.decide(reading, {**answer, "residue_instruction": False})
    assert [r.code for r in got] == ["reader_unread"]


# ---- 10. transcript line numbers --------------------------------------------------------------
DEPO = {
    "depo.txt": (
        "12 Q. What did you see that morning?\n"
        "13 A. I saw the driver run the red light at the\n"
        "14 corner of the two streets before the crash.\n"
        "15 Q. How fast was the car going?\n"
        "16 A. The car was going 30 miles per hour or so.\n"
    )
}


def test_a_quote_across_a_transcript_line_break_is_found() -> None:
    """MUTATION: drop the ``_LINE_NO`` reading of a source in ``Corpus._quote_by_words`` and the
    quote across lines 13 and 14 is refused."""
    q = "I saw the driver run the red light at the corner of the two streets"
    got = _accept([_quote_row(q)], sources=DEPO)
    assert isinstance(got, gate.Accepted), got


def test_a_number_changed_inside_a_quote_is_still_refused() -> None:
    """MUTATION: cut every one- or two-digit number from the source and the quote alike (not only a
    line's opening number from the source) and "going 40 miles" matches "going 30 miles"."""
    q = "The car was going 40 miles per hour or so"
    row = {**_quote_row(q), "new": f'The witness said "{q}", 40 pages in.'}
    got = _accept([row], sources=DEPO)
    assert isinstance(got, gate.Refused) and "unsourced_fact" in got.codes
    assert any("quoted string" in r.detail for r in got.reasons)


# ---- 11. the replay's transposition check -----------------------------------------------------
def test_a_request_number_label_shows_its_moved_number() -> None:
    """MUTATION: require ``new == value`` in ``replay._shows`` and "NO. 9" does not show 9."""
    assert replay._shows({"kind": "request number", "new": "NO. 9"}, "9")
    assert not replay._shows({"kind": "number", "new": "NO. 9"}, "9")
    assert replay._shows({"kind": "date", "new": "March 3, 2024"}, "March 3, 2024")
