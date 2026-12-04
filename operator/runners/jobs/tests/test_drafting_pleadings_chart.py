"""The pleadings and parties chart (``pleadings_chart``): every value checked by
code on its cited page, the ledger, the firm's own chart file, and the job.

Every name, date and court paper here is invented. The design's chart risks
(section 8) and its chart example (section 9, example 1) are each a test.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
from pathlib import Path

import docx
import pytest
import yaml
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

from drafting_testkit import ScriptedClient, make_inputs, make_job, seat_with
from jobs_testkit import PRICING, make_pdf
from jobs import firmbase
from jobs.drafting import library_pick
from jobs.drafting.firm import DraftingConfigError
from jobs.drafting.outcome import DraftingFailed
from jobs.filing import full_name
from jobs.drafting import chart_base, chart_rows, charts, memo_base
from jobs.drafting.pleadings import check, ledger, read as read_mod
from jobs.drafting.run import DraftingRun
from jobs.litigation.tools import ReadIncomplete

CLS = "pleadings_chart"
D = dt.date

# ---- Example 1's file (invented) ------------------------------------------------
COMPLAINT_TEXT = (
    "Harbor Law\nM. Ortiz\nAttorneys for Plaintiff Dana Vale\nFILED\nMar 04 2025\n"
    "SUPERIOR COURT OF THE STATE OF CALIFORNIA\nDana Vale, Plaintiff,\nv.\n"
    "Roe Corp and Does 1 to 20, Defendants.\nCOMPLAINT FOR DAMAGES"
)
COMPLAINT_P2 = "FIRST CAUSE OF ACTION\n(Negligence)\nSECOND CAUSE OF ACTION\n(Premises Liability)"
CROSS_TEXT = (
    "Coast Defense LLP\nJ. Reyes\nAttorneys for Defendant and Cross-Complainant Roe Corp\nENDORSED FILED\n06/02/2025\n"
    "Roe Corp, Cross-Complainant,\nv.\nKell Builders and Roes 1 through 10, Cross-Defendants.\n"
    "ROE CORP'S CROSS-COMPLAINT FOR INDEMNITY\nFIRST CAUSE OF ACTION\n(Equitable Indemnity)"
)
DOE_TEXT = (
    "Harbor Law\nM. Ortiz\nAttorneys for Plaintiff Dana Vale\nFILED 8/11/2025\nAMENDMENT TO COMPLAINT\n"
    "Plaintiff Dana Vale, having designated a defendant by the fictitious name Doe 1,\n"
    "and having discovered the true name of that defendant to be Kell Builders, amends the complaint."
)
TEXTS = {
    1: f"[p.1]\n{COMPLAINT_TEXT}\n[p.2]\n{COMPLAINT_P2}",
    2: f"[p.1]\n{CROSS_TEXT}",
    3: f"[p.1]\n{DOE_TEXT}",
}


def _n(name: str, doc: int, page: int = 1) -> dict:
    return {"name": name, "doc": doc, "page": page}


def _raw() -> dict:
    """What a read of Example 1's file records (the model's half)."""
    return {
        "pleadings": [
            {
                "title": "COMPLAINT FOR DAMAGES",
                "doc": 1,
                "page": 1,
                "filed": {"date": "2025-03-04", "doc": 1, "page": 1},
                "filed_by": [_n("Dana Vale", 1)],
                "against": [_n("Roe Corp", 1), _n("Does 1 to 20", 1)],
                "causes": ["Negligence", "Premises Liability"],
            },
            {
                "title": "ROE CORP'S CROSS-COMPLAINT FOR INDEMNITY",
                "doc": 2,
                "page": 1,
                "filed": {"date": "2025-06-02", "doc": 2, "page": 1},
                "filed_by": [_n("Roe Corp", 2)],
                "against": [_n("Kell Builders", 2), _n("Roes 1 through 10", 2)],
                "causes": ["Equitable Indemnity"],
            },
            {
                "title": "AMENDMENT TO COMPLAINT",
                "doc": 3,
                "page": 1,
                "filed": {"date": "2025-08-11", "doc": 3, "page": 1},
                "filed_by": [_n("Dana Vale", 3)],
                "doe": {"fictitious_name": "Doe 1", "true_name": "Kell Builders", "doc": 3, "page": 1},
            },
        ],
        "counsel": [
            {"party": "Dana Vale", "firm": "Harbor Law", "attorney": "M. Ortiz", "paper": "pleading",
             "date": "2025-03-04", "doc": 1, "page": 1},
            {"party": "Roe Corp", "firm": "Coast Defense LLP", "attorney": "J. Reyes", "paper": "pleading",
             "date": "2025-06-02", "doc": 2, "page": 1},
        ],
    }  # fmt: skip


def _ledger(raw: dict | None = None, texts: dict | None = None, stamp=None) -> ledger.Ledger:
    return ledger.build(check.checked(raw or _raw(), texts or TEXTS, stamp))


# ---- Section 9, example 1 -------------------------------------------------------
def test_example_1_the_chart_has_each_pleading_and_each_party_with_counsel_now():
    t = chart_rows.tables(_ledger())
    assert t.pleadings[1:] == [
        ["COMPLAINT FOR DAMAGES", "3/4/2025", "Dana Vale", "Roe Corp; Does 1 to 20", "Negligence; Premises Liability"],
        ["ROE CORP'S CROSS-COMPLAINT FOR INDEMNITY", "6/2/2025", "Roe Corp", "Kell Builders; Roes 1 through 10",
         "Equitable Indemnity"],
        ["AMENDMENT TO COMPLAINT", "8/11/2025", "Dana Vale", "Kell Builders", "Names Kell Builders as Doe 1"],
    ]  # fmt: skip
    nf = chart_rows.NOT_FOUND
    assert t.parties[1:] == [
        ["Dana Vale", "Plaintiff", "Harbor Law", "M. Ortiz"],
        ["Roe Corp", "Defendant", "Coast Defense LLP", "J. Reyes"],
        ["Kell Builders (named by Doe amendment (Doe 1))", "Defendant", nf, nf],
        ["Roe Corp", "Cross-Complainant", "Coast Defense LLP", "J. Reyes"],
        ["Kell Builders", "Cross-Defendant", nf, nf],
    ]
    # Each value not found is named once, though Kell Builders has two rows.
    assert t.missing == ["Kell Builders: counsel firm", "Kell Builders: attorney"]


# ---- Section 8: Doe amendment -----------------------------------------------------
def test_a_doe_amendment_is_a_pleading_row_and_its_true_name_a_party_named_by_it():
    led = _ledger()
    assert [p.kind for p in led.pleadings] == [check.COMPLAINT, check.CROSS, check.DOE_AMENDMENT]
    kell = [p for p in led.parties if p.name == "Kell Builders" and p.role == ledger.DEFENDANT]
    assert kell and kell[0].how.startswith(ledger.NAMED_BY_DOE)
    # The Doe range the complaint sues is never a party of its own; "Roe Corp" is no Roe.
    assert not any(ledger.fictitious(p.name) for p in led.parties)
    assert "Roe Corp" in {p.name for p in led.parties}


def test_a_paper_naming_the_fictitious_name_is_read_as_the_true_one():
    raw = _raw()
    raw["counsel"].append(
        {"party": "Doe 1", "firm": "Kell Counsel LLP", "attorney": "P. Lund", "paper": "notice_of_appearance",
         "date": "2025-09-01", "doc": 4, "page": 1}
    )  # fmt: skip
    texts = {**TEXTS, 4: "[p.1]\nNOTICE OF APPEARANCE\nKell Counsel LLP\nP. Lund\nfor defendant Doe 1\n9/1/2025"}
    kell = [p for p in _ledger(raw, texts).parties if p.name == "Kell Builders"]
    assert {(p.firm, p.attorney) for p in kell} == {("Kell Counsel LLP", "P. Lund")}


# ---- Section 8: counsel substituted twice; an undated substitution ----------------
def _sub(firm: str, attorney: str, date: str | None, doc: int) -> dict:
    return {"party": "Dana Vale", "firm": firm, "attorney": attorney, "paper": "substitution", "date": date,
            "doc": doc, "page": 1}  # fmt: skip


def test_the_newest_dated_substitution_wins():
    raw = _raw()
    raw["counsel"] += [
        _sub("Bay Trial Group", "R. Chan", "2025-05-01", 4),
        _sub("Pine Law", "S. Moss", "2025-07-01", 5),
    ]
    texts = {
        **TEXTS,
        4: "[p.1]\nSUBSTITUTION OF ATTORNEY\nDana Vale\nBay Trial Group\nR. Chan\nDate: May 1, 2025",
        5: "[p.1]\nSUBSTITUTION OF ATTORNEY\nDana Vale\nPine Law\nS. Moss\nDate: 07/01/2025",
    }
    dana = next(p for p in _ledger(raw, texts).parties if p.name == "Dana Vale")
    assert (dana.firm, dana.attorney) == ("Pine Law", "S. Moss")


def test_an_undated_substitution_is_not_usable_and_says_so():
    raw = _raw()
    raw["counsel"].append(_sub("Pine Law", "S. Moss", None, 4))
    texts = {**TEXTS, 4: "[p.1]\nSUBSTITUTION OF ATTORNEY\nDana Vale\nPine Law\nS. Moss\nDate: ________"}
    led = _ledger(raw, texts)
    dana = next(p for p in led.parties if p.name == "Dana Vale")
    assert (dana.firm, dana.attorney) == ("Harbor Law", "M. Ortiz")
    assert any("undated substitution for Dana Vale" in n and "not usable" in n for n in led.notes)


def test_a_date_the_paper_does_not_carry_is_no_date():
    raw = _raw()
    raw["counsel"].append(_sub("Pine Law", "S. Moss", "2025-12-01", 4))
    texts = {**TEXTS, 4: "[p.1]\nSUBSTITUTION OF ATTORNEY\nDana Vale\nPine Law\nS. Moss"}
    dana = next(p for p in _ledger(raw, texts).parties if p.name == "Dana Vale")
    assert dana.firm == "Harbor Law"


def test_two_papers_of_one_date_naming_different_counsel_settle_nothing():
    rows = [
        check.Counsel("Dana Vale", "Pine Law", "S. Moss", "substitution", D(2025, 7, 1), 4),
        check.Counsel("Dana Vale", "Bay Trial Group", "R. Chan", "substitution", D(2025, 7, 1), 5),
    ]
    now, why = ledger.counsel_now(rows)
    assert now is None and "name different counsel" in why


# ---- Section 8: a cross-complaint on a party not yet appearing --------------------
def test_a_cross_defendant_with_no_counsel_paper_prints_not_found_and_asks_nothing():
    t = chart_rows.tables(_ledger())
    row = next(r for r in t.parties if r[0] == "Kell Builders")
    assert row[2:] == [chart_rows.NOT_FOUND, chart_rows.NOT_FOUND]
    assert not any("?" in x for x in t.missing)


# ---- Section 8: same party, two spellings ------------------------------------------
def test_two_spellings_merge_only_by_the_close_name_rule_and_the_merge_is_recorded():
    raw = _raw()
    raw["pleadings"][1]["filed_by"] = [_n("Roe Crop", 2)]
    texts = {**TEXTS, 2: TEXTS[2].replace("Roe Corp, Cross-Complainant", "Roe Crop, Cross-Complainant")}
    led = _ledger(raw, texts)
    assert [p.name for p in led.parties if p.role == ledger.CROSS_COMPLAINANT] == ["Roe Corp"]
    assert any('"Roe Crop" read as "Roe Corp"' in n for n in led.notes)


def test_two_names_the_rule_does_not_join_stay_two_rows():
    raw = _raw()
    raw["pleadings"][1]["filed_by"] = [_n("Roe Holdings", 2)]
    texts = {**TEXTS, 2: TEXTS[2].replace("Roe Corp, Cross-Complainant", "Roe Holdings, Cross-Complainant")}
    names = {p.name for p in _ledger(raw, texts).parties}
    assert {"Roe Corp", "Roe Holdings"} <= names


# ---- Section 8: stamp-only filed date; a conformed copy beside an unfiled draft -----
def test_a_draft_signature_date_is_never_a_filed_date():
    raw = _raw()
    raw["pleadings"][0]["filed"] = {"date": "2025-03-01", "doc": 4, "page": 1}
    texts = {**TEXTS, 4: "[p.1]\nCOMPLAINT FOR DAMAGES\nDated: March 1, 2025\nHarbor Law"}
    led = _ledger(raw, texts)
    complaint = next(p for p in led.pleadings if p.kind == check.COMPLAINT)
    assert complaint.filed is None
    assert "COMPLAINT FOR DAMAGES: filed date" in led.missing


def test_the_conformed_copy_carries_the_filed_date_and_the_draft_beside_it_does_not():
    raw = _raw()
    texts = {**TEXTS, 4: "[p.1]\nCOMPLAINT FOR DAMAGES (draft)\nDated: March 1, 2025"}
    assert _ledger(raw, texts).pleadings[0].filed == D(2025, 3, 4)


def test_a_date_read_off_the_page_image_stands_only_when_a_second_read_agrees():
    raw = _raw()
    raw["pleadings"][0]["filed"] = {"date": "2025-03-04", "doc": 1, "page": 1, "from_image": True}
    texts = {**TEXTS, 1: TEXTS[1].replace("FILED\nMar 04 2025\n", "")}
    seen: list = []

    def agree(doc, page):
        seen.append((doc, page))
        return "2025-03-04"

    def filed(stamp):
        return next(p for p in _ledger(raw, texts, stamp).pleadings if p.kind == check.COMPLAINT).filed

    assert filed(agree) == D(2025, 3, 4)
    assert seen == [(1, 1)]
    assert filed(lambda d, p: "2025-03-14") is None
    assert filed(None) is None


# ---- Values the cited page does not carry ------------------------------------------
def test_a_name_not_on_its_cited_page_is_dropped_never_printed():
    raw = _raw()
    raw["pleadings"][0]["against"].append(_n("Invented Party Inc", 1))
    led = _ledger(raw)
    assert "Invented Party Inc" not in chart_rows.tables(led).pleadings[1][3]
    assert any("against" in n for n in led.notes)


def test_causes_the_pleading_does_not_head_print_not_found():
    raw = _raw()
    raw["pleadings"][0]["causes"] = ["Negligence", "Fraud"]
    t = chart_rows.tables(_ledger(raw))
    assert t.pleadings[1][4] == chart_rows.NOT_FOUND
    assert "COMPLAINT FOR DAMAGES: causes of action" in t.missing


def test_a_paper_that_is_no_pleading_is_not_listed():
    raw = _raw()
    raw["pleadings"].append({"title": "ANSWER TO COMPLAINT", "doc": 4, "page": 1})
    texts = {**TEXTS, 4: "[p.1]\nANSWER TO COMPLAINT"}
    assert [p.title for p in _ledger(raw, texts).pleadings] == [
        "COMPLAINT FOR DAMAGES",
        "ROE CORP'S CROSS-COMPLAINT FOR INDEMNITY",
        "AMENDMENT TO COMPLAINT",
    ]


@pytest.mark.parametrize(
    ("title", "kind"),
    [
        ("COMPLAINT FOR DAMAGES", check.COMPLAINT),
        ("VERIFIED COMPLAINT", check.COMPLAINT),
        ("FIRST AMENDED COMPLAINT FOR DAMAGES", check.AMENDED_COMPLAINT),
        ("PLAINTIFF DANA VALE'S SECOND AMENDED COMPLAINT", check.AMENDED_COMPLAINT),
        ("ROE CORP'S CROSS-COMPLAINT FOR INDEMNITY", check.CROSS),
        ("FIRST AMENDED CROSS-COMPLAINT", check.AMENDED_CROSS),
        ("AMENDMENT TO COMPLAINT", check.DOE_AMENDMENT),
        ("ANSWER TO COMPLAINT", None),
        ("PROOF OF SERVICE OF SUMMONS AND COMPLAINT", None),
        ("SUMMONS ON CROSS-COMPLAINT", None),
        ("NOTICE OF MOTION TO STRIKE COMPLAINT", None),
    ],
)
def test_the_kind_of_paper_is_codes_from_its_title(title, kind):
    assert check.kind_of(title) == kind


def test_an_amended_pleading_names_the_one_it_amends_in_code():
    rows = [
        check.Pleading("COMPLAINT", check.COMPLAINT, check.COMPLAINT, 0, 1, D(2025, 1, 1)),
        check.Pleading("FIRST AMENDED COMPLAINT", check.AMENDED_COMPLAINT, check.COMPLAINT, 1, 2, D(2025, 2, 1)),
        check.Pleading("SECOND AMENDED COMPLAINT", check.AMENDED_COMPLAINT, check.COMPLAINT, 2, 3, D(2025, 3, 1)),
    ]
    check.amends(rows)
    assert [p.amends for p in rows] == [None, 0, 1]


def test_dates_in_the_forms_court_papers_write_them():
    page = "FILED 3/4/2025; 03-04-2025; March 4, 2025; Mar. 4, 2025; MAR 04 2025; 2025-03-04; 4 March 2025"
    assert check.dates_on(page) == {D(2025, 3, 4)}


def test_the_judicial_council_form_names_its_causes():
    text = "[p.3]\nCAUSE OF ACTION—General Negligence\n[p.4]\nCAUSE OF ACTION—Premises Liability"
    assert check.causes_in(text) == ["General Negligence", "Premises Liability"]


# ---- Section 8: a counsel name only in a privileged email ---------------------------
def _pulled(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    (data / "text").mkdir(parents=True)
    rows = []
    for fid, name, text in [
        ("a", "Complaint.pdf", TEXTS[1]),
        ("b", "Note from client.msg", "[p.1]\nOur new lawyer is Secretwall Partners."),
    ]:
        p = data / "text" / f"{fid}.txt"
        p.write_text(text, encoding="utf-8")
        rows.append({"id": fid, "name": name, "ext": Path(name).suffix, "text_path": str(p)})
    (data / "extracted.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    (data / "walled.json").write_text(json.dumps([{"id": "b"}]), encoding="utf-8")
    return data


def test_a_walled_email_is_not_in_the_reads_reach(tmp_path):
    data = _pulled(tmp_path)
    ctx = read_mod.PulledContext("m", read_mod.wall_passed(data), data, 1000, seat=None)
    assert [f["id"] for f in ctx.refs.values()] == ["a"]
    assert "no match" in ctx.search_text({"pattern": "Secretwall"})
    assert "Secretwall" not in ctx.list_files({"query": ""})
    assert all("Secretwall" not in t for t in read_mod.texts(ctx).values())
    assert ctx.fetch_doc({"doc": 2}) == "unknown doc number"


def test_the_read_never_fetches_from_the_seat(tmp_path):
    data = _pulled(tmp_path)

    class Run:
        job = type("J", (), {"matter_id": "m"})()
        log = staticmethod(lambda s: None)

    Run.data = data
    assert read_mod.context(Run()).seat is None


# ---- Section 8: a 2,000-file matter -------------------------------------------------
def test_a_read_that_hits_its_cap_saves_nothing(tmp_path):
    class Run:
        data = tmp_path
        doorway = None
        firm = type("F", (), {"model": staticmethod(lambda k: "m")})()

    def capped(*a, **k):
        raise ReadIncomplete("pleadings-read: 60 turns without a result")

    ctx = type("C", (), {"refs": {}})()
    with pytest.raises(ReadIncomplete):
        read_mod.read(Run(), ctx, loop=capped)
    assert not (tmp_path / read_mod.RESULT_FILE).exists()


# ---- The firm's own chart file --------------------------------------------------------
def _run(p, text, size=None, bold=False, color=None):
    r = p.add_run(text)
    if size:
        r.font.size = Pt(size)
    r.bold = bold
    if color:
        r.font.color.rgb = RGBColor.from_string(color)
    return r


def _table(d, rows: int, cols: int) -> None:
    t = d.add_table(rows=rows, cols=cols)
    t.style = "Table Grid"
    for i, row in enumerate(t.rows):
        for c in row.cells:
            _run(c.paragraphs[0], f"Other {i}", 10, i == 0)
    d.add_paragraph("")


def firm_chart(notice: bool = True) -> bytes:
    """An invented firm's own chart for another matter."""
    d = docx.Document()
    d.core_properties.author = "A Firm Person"
    d.styles["Normal"].font.name = "Times New Roman"
    title = d.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _run(title, "OTHER MATTER PLEADINGS CHART", 16, True)
    if notice:
        _run(d.add_paragraph(), "Confidential, other matter", bold=True)
    _run(d.add_paragraph(), "Matter: 999", 10)
    _run(d.add_paragraph(), "Date: 1/2/2020", 10)

    def h(text):
        _run(d.add_paragraph(style="Heading 1"), text, 13, True, "1F3864")

    h("PLEADINGS")
    _run(d.add_paragraph(), "Other matter body line.")
    _table(d, 3, 5)
    h("PARTIES")
    _run(d.add_paragraph(), "Other matter body line.")
    _table(d, 3, 4)
    d.add_paragraph("An other matter item", style="List Bullet")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _source(blob: bytes) -> firmbase.Source:
    return firmbase.Source("m", "f", "A firm chart.docx", hashlib.sha256(blob).hexdigest())


def _base(blob: bytes | None = None) -> firmbase.FirmBase:
    blob = blob if blob is not None else firm_chart()
    made, _notes = chart_base.adopt(blob, _source(blob))
    return firmbase.FirmBase.load(CLS, _source(blob), made)


def _front(base) -> chart_rows.Front:
    return chart_rows.front_of(base.slots, "2291", "12/3/2026")


def test_the_firms_chart_is_laid_and_reads_back_cell_for_cell():
    base = _base()
    t = chart_rows.tables(_ledger())
    blob, proof = memo_base.fill(base, chart_rows.markdown(t, _front(base)))
    assert not proof.lost, proof.lost
    assert chart_rows.read_back(blob, t) == []


def test_a_chart_file_with_no_notice_line_takes_none():
    base = _base(firm_chart(notice=False))
    t = chart_rows.tables(_ledger())
    blob, _proof = memo_base.fill(base, chart_rows.markdown(t, _front(base)))
    assert "CONFIDENTIAL" not in " ".join(p.text for p in docx.Document(io.BytesIO(blob)).paragraphs).upper()


def test_a_firms_notice_place_is_left_empty_never_filled_with_smds_words():
    blob = firm_chart(notice=True)
    made, notes = chart_base.adopt(blob, _source(blob))
    assert chart_base.NOTICE_LEFT_EMPTY in notes
    base = firmbase.FirmBase.load(CLS, _source(blob), made)
    assert "front.notice" not in base.slots
    out, proof = memo_base.fill(base, chart_rows.markdown(chart_rows.tables(_ledger()), _front(base)))
    assert not proof.lost, proof.lost
    text = " ".join(p.text for p in docx.Document(io.BytesIO(out)).paragraphs).upper()
    assert "PRIVILEGED" not in text and "CONFIDENTIAL" not in text and "WORK PRODUCT" not in text


def test_a_cell_that_differs_from_the_ledger_is_named_by_the_read_back():
    base = _base()
    t = chart_rows.tables(_ledger())
    blob, _proof = memo_base.fill(base, chart_rows.markdown(t, _front(base)))
    changed = chart_rows.Tables(
        [*t.pleadings[:1], [*t.pleadings[1][:1], "3/5/2025", *t.pleadings[1][2:]], *t.pleadings[2:]],
        t.parties,
        t.missing,
    )
    assert any("table 1, row 2" in x for x in chart_rows.read_back(blob, changed))


# ---- The firm's chart as a base (chart_base): a title over tables ----------------------
def representation_chart(*, font: str = "Times New Roman", author: str = "A Firm Person") -> bytes:
    """An invented firm's "chart of representation": a bold title over one 3-column
    table, no heading and no plain line anywhere (the shape Probe 1 found)."""
    d = docx.Document()
    d.core_properties.author = author
    d.core_properties.last_modified_by = author
    d.styles["Normal"].font.name = font
    _run(d.add_paragraph(), "CHART OF REPRESENTATION FOR ALL DEFS", 14, True)
    t = d.add_table(rows=4, cols=3)
    t.style = "Table Grid"
    for i, row in enumerate(t.rows):
        for c in row.cells:
            _run(c.paragraphs[0], f"Other {i}", 10, i == 0)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _titled_only() -> bytes:
    """An invented firm file with a title and a line and no table."""
    d = docx.Document()
    d.core_properties.author = d.core_properties.last_modified_by = "A Firm Person"
    _run(d.add_paragraph(), "A TITLE", bold=True)
    _run(d.add_paragraph(), "A line.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_a_title_over_one_table_is_refused_by_the_memo_plan_and_adopted_by_the_chart_plan():
    blob = representation_chart()
    with pytest.raises(DraftingFailed, match="firm_base_unfit"):
        memo_base.adopt(blob, _source(blob))
    made, notes = chart_base.adopt(blob, _source(blob))
    assert chart_base.HEADING_FROM_TITLE in notes and chart_base.PARAGRAPH_FROM_CELL in notes
    base = firmbase.FirmBase.load(CLS, _source(blob), made)
    assert {"front.title", "body.h1", "body.p", "body.chart3"} <= set(base.slots)
    made_doc = docx.Document(io.BytesIO(made))
    words = [p.text for p in made_doc.paragraphs] + [c.text for t in made_doc.tables for c in t._cells]
    assert not any("Other" in w or "REPRESENTATION" in w for w in words)


def test_both_tables_lay_in_the_one_three_column_chart_and_read_back_cell_for_cell():
    blob = representation_chart()
    made, _notes = chart_base.adopt(blob, _source(blob))
    base = firmbase.FirmBase.load(CLS, _source(blob), made)
    t = chart_rows.tables(_ledger())
    front = _front(base)
    assert not front.meta
    out, proof = memo_base.fill(base, chart_rows.markdown(t, front))
    assert not proof.lost and not proof.leaves_outside_allow, (proof.lost, proof.leaves_outside_allow)
    assert chart_rows.read_back(out, t) == []
    assert [len(x.columns) for x in docx.Document(io.BytesIO(out)).tables] == [5, 4]


def test_an_operator_made_chart_is_never_a_base_without_an_accepted_save():
    blob = representation_chart(author="SMD Operator")
    with pytest.raises(DraftingFailed, match="Operator's own"):
        chart_base.adopt(blob, _source(blob))


def test_a_file_with_no_table_is_no_chart():
    blob = _titled_only()
    with pytest.raises(DraftingFailed, match="no table"):
        chart_base.adopt(blob, _source(blob))


def test_the_format_check_reads_one_family_through_the_tables_and_no_size():
    good = docx.Document(io.BytesIO(representation_chart()))
    assert chart_base.font_fails(good, "Times New Roman") == []
    bad = docx.Document(io.BytesIO(representation_chart()))
    bad.tables[0].rows[1].cells[0].paragraphs[0].runs[0].font.name = "Arial"
    assert chart_base.font_fails(bad, "Times New Roman") == ["font: 1 run(s) are not Times New Roman"]


def test_library_setup_makes_a_chart_only_by_its_plan_never_as_a_styles_base():
    from jobs.library_setup import MARKED, plan

    blob = representation_chart()
    assert plan.contract_for(CLS, blob, _source(blob), [])[0] == MARKED
    other = _titled_only()
    contract, refused = plan.contract_for(CLS, other, _source(other), [])
    assert contract == "" and refused and refused[0].startswith("marked_refused_")
    assert not any(r.startswith("styles_refused_") for r in refused)


@pytest.mark.parametrize(
    ("name", "is_chart"),
    [
        ("Chart of Representation for All Defs.docx", True),
        ("Pleadings Chart.docx", True),
        ("parties and counsel list.docx", True),
        ("Medical Chronology Chart.docx", False),
        ("Privilege Log Table.docx", False),
        ("Proof of Service list.docx", False),
    ],
)
def test_the_hunt_knows_a_chart_by_its_name(name, is_chart):
    from jobs.firmbase.hunt import classify

    assert classify(CLS, name) is is_chart


# ---- The job, end to end --------------------------------------------------------------
SEAT_DOCS = [
    ("d1", "Complaint 3-4-25.pdf", [COMPLAINT_TEXT, COMPLAINT_P2]),
    ("d2", "Cross-Complaint 6-2-25.pdf", [CROSS_TEXT]),
    ("d3", "Amendment to Complaint 8-11-25.pdf", [DOE_TEXT]),
]


def _seat(extra: list | None = None):
    docs = [(fid, name, make_pdf(pages), "f-plead") for fid, name, pages in SEAT_DOCS + (extra or [])]
    return seat_with(docs)


def _inputs(tmp_path: Path, base_blob: bytes | None, contract: str | None = None) -> Path:
    inputs = tmp_path / "inputs"
    make_inputs(inputs)
    if base_blob is None:
        return inputs
    data = yaml.safe_load((inputs / "drafting-firm.yaml").read_text())
    (inputs / "chart-base.docx").write_bytes(base_blob)
    source = {"matter_id": "m", "file_id": "f", "name": "n.docx", "sha256": "0" * 64}
    entry = {"path": "chart-base.docx", "source": source, **({"contract": contract} if contract else {})}
    data["format"]["firm_bases"] = {**data["format"].get("firm_bases", {}), CLS: entry}
    data["inputs"]["chart-base.docx"] = hashlib.sha256(base_blob).hexdigest()
    (inputs / "drafting-firm.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    return inputs


def _job(tmp_path: Path, monkeypatch, *, base_blob, recorded, seat=None, contract=None, calls=None):
    checker = Path(__file__).resolve().parents[3] / "templates" / "drafting" / "drafting_gate_check.py"
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(checker))
    pricing = tmp_path / "pricing.json"
    pricing.write_text(json.dumps(PRICING), encoding="utf-8")

    def loop(doorway, stage, *, ctx, **kw):
        (calls if calls is not None else []).append(stage)
        if isinstance(recorded, Exception):
            raise recorded
        by_name = {full_name(f): n for n, f in ctx.refs.items()}
        return json.loads(json.dumps(recorded(by_name)))

    monkeypatch.setattr(read_mod.lit_tools, "run_loop", loop)
    log: list[str] = []
    r = DraftingRun(
        make_job(tmp_path / "job", cls=CLS),
        inputs_dir=str(_inputs(tmp_path, base_blob, contract)),
        pricing=str(pricing),
        seat_factory=lambda: seat or _seat(),
        client=ScriptedClient(),
        log=log.append,
        readback_pause=0.0,
    )
    return r, r.run(), log


def _renumbered(by_name: dict) -> dict:
    """Example 1's read with each doc number the job's own."""
    order = {1: by_name[SEAT_DOCS[0][1]], 2: by_name[SEAT_DOCS[1][1]], 3: by_name[SEAT_DOCS[2][1]]}
    raw = json.loads(json.dumps(_raw()))

    def fix(v):
        if isinstance(v, dict):
            if "doc" in v:
                v["doc"] = order[v["doc"]]
            for x in v.values():
                fix(x)
        elif isinstance(v, list):
            for x in v:
                fix(x)

    fix(raw)
    return raw


def test_the_job_files_the_chart_in_the_firms_file_with_each_gap_named_once(tmp_path, monkeypatch):
    r, v, log = _job(tmp_path, monkeypatch, base_blob=_base().bytes, recorded=_renumbered)
    assert v.outcome == "delivered", (v.stage, v.reason, log[-5:])
    assert v.proof["review"] == "code_only" and v.proof["review_model"] == ""
    assert [m["text"] for m in v.markers] == ["Kell Builders: counsel firm", "Kell Builders: attorney"]
    assert {m["kind"] for m in v.markers} == {"NOT IN RECORD"}
    filed = Path(json.loads((r.data / "rendered.json").read_text())["path"]).read_bytes()
    assert (
        chart_rows.read_back(filed, chart_rows.Tables.from_json(json.loads((r.data / "chart.json").read_text()))) == []
    )
    assert len([s for s in json.loads((r.data / "state.json").read_text()) if s.startswith("compose")]) == 0


def test_a_resume_after_the_read_pays_nothing_more(tmp_path, monkeypatch):
    calls: list = []
    r, v, _log = _job(tmp_path, monkeypatch, base_blob=_base().bytes, recorded=_renumbered, calls=calls)
    assert v.outcome == "delivered"
    assert read_mod.read(r, read_mod.context(r), loop=lambda *a, **k: pytest.fail("paid twice")) is not None
    assert calls == [read_mod.STAGE]


def test_no_chart_file_of_the_firms_stops_before_any_spend(tmp_path, monkeypatch):
    calls: list = []
    r, v, _log = _job(tmp_path, monkeypatch, base_blob=None, recorded=_renumbered, calls=calls)
    assert v.outcome == "failed" and v.reason.startswith("no_firm_exemplar:"), v.reason
    assert calls == [] and r.budget.refresh() == 0


def test_a_styles_pin_is_no_chart_file(tmp_path):
    from drafting_testkit import own_file_bytes

    with pytest.raises(DraftingConfigError, match="a styles file is for one of"):
        DraftingRun(
            make_job(tmp_path / "job", cls=CLS),
            inputs_dir=str(_inputs(tmp_path, own_file_bytes(), "styles")),
            pricing=str(tmp_path / "pricing.json"),
            seat_factory=_seat,
            client=ScriptedClient(),
        )


def test_an_accepted_styles_file_is_no_chart_file_and_stops_before_the_estimate(monkeypatch):
    monkeypatch.setattr(library_pick, "pick_base", lambda run: library_pick.DraftBase(None, styles=b"x"))

    class Run(charts.Charts):
        cls = CLS

    with pytest.raises(DraftingFailed, match="no_firm_exemplar"):
        Run().chart_base()


def test_no_pleading_in_the_file_is_held_for_smd(tmp_path, monkeypatch):
    _r, v, _log = _job(
        tmp_path, monkeypatch, base_blob=_base().bytes, recorded=lambda by: {"pleadings": [], "counsel": []}
    )
    assert v.outcome == "held" and v.reason.startswith("pleadings_none:"), v.reason


def test_a_read_that_hits_its_cap_fails_to_smd_never_a_partial_chart(tmp_path, monkeypatch):
    r, v, _log = _job(tmp_path, monkeypatch, base_blob=_base().bytes, recorded=ReadIncomplete("cap"))
    assert v.outcome == "failed" and v.reason.startswith("stage_unfinished:"), v.reason
    assert not (r.data / "chart.json").exists()


def test_an_unreadable_court_paper_fails_rather_than_print_not_found(tmp_path, monkeypatch):
    def bad_causes(by_name):
        raw = _renumbered(by_name)
        raw["pleadings"][1]["causes"] = ["Something else"]
        return raw

    real = charts.unread_names
    monkeypatch.setattr(charts, "unread_names", lambda data: [*real(data), "Cross-Complaint amended 7-1-25.pdf"])
    r, v, _log = _job(tmp_path, monkeypatch, base_blob=_base().bytes, recorded=bad_causes)
    assert v.outcome == "failed" and v.reason.startswith("record_unreadable:"), v.reason
    assert not (r.data / "chart.json").exists()


def test_unread_for_matches_a_missing_value_to_an_unreadable_paper_by_its_name(tmp_path):
    (tmp_path / "pull-report.json").write_text(
        json.dumps({"absent_from_storage": ["Substitution of Attorney 9-1-25.pdf", "Medical bill.pdf"]})
    )
    (tmp_path / "extracted.jsonl").write_text("")
    got = charts.unread_for(tmp_path, _ledger())
    assert got == ["Substitution of Attorney 9-1-25.pdf"]


# ---- The $0 rehearsal ---------------------------------------------------------------
def test_the_rehearsal_runs_the_jobs_code_over_a_saved_read_and_names_differences_by_place(tmp_path, capsys):
    from jobs.drafting import chart_rehearse

    data = tmp_path / "data"
    (data / "text").mkdir(parents=True)
    rows = []
    for n, fid in ((1, "a"), (2, "b"), (3, "c")):
        p = data / "text" / f"{fid}.txt"
        p.write_text(TEXTS[n], encoding="utf-8")
        rows.append(
            {"id": fid, "name": f"paper {fid}", "ext": ".pdf", "text_path": str(p), "modified": f"2025-0{4 - n}-01"}
        )
    (data / "extracted.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    (data / read_mod.RESULT_FILE).write_text(json.dumps(_raw()), encoding="utf-8")
    want = chart_rows.tables(_ledger())
    key = tmp_path / "key.json"
    key.write_text(json.dumps({"pleadings": want.pleadings[1:], "parties": want.parties[1:], "missing": want.missing}))
    assert chart_rehearse.main(["--job-data", str(data), "--key", str(key)]) == 0
    off = json.loads(key.read_text())
    off["parties"][0][2] = "Other Firm"
    key.write_text(json.dumps(off))
    assert chart_rehearse.main(["--job-data", str(data), "--key", str(key)]) == 1
    out = capsys.readouterr().out
    assert "parties row 1 column 3" in out and "Other Firm" not in out


# ---- Review r144: a row stands only on its own paper ------------------------------------
# Invented: a complaint with no stamp of its own, and an amended complaint whose stamped
# page also carries a hearing date and names a second defendant.
R_TEXTS = {
    1: "[p.1]\nOrbit Law\nAttorneys for Plaintiff Lena Park\nLena Park, Plaintiff, v. Quill Tools Inc, Defendant.\n"
    "COMPLAINT FOR DAMAGES\nFIRST CAUSE OF ACTION (Negligence)\n",
    2: "[p.1]\nFILED 05/06/2025\nLena Park, Plaintiff, v. Quill Tools Inc; Sable Holdings LLC, Defendants.\n"
    "FIRST AMENDED COMPLAINT\nHearing Date: 09/09/2025\nFIRST CAUSE OF ACTION (Negligence)\n",
}


def _r_row(title: str, doc: int, **kw) -> dict:
    return {"title": title, "doc": doc, "page": 1, "causes": ["Negligence"], **kw}


def test_a_row_never_takes_another_pleadings_filed_date_or_defendant():
    raw = {
        "pleadings": [
            _r_row(
                "COMPLAINT FOR DAMAGES",
                1,
                filed={"date": "2025-05-06", "doc": 2, "page": 1},
                filed_by=[_n("Lena Park", 2)],
                against=[_n("Sable Holdings LLC", 2)],
            )
        ],
        "counsel": [],
    }
    led = _ledger(raw, R_TEXTS)
    row = led.pleadings[0]
    assert row.filed is None and row.filed_by == [] and row.against == []
    assert "COMPLAINT FOR DAMAGES: filed date" in led.missing


def test_a_doe_amendments_names_are_read_only_from_its_own_paper():
    raw = _raw()
    raw["pleadings"][2]["doe"] = {"fictitious_name": "Doe 1", "true_name": "Kell Builders", "doc": 1, "page": 1}
    texts = {**TEXTS, 1: TEXTS[1].replace("COMPLAINT FOR DAMAGES", "COMPLAINT FOR DAMAGES\nDoe 1 is Kell Builders")}
    assert "Kell Builders" in check.pages(texts[1])[1]
    doe = next(p for p in _ledger(raw, texts).pleadings if p.kind == check.DOE_AMENDMENT)
    assert doe.doe is None


def test_a_hearing_date_on_a_stamped_page_is_no_filed_date():
    raw = {
        "pleadings": [
            _r_row("FIRST AMENDED COMPLAINT", 2, filed={"date": "2025-09-09", "doc": 2, "page": 1},
                   filed_by=[_n("Lena Park", 2)])
        ],
        "counsel": [],
    }  # fmt: skip
    assert _ledger(raw, R_TEXTS).pleadings[0].filed is None
    raw["pleadings"][0]["filed"]["date"] = "2025-05-06"
    assert _ledger(raw, R_TEXTS).pleadings[0].filed == D(2025, 5, 6)


def test_the_stamps_date_is_on_its_line_or_the_next_two():
    assert check.stamp_dates("ENDORSED FILED\nSuperior Court\n06/02/2025\nHearing 07/07/2025") == {D(2025, 6, 2)}
    assert check.stamp_dates("FILED\na\nb\n06/02/2025") == set()


SERVICE = (
    "[p.1]\nPROOF OF SERVICE 07/01/2025\nGlade LLP, Ann Gee, attorneys for Quill Tools Inc\n"
    "Delta Row LLP, Bo Dee, attorneys for Sable Holdings LLC\n"
)


def _r_counsel(party: str, firm: str, attorney: str, text: str) -> list[check.Counsel]:
    raw = {"pleadings": [], "counsel": [{"party": party, "firm": firm, "attorney": attorney,
                                         "paper": "proof_of_service", "date": "2025-07-01", "doc": 3, "page": 1}]}  # fmt: skip
    return check.checked(raw, {3: text}).counsel


def test_counsel_on_a_service_list_is_only_the_partys_own_block():
    # The other side's firm on the same page is not this party's counsel.
    swapped = _r_counsel("Quill Tools Inc", "Delta Row LLP", "Bo Dee", SERVICE)
    assert all(c.firm is None and c.attorney is None for c in swapped)
    own = _r_counsel("Quill Tools Inc", "Glade LLP", "Ann Gee", SERVICE)
    assert [(c.firm, c.attorney) for c in own] == [("Glade LLP", "Ann Gee")]


def test_a_service_list_with_no_block_for_the_party_is_no_counsel_source():
    text = "[p.1]\nPROOF OF SERVICE 07/01/2025\nServed on: Quill Tools Inc\nGlade LLP\nAnn Gee\n"
    assert _r_counsel("Quill Tools Inc", "Glade LLP", "Ann Gee", text) == []


def test_a_counsel_block_runs_from_the_last_attorneys_for_line_to_the_partys_own():
    page = (
        "Glade LLP\nAnn Gee\nAttorneys for Defendant\nQuill Tools Inc\nDelta Row LLP\nAttorneys for Sable Holdings LLC"
    )
    assert check.counsel_blocks(page, "Quill Tools Inc") == [
        "Glade LLP\nAnn Gee\nAttorneys for Defendant\nQuill Tools Inc"
    ]
    assert check.counsel_blocks(page, "Sable Holdings LLC") == [
        "Quill Tools Inc\nDelta Row LLP\nAttorneys for Sable Holdings LLC"
    ]


def test_two_copies_of_one_pleading_print_one_row_the_conformed_copy():
    texts = {**R_TEXTS, 5: R_TEXTS[2].replace("FILED 05/06/2025\n", "")}
    row = {"filed_by": [_n("Lena Park", 2)], "against": [_n("Quill Tools Inc", 2)]}
    copy_row = {"filed_by": [_n("Lena Park", 5)], "against": [_n("Quill Tools Inc", 5)]}
    raw = {
        "pleadings": [
            _r_row("FIRST AMENDED COMPLAINT", 5, filed={"date": "2025-05-06", "doc": 5, "page": 1}, **copy_row),
            _r_row("FIRST AMENDED COMPLAINT", 2, filed={"date": "2025-05-06", "doc": 2, "page": 1}, **row),
        ],
        "counsel": [],
    }
    led = _ledger(raw, texts)
    assert [(p.title, p.doc, p.filed) for p in led.pleadings] == [("FIRST AMENDED COMPLAINT", 2, D(2025, 5, 6))]
    assert any("is a copy of doc 2" in n for n in led.notes)
    assert len(chart_rows.tables(led).pleadings) == 2


def test_two_pleadings_of_one_kind_by_different_filers_stay_two_rows():
    rows = [
        check.Pleading("CROSS-COMPLAINT", check.CROSS, check.CROSS, 0, 1, D(2025, 1, 1), ["A Co"]),
        check.Pleading("CROSS-COMPLAINT", check.CROSS, check.CROSS, 0, 2, D(2025, 1, 1), ["B Co"]),
    ]
    assert len(check.merge_copies(rows, [])) == 2


def test_an_unread_file_named_as_a_pleading_fails_though_nothing_is_missing(tmp_path):
    (tmp_path / "pull-report.json").write_text(json.dumps({"absent_from_storage": ["Second Amended Complaint.pdf"]}))
    (tmp_path / "extracted.jsonl").write_text("")
    led = _ledger()
    led.missing = []
    assert charts.unread_for(tmp_path, led) == ["Second Amended Complaint.pdf"]


def test_a_pleading_code_could_not_confirm_holds_the_chart_for_smd(tmp_path, monkeypatch):
    def with_lost(by_name):
        raw = _renumbered(by_name)
        raw["pleadings"].append({"title": "SECOND AMENDED COMPLAINT", "doc": raw["pleadings"][0]["doc"], "page": 1})
        return raw

    r, v, _log = _job(tmp_path, monkeypatch, base_blob=_base().bytes, recorded=with_lost)
    assert v.outcome == "held" and v.reason.startswith("pleadings_unconfirmed:"), v.reason
    assert "SECOND AMENDED COMPLAINT" in v.reason
    assert not (r.data / "chart.json").exists()
