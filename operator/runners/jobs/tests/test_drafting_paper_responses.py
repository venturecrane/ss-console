"""Response and amended-response operations on the paper model, and the $0
shadow comparison against today's readers. Every party, fact and exhibit is
invented."""

from __future__ import annotations

from pathlib import Path

import paper_testkit as kit
import pytest
from docx import Document

from jobs.drafting.paper import responses, responses_rehearse
from jobs.drafting.paper.model import Unread

SROG = "SPECIAL INTERROGATORY"
RFP = "REQUEST FOR PRODUCTION"


def _response_file(
    path: Path,
    answers: dict[int, list[str]] | dict[str, list[str]],
    title: str = "DEFENDANT'S RESPONSES TO SPECIAL INTERROGATORIES, SET ONE",
    label: str = SROG,
    index: str = "",
    inline: bool = False,
    headless_last: bool = False,
    head_label: str | None = None,
) -> Path:
    """A response paper: per number the request, a heading, then the given
    paragraphs. ``index``: "" none, "lines" an index in paragraphs before the
    closing (as the drafting lane writes it), "table" an index table after
    the signature. ``headless_last``: the last item's "RESPONSE TO" heading is
    left out. ``head_label``: the label the response headings carry, when it
    differs from the request label."""
    doc = Document()
    kit.caption(doc, title, "ONE", responding=True)
    kit.bold(doc, "PRELIMINARY STATEMENT")
    doc.add_paragraph("Responding Party has not completed its investigation of the invented facts.")
    last = list(answers)[-1]
    for n, paras in answers.items():
        kit.bold(doc, f"{label} NO. {n}:")
        doc.add_paragraph(f"Produce each invented record about topic {n}.")
        if headless_last and n == last:
            pass
        elif inline:
            kit.bold(doc, f"RESPONSE TO {head_label or label} NO. {n}: {paras[0]}")
            paras = paras[1:]
        else:
            kit.bold(doc, f"RESPONSE TO {head_label or label} NO. {n}:")
        for p in paras:
            doc.add_paragraph(p)
    if index == "lines":
        kit.bold(doc, "INDEX OF EXHIBITS")
        doc.add_paragraph("EXHIBIT A: INVENTED CLINIC RECORDS")
        doc.add_paragraph("1. clinic notes.pdf (Request Nos. 1, 2)")
        doc.add_paragraph("EXHIBIT B: INVENTED BILLS")
        doc.add_paragraph("1. ledger.pdf (Request No. 2)")
    doc.add_paragraph("Dated: an invented date")
    doc.add_paragraph("By: Alex Example")
    if index == "table":
        kit.bold(doc, "INDEX OF EXHIBITS")
        t = doc.add_table(rows=3, cols=3)
        for r, cells in enumerate(
            (
                ("EXHIBIT", "DESCRIPTION", "BATES"),
                ("A", "INVENTED CLINIC RECORDS", "RC-0001"),
                ("B", "INVENTED BILLS", "RC-0002"),
            )
        ):
            for c, text in enumerate(cells):
                t.cell(r, c).text = text
    kit.bold(doc, "VERIFICATION")
    doc.add_paragraph("I have read the foregoing responses and know their contents; they are true.")
    doc.save(str(path))
    return path


OBJ = "Responding Party objects to this request as vague and overbroad."


def _rfp_answers() -> dict[int, list[str]]:
    return {
        1: [OBJ, "Without waiving these objections, Responding Party will produce Exhibit A."],
        2: ["Responding Party will produce the documents in Exhibits A and B."],
        3: [OBJ, "Responding Party has no responsive documents."],
    }


def _read(path: Path) -> responses.Responses:
    got = responses.read_docx(path)
    assert not isinstance(got, Unread), got
    return got


def test_response_items_carry_request_objections_answer_and_cites(tmp_path: Path) -> None:
    rs = _read(_response_file(tmp_path / "r.docx", _rfp_answers(), label=SROG))
    assert rs.type == "responses_to_special_interrogatories" and not rs.amended
    assert rs.numbers == [1, 2, 3]
    one, two, three = rs.items
    assert one.request == "Produce each invented record about topic 1."
    assert one.objections == (OBJ,)
    assert one.answer == ("Without waiving these objections, Responding Party will produce Exhibit A.",)
    assert one.cites == ("A",) and two.cites == ("A", "B") and three.cites == ()
    assert two.objections == () and two.answered
    assert one.head_id is not None and len(one.request_ids) == 2
    assert rs.index == ()


def test_response_heading_words_on_its_own_line(tmp_path: Path) -> None:
    answers = {1: [OBJ, "Responding Party answers: invented answer."], 2: ["Invented answer two."]}
    rs = _read(_response_file(tmp_path / "r.docx", answers, inline=True))
    assert rs.items[0].objections == (OBJ,)
    assert rs.items[0].answer == ("Responding Party answers: invented answer.",)
    assert rs.items[1].answer == ("Invented answer two.",) and rs.items[1].objections == ()


def test_an_answer_that_only_uses_the_word_object_is_no_objection(tmp_path: Path) -> None:
    """The reader and the change check share one objection test (``vocab.OBJECTION``).
    FALSIFIER: split on the bare word "object" and answer 1 reads as the firm's
    objection, so a change to it holds or never comes."""
    answers = {
        1: ["(a) An invented falling object struck the invented shelf.", "(b) Nothing else fell."],
        2: ["Responding Party does not object and answers: invented answer two."],
        3: ["Responding Party further objects that the invented request is vague.", "Invented answer three."],
        4: ["Objections: the invented request is compound.", "Invented answer four."],
    }
    rs = _read(_response_file(tmp_path / "r.docx", answers))
    assert [len(x.objections) for x in rs.items] == [0, 0, 1, 1]
    assert rs.items[0].answer == tuple(answers[1]) and rs.items[1].answer == tuple(answers[2])
    from jobs.drafting.paper import vocab

    for text in (answers[1][0], answers[2][0]):  # the same test in the change check
        assert not vocab.objects(text)


def test_rfp_response_index_before_the_closing(tmp_path: Path) -> None:
    rs = _read(
        _response_file(
            tmp_path / "r.docx",
            _rfp_answers(),
            title="PLAINTIFF'S RESPONSES TO REQUESTS FOR PRODUCTION, SET ONE",
            label=RFP,
            index="lines",
        )
    )
    assert rs.type == "responses_to_requests_for_production"
    assert [(r.letter, r.title) for r in rs.index] == [("A", "INVENTED CLINIC RECORDS"), ("B", "INVENTED BILLS")]
    assert rs.index[0].lines == ("1. clinic notes.pdf (Request Nos. 1, 2)",)


def test_rfp_response_index_as_a_table(tmp_path: Path) -> None:
    rs = _read(
        _response_file(
            tmp_path / "r.docx",
            _rfp_answers(),
            title="PLAINTIFF'S RESPONSES TO REQUESTS FOR PRODUCTION, SET ONE",
            label=RFP,
            index="table",
        )
    )
    assert [(r.letter, r.title, r.lines) for r in rs.index] == [
        ("A", "INVENTED CLINIC RECORDS", ("RC-0001",)),
        ("B", "INVENTED BILLS", ("RC-0002",)),
    ]


def _index_alone(path: Path) -> Path:
    doc = Document()
    doc.add_paragraph("Alex Example, Esq. (SBN 000001)")
    doc.add_paragraph("EXAMPLE LAW GROUP")
    kit.bold(doc, "INDEX OF EXHIBITS")
    doc.add_paragraph("EXHIBIT A: INVENTED CLINIC RECORDS")
    doc.add_paragraph("1. clinic notes.pdf")
    doc.add_paragraph("EXHIBIT B - INVENTED BILLS")
    doc.save(str(path))
    return path


def test_index_filed_alone(tmp_path: Path) -> None:
    rs = _read(_index_alone(tmp_path / "i.docx"))
    assert rs.type == responses.INDEX_ONLY and rs.is_index
    assert [(r.letter, r.title, r.lines) for r in rs.index] == [
        ("A", "INVENTED CLINIC RECORDS", ("1. clinic notes.pdf",)),
        ("B", "INVENTED BILLS", ()),
    ]


AMENDED_TITLE = "DEFENDANT'S AMENDED RESPONSES TO SPECIAL INTERROGATORIES, SET ONE"


def test_amended_response_answers_rising_numbers_only(tmp_path: Path) -> None:
    rs = _read(kit.response_docx(tmp_path / "a.docx", numbers=[2, 5], title=AMENDED_TITLE))
    assert rs.amended and rs.numbers == [2, 5]
    fall = responses.read_docx(kit.response_docx(tmp_path / "f.docx", numbers=[5, 2], title=AMENDED_TITLE))
    assert isinstance(fall, Unread) and "a repeat or a fall" in fall.why


def test_subset_and_carry_over(tmp_path: Path) -> None:
    prior = _read(kit.response_docx(tmp_path / "p.docx", n=6))
    sub = responses.subset(prior, [5, 2, 5])
    assert sub.amended and sub.numbers == [2, 5]
    with pytest.raises(responses.NotAnswered) as e:
        responses.subset(prior, [2, 9])
    assert e.value.numbers == ["9"]
    answers = {
        2: [
            "Responding Party objects to this interrogatory as vague and overbroad.",
            "Without waiving these objections, Responding Party answers: invented answer 2.",
        ],
        5: ["Responding Party answers further: a new invented answer."],
    }
    amended = _read(_response_file(tmp_path / "a.docx", answers, title=AMENDED_TITLE))
    assert responses.carry_over(prior, amended) == ["2"]
    with pytest.raises(responses.NotAnswered):
        responses.carry_over(amended, prior)


def test_heading_one_off_its_request_is_unread(tmp_path: Path) -> None:
    got = responses.read_docx(kit.response_docx(tmp_path / "r.docx", wrong_head=4))
    assert isinstance(got, Unread) and "response heading No. 4 under item 3" in got.why


def test_a_set_holds_no_responses(tmp_path: Path) -> None:
    got = responses.read_docx(kit.set_docx(tmp_path / "s.docx", kit.SetSpec(n=3, declaration=False)))
    assert isinstance(got, Unread) and got.region == "type"


# ---- form interrogatory responses: dotted numbers ----------------------------------------------

FROG_TITLE = "PLAINTIFF'S RESPONSES TO FORM INTERROGATORIES, SET ONE"
FROG = "FORM INTERROGATORY"


def _frog_answers(*keys: str) -> dict[str, list[str]]:
    return {k: [f"Invented answer for form {k}."] for k in keys}


def test_form_responses_read_dotted_numbers_with_gaps(tmp_path: Path) -> None:
    rs = _read(_response_file(tmp_path / "f.docx", _frog_answers("1.1", "2.1", "2.5", "2.10", "4.1"), FROG_TITLE, FROG))
    assert rs.type == "responses_to_form_interrogatories"
    assert rs.keys == ["1.1", "2.1", "2.5", "2.10", "4.1"]
    assert rs.items[1].number == 2 and rs.items[1].sub == 1
    assert rs.items[3].request == "Produce each invented record about topic 2.10."
    assert rs.items[3].answer == ("Invented answer for form 2.10.",)
    assert responses.subset(rs, ["4.1", "2.1"]).keys == ["2.1", "4.1"]


def test_bare_interrogatory_dotted_under_a_form_title(tmp_path: Path) -> None:
    path = _response_file(tmp_path / "f.docx", _frog_answers("1.1", "3.2"), FROG_TITLE, "INTERROGATORY")
    rs = _read(path)
    assert rs.type == "responses_to_form_interrogatories" and rs.keys == ["1.1", "3.2"]
    assert responses_rehearse.compare(path).agrees


def test_form_label_names_the_type_without_a_title(tmp_path: Path) -> None:
    rs = _read(_response_file(tmp_path / "f.docx", _frog_answers("1.1"), "PLAINTIFF'S RESPONSES, SET ONE", FROG))
    assert rs.type == "responses_to_form_interrogatories"


@pytest.mark.parametrize(("keys", "why"), [(("2.5", "2.1"), "a repeat or a fall"), (("2.1", "2.1"), "a repeat")])
def test_form_numbers_that_fall_or_repeat_are_unread(tmp_path: Path, keys: tuple[str, str], why: str) -> None:
    doc = Document()
    kit.caption(doc, FROG_TITLE, "ONE", responding=True)
    for k in keys:
        kit.bold(doc, f"{FROG} NO. {k}:")
        doc.add_paragraph("Invented request.")
        kit.bold(doc, f"RESPONSE TO {FROG} NO. {k}:")
        doc.add_paragraph("Invented answer.")
    doc.save(str(tmp_path / "f.docx"))
    got = responses.read_docx(tmp_path / "f.docx")
    assert isinstance(got, Unread) and why in got.why


def test_form_heading_naming_another_subpart_is_unread(tmp_path: Path) -> None:
    doc = Document()
    kit.caption(doc, FROG_TITLE, "ONE", responding=True)
    kit.bold(doc, f"{FROG} NO. 2.1:")
    doc.add_paragraph("Invented request.")
    kit.bold(doc, f"RESPONSE TO {FROG} NO. 2.2:")
    doc.add_paragraph("Invented answer.")
    doc.save(str(tmp_path / "f.docx"))
    got = responses.read_docx(tmp_path / "f.docx")
    assert isinstance(got, Unread) and "response heading No. 2.2 under item 2.1" in got.why


def test_a_dotted_reference_in_a_whole_numbered_paper_changes_nothing(tmp_path: Path) -> None:
    answers = {1: ["Form Interrogatory No. 2.1 asks the same; invented answer."], 2: ["Invented answer two."]}
    rs = _read(_response_file(tmp_path / "r.docx", answers))
    assert rs.type == "responses_to_special_interrogatories" and rs.keys == ["1", "2"]


def test_form_label_on_special_whole_numbers_is_still_a_type_conflict(tmp_path: Path) -> None:
    got = responses.read_docx(_response_file(tmp_path / "r.docx", _frog_answers("1.1"), title=FROG_TITLE, label=SROG))
    assert isinstance(got, Unread) and "type_conflict" in got.why


# ---- the request text and the missing heading --------------------------------------------------


def test_request_text_drops_the_colon_left_outside_the_label(tmp_path: Path) -> None:
    """The label in Word's numbering, its colon typed in the paragraph."""
    doc = Document()
    kit.caption(doc, "DEFENDANT'S RESPONSES TO SPECIAL INTERROGATORIES, SET ONE", "ONE", responding=True)
    nid = kit.add_numbering(doc, f"{SROG} NO. %1")
    for n in (1, 2):
        kit.number(doc.add_paragraph(f": Produce each invented record about topic {n}."), nid)
        kit.bold(doc, f"RESPONSE TO {SROG} NO. {n}:")
        doc.add_paragraph(f"Invented answer {n}.")
    doc.save(str(tmp_path / "r.docx"))
    rs = _read(tmp_path / "r.docx")
    assert [r.request for r in rs.items] == [
        "Produce each invented record about topic 1.",
        "Produce each invented record about topic 2.",
    ]
    assert responses.drop_label("SPECIAL INTERROGATORY NO. 3 : Invented.") == "Invented."


def test_last_item_without_its_response_heading(tmp_path: Path) -> None:
    answers = {
        2: ["Invented answer two."],
        5: [OBJ, "Without waiving these objections, Responding Party will produce Exhibit A."],
    }
    rs = _read(_response_file(tmp_path / "a.docx", answers, title=AMENDED_TITLE, headless_last=True))
    two, five = rs.items
    assert not two.heading_missing and five.heading_missing and five.head_id is None
    assert five.request == "Produce each invented record about topic 5."
    assert five.objections == (OBJ,)
    assert five.answer == ("Without waiving these objections, Responding Party will produce Exhibit A.",)
    assert five.cites == ("A",) and len(five.cite_ids) == 1


def test_last_item_without_heading_or_response_stays_unread(tmp_path: Path) -> None:
    got = responses.read_docx(
        _response_file(tmp_path / "a.docx", {2: ["Invented answer two."], 5: []}, AMENDED_TITLE, headless_last=True)
    )
    assert isinstance(got, Unread) and "no response after its request" in got.why


# ---- the shadow comparison ---------------------------------------------------------------------


def test_rehearse_agrees_where_both_readers_read_the_same(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _response_file(tmp_path / "srog.docx", _rfp_answers())
    _response_file(
        tmp_path / "rfp.docx",
        _rfp_answers(),
        title="PLAINTIFF'S RESPONSES TO REQUESTS FOR PRODUCTION, SET ONE",
        label=RFP,
        index="lines",
    )
    _index_alone(tmp_path / "index.docx")
    kit.response_docx(tmp_path / "amended.docx", numbers=[2, 5], title=AMENDED_TITLE)
    kit.set_docx(tmp_path / "set.docx", kit.SetSpec(n=3, declaration=False))
    assert responses_rehearse.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "rfp.docx: agree (3 items, 2 index rows)" in out
    assert "index.docx: agree (0 items, 2 index rows)" in out
    assert "amended.docx: agree (2 items, 0 index rows)" in out
    assert "set.docx: agree, both readers refuse it" in out
    assert "5 files, 5 agree, 0 not" in out


def test_rehearse_lists_disagreements_by_number_and_field_never_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _response_file(
        tmp_path / "table.docx",
        _rfp_answers(),
        title="PLAINTIFF'S RESPONSES TO REQUESTS FOR PRODUCTION, SET ONE",
        label=RFP,
        index="table",
    )
    kit.response_docx(tmp_path / "off.docx", wrong_head=4)
    assert responses_rehearse.main([str(tmp_path)]) == 1
    out = capsys.readouterr().out
    # Today's reader cannot read an index laid out as a table; the model can.
    assert "table.docx: 1 disagreement(s)" in out
    assert "index rows: the old reader has 0, the model has 2" in out
    assert "off.docx: disagree on reading it" in out
    assert "2 files, 0 agree, 2 not" in out
    for text in ("invented record", "invented answer", "CLINIC", "BILLS", "RC-000", "vague"):
        assert text not in out


def test_compare_can_fail_on_each_field(tmp_path: Path) -> None:
    """The instrument can fail: the model's items doctored one field at a time
    are each reported by number and field."""
    from dataclasses import replace

    from jobs.drafting.paper import target as old
    from jobs.drafting.revise import prior

    path = _response_file(
        tmp_path / "r.docx",
        _rfp_answers(),
        title="PLAINTIFF'S RESPONSES TO REQUESTS FOR PRODUCTION, SET ONE",
        label=RFP,
        index="lines",
    )
    doc, rs = old.read(prior.docx_to_md(path)), _read(path)
    assert responses_rehearse._compare_items(doc, rs) == [] and responses_rehearse._compare_index(doc, rs) == []
    a, b, c = rs.items
    doctored = replace(
        rs,
        items=(replace(a, request="another request"), replace(b, cites=("C",)), replace(c, objections=(), answer=())),
        index=(rs.index[1], rs.index[0]),
    )
    assert responses_rehearse._compare_items(doc, doctored) == [
        "item 1: request text",
        "item 2: cites",
        "item 3: answer presence",
    ]
    assert responses_rehearse._compare_index(doc, doctored) == [
        "index row 1: letter",
        "index row 1: title",
        "index row 2: letter",
        "index row 2: title",
    ]
    assert responses_rehearse._compare_items(doc, replace(rs, items=rs.items[:2])) == [
        "item numbers: only the old reader has ['3'], only the model has []"
    ]
