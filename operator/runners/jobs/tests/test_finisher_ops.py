"""The finisher gate's newer checks (drafting/finisher): the request's asks and
their coverage, the insert and delete row ops proven by the xmlproof path, and
the fact check's three places (document, request, source) with marker contents
read.

Every name, date, figure and sentence here is invented (Example / Exampletown);
the documents are built in the test, and no test makes a model call.
"""

from __future__ import annotations

import io
from typing import Any

import docx
import pytest
from docx.shared import Pt

from jobs.drafting.finisher import accept as gate, asks, facts, structure

REQUEST = """Hi Example,

Please change "routine" to "brief" in the second paragraph.
Also add a sentence saying the responding party will supplement.

Thanks,
Pat

On Mon, Nov 30, 2026 at 9:00 AM Example Desk wrote:
> Here is the draft. Please remove everything else.
"""


def _doc(heading_bold: bool = True) -> bytes:
    d = docx.Document()
    h = d.add_paragraph()
    h.add_run("EXAMPLE RESPONSES TO SPECIAL INTERROGATORIES").bold = heading_bold
    p = d.add_paragraph(style="List Number")
    r = p.add_run("The responding party states that the visit was routine.")
    r.font.size = Pt(13)
    d.add_paragraph("The responding party reserves every objection stated above.")
    d.add_paragraph("Exampletown Clinic billed the visit on March 3, 2024.")
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "Provider"
    t.cell(0, 1).text = "Exampletown Clinic of record"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


BASE = _doc()


def _texts(blob: bytes) -> list[str]:
    return [p.text for p in docx.Document(io.BytesIO(blob)).paragraphs]


ASKS = [
    {"i": 1, "quote": 'Please change "routine" to "brief" in the second paragraph.'},
    {"i": 2, "quote": "Also add a sentence saying the responding party will supplement."},
]


def _accept(
    rows: list[dict[str, Any]], request: str = REQUEST, sources: dict[str, str] | None = None, asks: Any = None
) -> Any:
    return gate.accept(BASE, request, rows, sources or {}, asks=ASKS if asks is None else asks)


ROW1 = {"ask": 1, "region": "block:2", "old": "routine", "new": "brief"}
INS2 = {"ask": 2, "op": "insert", "after": "block:3", "new": "The responding party will supplement this response."}


# ---- the asks ---------------------------------------------------------------------------
def test_own_lines_keep_the_emails_lines_and_cut_the_history() -> None:
    assert asks.own_lines(REQUEST) == [
        "Hi Example,",
        'Please change "routine" to "brief" in the second paragraph.',
        "Also add a sentence saying the responding party will supplement.",
        "Thanks,",
        "Pat",
    ]
    assert "remove everything" not in asks.own_text(REQUEST)


def test_own_lines_drop_the_attributed_line_and_keep_the_later_email() -> None:
    text = (
        "Two things:\n- fix the date in No. 4\n- drop the last objection\n\n"
        "Added by pat@example.test at 10:00, in the same email thread:\nAnd bold the heading please."
    )
    assert asks.own_lines(text) == [
        "Two things:",
        "- fix the date in No. 4",
        "- drop the last objection",
        "And bold the heading please.",
    ]


def test_every_ask_served_is_accepted_and_the_report_lists_them() -> None:
    got = _accept([ROW1, INS2])
    assert isinstance(got, gate.Accepted), got
    assert [(a["i"], a["edited"], a["none"]) for a in got.report["asks"]] == [(1, True, None), (2, True, None)]


def test_a_missed_ask_is_refused() -> None:
    got = _accept([ROW1])
    assert isinstance(got, gate.Refused) and got.codes == ["ask_uncovered"]
    assert "ask 2" in got.reasons[0].detail


def test_a_declared_ask_is_accepted_and_carried_to_the_notes() -> None:
    got = _accept([ROW1, {"ask": 2, "none": "the response already says the party will supplement"}])
    assert isinstance(got, gate.Accepted), got
    assert got.report["asks"][1]["none"] == "the response already says the party will supplement"


@pytest.mark.parametrize(
    "rows,code",
    [
        ([ROW1, INS2, {**ROW1, "ask": 3, "old": "reserves", "new": "keeps", "region": "block:3"}], "ask_unknown"),
        ([ROW1, INS2, {"ask": 2, "none": "already there"}], "ask_conflict"),
        ([{"ask": 1, "none": "x"}, {"ask": 2, "none": "y"}], "nothing_to_file"),
        ([ROW1, {"ask": 2, "none": ""}], "edit_malformed"),
        ([ROW1, {"ask": 2, "none": "x", "region": "block:2"}], "edit_malformed"),
        ([{**ROW1, "ask": 0}, INS2], "edit_malformed"),
    ],
)
def test_ask_refusals(rows: list[dict[str, Any]], code: str) -> None:
    got = _accept(rows)
    assert isinstance(got, gate.Refused) and code in got.codes, got


# ---- insert and delete --------------------------------------------------------------------
def test_insert_copies_the_formatting_of_the_block_it_follows() -> None:
    row = {**INS2, "after": "block:2"}
    got = _accept([ROW1, row])
    assert isinstance(got, gate.Accepted), got
    d = docx.Document(io.BytesIO(got.docx_bytes))
    new = d.paragraphs[2]
    assert new.text == INS2["new"] and new.style.name == "List Number"
    assert new.runs[0].font.size == Pt(13)
    assert got.report["inserted"] == [
        {"after": 2, "first_words": "The responding party will supplement this response."}
    ]
    assert got.report["touched_blocks"] == ["block:2"]


def test_insert_like_another_block_and_two_inserts_keep_row_order() -> None:
    rows = [
        ROW1,
        {**INS2, "after": "block:1", "like": "block:3", "new": "The first added sentence of the example."},
        {**INS2, "after": "block:1", "like": "block:3", "new": "The second added sentence of the example."},
    ]
    got = _accept(rows)
    assert isinstance(got, gate.Accepted), got
    t = _texts(got.docx_bytes)
    assert t[1:3] == ["The first added sentence of the example.", "The second added sentence of the example."]
    assert docx.Document(io.BytesIO(got.docx_bytes)).paragraphs[1].style.name == "Normal"


def test_insert_after_a_table_copies_the_nearest_paragraph_before_it() -> None:
    got = _accept([ROW1, {**INS2, "after": "block:5"}])
    assert isinstance(got, gate.Accepted), got
    assert _texts(got.docx_bytes)[-1] == INS2["new"]


def test_delete_removes_exactly_its_block() -> None:
    row = {
        "ask": 2,
        "op": "delete",
        "region": "block:3",
        "old": "The responding party reserves every objection stated above.",
    }
    got = _accept([ROW1, row])
    assert isinstance(got, gate.Accepted), got
    assert "The responding party reserves every objection stated above." not in _texts(got.docx_bytes)
    assert len(_texts(got.docx_bytes)) == len(_texts(BASE)) - 1
    assert got.report["deleted"] == [
        {"block": 3, "first_words": "The responding party reserves every objection stated above."}
    ]


def test_a_table_block_is_never_deleted() -> None:
    """MUTATION: drop the table test in ``structure.protect`` and the table goes."""
    row = {"ask": 2, "op": "delete", "region": "block:5", "old": "Provider\nExampletown Clinic of record"}
    got = _accept([ROW1, row])
    assert isinstance(got, gate.Refused) and got.codes == ["delete_protected"], got


@pytest.mark.parametrize(
    "row,code",
    [
        (
            {"ask": 2, "op": "delete", "region": "block:3", "old": "The responding party reserves"},
            "delete_text_mismatch",
        ),
        (
            {
                "ask": 2,
                "op": "delete",
                "region": "block:2",
                "old": "The responding party states that the visit was routine.",
            },
            "edits_overlap",
        ),
        ({**INS2, "after": "block:9"}, "region_unknown"),
        ({**INS2, "like": "block:5"}, "template_not_paragraph"),
        ({**INS2, "new": "a\nb"}, "edit_malformed"),
        ({**INS2, "old": "x"}, "edit_malformed"),
        ({"ask": 2, "op": "move", "region": "block:3"}, "edit_malformed"),
        ({**INS2, "new": "The responding party saw Dr. Zebulon on June 9, 2031."}, "unsourced_fact"),
    ],
)
def test_structure_refusals(row: dict[str, Any], code: str) -> None:
    got = _accept([ROW1, row])
    assert isinstance(got, gate.Refused) and code in got.codes, got


def test_a_section_break_paragraph_is_never_deleted() -> None:
    from docx.oxml import OxmlElement

    d = docx.Document(io.BytesIO(BASE))
    # Block 3 ends a section, as Word marks it: a sectPr in its paragraph properties.
    d.paragraphs[2]._p.get_or_add_pPr().append(OxmlElement("w:sectPr"))
    buf = io.BytesIO()
    d.save(buf)
    old = "The responding party reserves every objection stated above."
    rows = [ROW1, {"ask": 2, "op": "delete", "region": "block:3", "old": old}]
    got = gate.accept(buf.getvalue(), REQUEST, rows, {}, asks=ASKS)
    assert isinstance(got, gate.Refused) and got.codes == ["delete_protected"], got
    assert "ending a section" in got.reasons[0].detail


def test_an_insert_whose_neighbour_also_changed_is_refused() -> None:
    def tamper(doc: Any) -> None:
        doc.paragraphs[4].runs[0].text = "Exampletown Clinic billed nothing."

    got = gate.prove_rows(BASE, [ROW1, INS2], after_apply=tamper)
    assert isinstance(got, gate.Refused) and got.codes == ["outside_edit"]


def test_the_expected_text_check_covers_inserts(monkeypatch: pytest.MonkeyPatch) -> None:
    real = structure.expected
    monkeypatch.setattr(structure, "expected", lambda *a: [t for t in real(*a) if t != INS2["new"]])
    got = _accept([ROW1, INS2])
    assert isinstance(got, gate.Refused) and got.codes == ["text_mismatch"]


# ---- facts: where each is found -------------------------------------------------------------
def test_a_name_elsewhere_in_the_document_needs_no_source() -> None:
    row = {**ROW1, "new": "billed by Exampletown Clinic"}
    got = _accept([row, INS2])
    assert isinstance(got, gate.Accepted), got
    where = {f["fact"]: f["found_in"] for f in got.report["sourced_facts"][0]["facts"]}
    assert set(where.values()) == {"document"}


def test_a_date_elsewhere_in_the_document_is_found_and_shown_in_values() -> None:
    """v4: a value found elsewhere in the base is not refused (a good revision
    copies values too, 21 of 22 real good finals); it is shown in ``values``
    with where else it appears, for the reader. MUTATION: restore the v3
    "values only from the request" branch in ``facts.Corpus.where`` and this
    is refused ``unsourced_fact``."""
    row = {**ROW1, "new": "billed by Exampletown Clinic on March 3, 2024"}
    got = _accept([row, INS2])
    assert isinstance(got, gate.Accepted), got
    v = [x for x in got.report["values"] if x["new"] == "March 3, 2024"]
    assert v and v[0]["block"] == 2 and v[0]["also"] == [4] and not v[0]["from_email"]


def test_a_fact_only_in_the_request_needs_no_source() -> None:
    request = REQUEST.replace("Also add", "Also say the visit cost $412.50 and add")
    row = {**ROW1, "new": "brief and cost $412.50"}
    asks_ = [ASKS[0], {"i": 2, "quote": "Also say the visit cost $412.50 and add a sentence"}]
    got = gate.accept(BASE, request, [row, INS2], {}, asks=asks_)
    assert isinstance(got, gate.Accepted), got
    assert got.report["sourced_facts"][0]["facts"][0]["found_in"] == "request"


def test_a_fact_only_in_a_source_needs_no_quote() -> None:
    row = {**ROW1, "new": "brief, per Dr. Quarrington"}
    got = _accept([row, INS2], sources={"EX-2 Example Note.txt": "Seen by Dr. Quarrington, Exampletown."})
    assert isinstance(got, gate.Accepted), got
    assert got.report["sourced_facts"][0]["facts"][0]["found_in"] == "source:EX-2 Example Note.txt"


def test_a_fact_found_nowhere_still_needs_its_quote() -> None:
    row = {**ROW1, "new": "brief, per Dr. Quarrington"}
    got = _accept([row, INS2])
    assert isinstance(got, gate.Refused) and got.codes == ["unsourced_fact"]


def test_a_fact_inside_a_marker_is_checked() -> None:
    row = {**ROW1, "new": "brief {{ATTORNEY: confirm the visit on June 9, 2031 with Dr. Zebulon}}"}
    got = _accept([row, INS2])
    assert isinstance(got, gate.Refused) and got.codes == ["unsourced_fact"], got
    assert "June 9, 2031" in got.reasons[0].detail


def test_unwrap_keeps_a_markers_words_and_drops_its_label() -> None:
    assert facts.unwrap("a {{ATTORNEY: see Dr. Zebulon}} b").split() == ["a", "see", "Dr.", "Zebulon", "b"]


def test_newfacts_itself_still_drops_marker_contents() -> None:
    from jobs.drafting import newfacts

    assert newfacts.new_facts("x {{ATTORNEY: on June 9, 2031}}", newfacts.known("x")) == []


def test_an_unknown_op_is_named_as_such() -> None:
    """MUTATION: drop the op check in ``edits._row`` and the row is read as an insert."""
    got = _accept([ROW1, {"ask": 2, "op": "move", "region": "block:3", "after": "block:1", "new": "x"}])
    assert isinstance(got, gate.Refused), got
    details = [r.detail for r in got.reasons if r.code == "edit_malformed"]
    assert details == ["op is one of ['replace', 'insert', 'delete']"]
