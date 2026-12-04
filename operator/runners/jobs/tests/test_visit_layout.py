"""The visit-first chronology's two sections and the administrative and
billing pages left out of it, and every reader of the finished markdown given
a body with both sections (``medchron/visits/layout``). Every value is invented."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from jobs.medchron import dos_check as DC, redo_reuse, timeline
from jobs.medchron.audit import claims as CL
from jobs.medchron.update import body as B, docx_md
from jobs.medchron.visits import layout as LY, packets as PKT, page_kinds as PGK, relation as RL
from jobs.proof import holds
from jobs.stages import build_doc as BD, exhibit_merge, review_evidence, review_settle, review_tables, strip
from jobs.stages import update_base, visit_cut, visit_recut
import test_visit_relation as VR
from update_testkit import HEADINGS, cfg, render

TREAT_1 = "03/02/2025\nSpine Clinic | Office Visit\n\nNeck pain after the collision, rated 6 of 10. (Exhibit 1 - p. 1)"
TREAT_2 = (
    "03/20/2025\nSpine Clinic | Office Visit\n\nFollow-up for neck pain, improving with therapy. (Exhibit 1 - p. 2)"
)
HIST = (
    "01/05/2024\nFamily Clinic | Visit\n\nVisit for Chief complaint: influenza symptoms for three days "
    "(Exhibit 2 - p. 1).\n\nPages of this visit: (Exhibit 2 - p. 1-2)"
)
#: The same entry as relation.json holds it, before citations were numbered.
HIST_AS_CODE = (
    "01/05/2024\nFamily Clinic | Visit\n\nVisit for Chief complaint: influenza symptoms for three days "
    "(FILE: family.pdf, p. 1).\n\nPages of this visit: (FILE: family.pdf, p. 1-2)"
)
LISTED = [
    {"kind": PGK.OTHER, "file_id": "f9", "file": "misc.pdf", "pages": [7]},
    {"kind": "Authorization or release", "file_id": "f3", "file": "intake.pdf", "pages": [3, 4]},
]
LEFT = {"admin": 3, "billing": 2, "pages": [["f3", 3], ["f3", 4], ["f5", 1], ["f5", 2], ["f9", 7]]}


def doc(history: bool = True) -> str:
    o = [
        "Pat Example - Medical Chronology\n",
        "## Treatment Timeline\n",
        "| Medical Provider | Treatment Period | Visits | Reference |",
        "| Spine Clinic | 03/02/2025 - 03/20/2025 | 2 | Exhibit 1 - p. 1 |",
        "| Family Clinic | 01/05/2024 | 1 | Exhibit 2 - p. 1 |",
        "",
        "## Diagnostic Highlights\n",
        "| ICD Code | Description | First Diagnosed | Reference |",
        "| S13.4XXA | Sprain of ligaments of cervical spine, initial encounter | 03/02/2025 | Exhibit 1 - p. 1 |",
        "",
        "## Medical Chronology\n",
        *LY.body_lines([TREAT_1, TREAT_2], [HIST] if history else []),
        "## Exhibit List\n",
        "| Exhibit No. | Description |",
        "| 1 | Spine Clinic - 03-02-2025 - 03-20-2025 (Medical Records) |",
        "| 2 | Family Clinic - 01-05-2024 - 01-05-2024 (Medical Records) |",
        "",
        "## Records Reviewed and Limitations\n",
        "This chronology was prepared from 3 documents on the matter.",
        *LY.limitations_lines({"listed": LISTED, "left_out": LEFT}, 1),
    ]
    return "\n".join(o)


def rel_dir(tmp_path: Path) -> Path:
    """A run dir whose relation.json names HIST as a HISTORY visit and a visits.json sending it no packet."""
    rows = [{"vid": "v01", "date": "2024-01-05", "relation": RL.HISTORY, "entry": HIST_AS_CODE},
            {"vid": "v02", "date": "2025-03-02", "relation": RL.TREATMENT}]  # fmt: skip
    (tmp_path / RL.NAME).write_text(json.dumps({"visits": rows, "listed": LISTED}))
    (tmp_path / "visits.json").write_text(json.dumps({"visits": [], "packets": [{"kind": "visit", "vid": "v02"}]}))
    return tmp_path


# ---- layout itself ---------------------------------------------------------------------------
def test_the_body_puts_treatment_first_then_the_heading_note_and_history():
    md = doc()
    body = md.split("## Medical Chronology\n", 1)[1].split("## Exhibit List", 1)[0]
    assert body.index(TREAT_2) < body.index(LY.HEAD_LINE) < body.index(LY.NOTE) < body.index(HIST)
    treat, hist = LY.split_body(body)
    assert TREAT_1 in treat and TREAT_2 in treat and LY.HEADING not in treat and LY.NOTE not in treat
    assert hist.strip() == HIST


def test_the_old_form_body_is_unchanged():
    assert LY.body_lines([TREAT_1], []) == [TREAT_1 + "\n"]
    assert LY.split_body("x\n") == ("x\n", "") and LY.treatment_only("abc") == "abc"
    assert LY.limitations_lines(None, 0) == [] and LY.limitations_lines({"listed": LISTED}, 0) == []


def test_a_history_entry_is_told_by_its_lines_whatever_its_citations_became(tmp_path):
    d = rel_dir(tmp_path)
    assert LY.key(HIST) == LY.key(HIST_AS_CODE) and LY.key(HIST) in LY.history_keys(d)
    assert LY.key(TREAT_1) not in LY.history_keys(d)
    frag = LY.history_fragments(d)
    assert [(f["date"], f["provider"], f["vid"], f["src"]) for f in frag] == [
        ("2024-01-05", "Family Clinic", "v01", RL.NAME)
    ]


def test_a_history_visit_the_writer_was_sent_is_not_code_written(tmp_path):
    d = rel_dir(tmp_path)
    (d / "visits.json").write_text(json.dumps({"visits": [], "packets": [{"kind": "visit", "vid": "v01"}]}))
    assert LY.history_rows(d) == [] and LY.history_keys(d) == set()


def bill_cut() -> tuple[NS, list[NS]]:
    """Billing pages 1-2 of bill.pdf and a page 3 of care; a medication list the writer still reads."""
    fc = NS(file={"id": "f5"}, name="bill.pdf", residual=[(1, 0, "Charges"), (2, 0, "Balance"), (3, 0, "Seen today")],
            residual_pages={1: "billing", 2: "billing"})  # fmt: skip
    listed = [NS(kind="Authorization or release", file_id="f3", pages=[3, 4]), NS(kind=PGK.OTHER, file_id="f9", pages=[7]),
              NS(kind="Medication list", file_id="f9", pages=[8])]  # fmt: skip
    return NS(files=[fc]), listed


def test_admin_and_billing_pages_are_left_out_and_a_medication_list_is_not():
    c, listed = bill_cut()
    assert LY.left_out(c, listed) == LEFT
    assert LY.left_out_pages({"left_out": LEFT}) == {("f3", 3), ("f3", 4), ("f5", 1), ("f5", 2), ("f9", 7)}


def test_no_window_carries_a_left_out_page():
    c, listed = bill_cut()
    gone = LY.left_out_pages({"left_out": LY.left_out(c, listed)})
    (win,) = PKT.residual_packets(c.files[0], 10_000, gone)
    assert win.pages == {("f5", 3)} and "Charges" not in win.text and "Seen today" in win.text
    assert PKT.residual_packets(c.files[0], 10_000, gone | {("f5", 3)}) == []
    assert len(PKT.residual_packets(c.files[0], 10_000)) == 1, "the per-window form sends every page"


def test_the_limitations_lines_count_history_and_the_pages_left_out():
    lines = [ln for ln in LY.limitations_lines({"listed": LISTED, "left_out": LEFT}, 1) if ln]
    assert lines == [
        "Other Medical History holds 1 visit, each listed with its pages.",
        "3 administrative pages (consents, authorizations, court and insurer papers, blank pages) and "
        "2 billing pages in the records are not summarised.",
    ]
    one = {"admin": 1, "billing": 0, "pages": [["f3", 3]]}
    (line,) = [ln for ln in LY.limitations_lines({"left_out": one}, 0) if ln]
    assert line.startswith("1 administrative page (") and "and 0 billing pages" in line


def test_a_file_every_residual_page_of_which_is_left_out_is_accounted(tmp_path):
    (tmp_path / RL.NAME).write_text(json.dumps({"visits": [], "left_out": LEFT}))
    residual = [{"file_id": "f5", "pages": [1, 2]}, {"file_id": "f3", "pages": [3, 4, 5]},
                {"file_id": "f9", "pages": [7]}]  # fmt: skip
    visits = [{"kept": [{"file_id": "f9"}], "addenda": []}]
    (tmp_path / "visits.json").write_text(json.dumps({"visits": visits, "residual": residual, "packets": []}))
    assert LY.left_out_files(tmp_path) == {"f5"}, "f3 has a page of care left; f9 has a visit"
    assert LY.left_out_files(tmp_path / "nowhere") == set()


def test_the_full_entry_carries_date_provider_code_and_pages_lines():
    v = NS(date="2024-01-05", facility="", prints=NS(kept=[NS(kind="note", name="family.pdf", pages=[1, 2])]))
    ev = NS(text="Chief complaint: influenza", file="family.pdf", page=1)
    d = NS(evidence=ev)
    text = RL.entry(v, d)  # type: ignore[arg-type]
    assert text.splitlines() == ["01/05/2024", f"{RL.NO_PROVIDER} | Visit", "",
                                 "Visit for Chief complaint: influenza (FILE: family.pdf, p. 1).", "",
                                 "Pages of this visit: (FILE: family.pdf, p. 1-2)"]  # fmt: skip


# ---- the readers ----------------------------------------------------------------------------
def test_build_doc_parse_entries_marks_history_and_the_provider_table_keeps_everyone():
    body = doc().split("## Medical Chronology\n", 1)[1].split("## Exhibit List", 1)[0]
    ents = BD.parse_entries(body)
    assert [(e["iso"], e["history"]) for e in ents] == [
        ("2024-01-05", True),
        ("2025-03-02", False),
        ("2025-03-20", False),
    ]
    assert all(LY.HEADING not in e["text"] and LY.NOTE not in e["text"] for e in ents)
    provs = {r[1] for r in BD.provider_rows(ents, BD.Canon(cfg()))}
    assert provs == {"Spine Clinic", "Family Clinic"}


def test_the_timeline_and_its_gap_bars_read_treatment_only():
    per = timeline.load(doc(), lambda p: p, {h.lower() for h in HEADINGS})
    assert per == {"Spine Clinic": [date(2025, 3, 2), date(2025, 3, 20)]}
    assert timeline.load(doc(), lambda p: p, set()) == timeline.load(LY.treatment_only(doc()), lambda p: p, set())


def test_render_prints_two_tables_and_no_list_of_other_pages(tmp_path):
    dst = render(doc(), tmp_path / "out" / "chron.docx", incident="2025-02-20")
    tables = docx_md.section_tables(dst, docx_md.SUMMARY)
    assert len(tables) == 2 and len(tables[0]) == 2 and len(tables[1]) == 1
    assert "Family Clinic" in tables[1][0][0] and "influenza" in tables[1][0][1]
    rows = [t for _s, st, _b, t in docx_md.structure(dst)]
    assert LY.HEADING in rows and LY.NOTE in rows
    assert not any("Other Pages" in t or "misc.pdf" in t for t in rows)
    assert any("2 billing pages in the records are not summarised." in t for t in rows)
    assert [r for t in docx_md.section_tables(dst, "Exhibit List") for r in t][1:] == [
        ("1", "Spine Clinic - 03-02-2025 - 03-20-2025 (Medical Records)"),
        ("2", "Family Clinic - 01-05-2024 - 01-05-2024 (Medical Records)"),
    ]


def test_review_tables_read_history_as_history():
    ents = review_tables._entries(doc())
    assert [e["history"] for e in ents] == [True, False, False]


def test_review_evidence_entries_leave_the_heading_and_note_out_of_every_entry():
    _pre, ents = review_evidence.entries(doc())
    assert len(ents) == 3
    assert all(LY.HEADING not in t and LY.NOTE not in t for _a, _b, t in ents)
    assert ents[1][2].strip() == TREAT_2 and ents[2][2].strip() == HIST


def test_review_settle_body_range_covers_both_sections():
    lines = doc().split("\n")
    a, b = review_settle._body_range(lines)  # type: ignore[misc]
    inside = "\n".join(lines[a:b])
    assert TREAT_1 in inside and HIST in inside and "## Exhibit List" not in inside


def test_audit_claims_read_both_sections_and_never_the_heading_or_note():
    claims = CL.extract_claims(CL.body_of(doc()), {1, 2})
    texts = [c["claim"] for c in claims]
    assert any("influenza" in t for t in texts) and any("rated 6 of 10" in t for t in texts)
    assert all(LY.HEADING not in t and LY.NOTE not in t for t in texts)


def test_dos_check_counts_history_dates_as_in_the_chronology():
    assert DC.parse_entries is BD.parse_entries
    dates = {e["iso"] for e in DC.parse_entries(doc())}
    assert {"2024-01-05", "2025-03-02", "2025-03-20"} <= dates


def test_strip_keeps_the_pages_history_entries_cite():
    assert strip.cited(doc()) == {1: {1, 2}, 2: {1, 2}}


def test_exhibit_merge_rebuilds_the_exhibit_list_and_keeps_limitations():
    pm = [{"exhibit": 1, "title": "Exhibit 1 - Spine Clinic (Medical Records)"}]
    out = exhibit_merge.exhibit_list(doc(), pm)
    assert "| 1 | Spine Clinic (Medical Records) |" in out and "| 2 | Family" not in out
    assert (
        out.split("## Records Reviewed and Limitations", 1)[1]
        == doc().split("## Records Reviewed and Limitations", 1)[1]
    )


def test_redo_reuse_reads_no_verdicts_from_a_visit_first_run(tmp_path):
    run = tmp_path / "prior" / "runs" / "alpha"
    run.mkdir(parents=True)
    (run / RL.NAME).write_text("{}")
    (run / "entries.md").write_text(TREAT_1 + "\n\n" + HIST)
    sr = NS(unit=NS(unit="alpha"), job=NS(incident_date="2025-02-20"))
    assert redo_reuse.filter_verdicts(sr, prior=tmp_path / "prior") == {}  # type: ignore[arg-type]


# ---- the update refuses a two-section chronology, by name -----------------------------------
def test_update_body_refuses_a_two_section_markdown():
    with pytest.raises(B.TwoSections):
        B.sections(doc())
    assert "## Exhibit List" in B.sections(doc(history=False)), "all treatment: one section, carried"


def test_update_docx_md_refuses_a_rendered_two_section_chronology(tmp_path):
    dst = render(doc(), tmp_path / "out" / "chron.docx", incident="2025-02-20")
    with pytest.raises(B.TwoSections):
        docx_md.docx_to_md(dst, HEADINGS)


def test_the_update_refusal_is_a_named_held_exit_the_holds_classify():
    from jobs.medchron.dag_update import UPDATE_STAGES

    row = next(s for s in UPDATE_STAGES if s.name == "update_base")
    outcome, reason = row.exit_map[update_base.EXIT_TWO_SECTIONS]
    assert outcome == "held" and reason == update_base.TWO_SECTIONS
    assert holds.classify("medchron", reason + "; last output: x") == (holds.SMD_FINISHING, "update_held")


def _recut_run(tmp_path: Path, before: Any) -> tuple[Path, NS]:
    """A run dir whose relation.json visit_cut wrote for `before`, and the stage run the re-cut sees."""
    sr = NS(cfg=None, job=NS(injuries="lumbar strain and neck strain", incident_date=VR.INCIDENT), logs=[])
    sr.log = sr.logs.append
    cl = visit_cut.claim(sr)  # type: ignore[arg-type]
    RL.write(tmp_path, before, cl, RL.decide(before, cl), {"listed": [], "left_out": LEFT})
    return tmp_path, sr


def _one_visit(*bodies: str) -> Any:
    """One visit at the family clinic on 09/10/2025, one page per body."""
    name = "v01.pdf"
    texts = {name: VR.doc(*(VR.page(VR.CLINIC, "09/10/2025", b) for b in bodies))}
    rows = {
        (name, i + 1): {"facility": VR.CLINIC, "dates": [{"d": "09/10/2025", "r": "service"}]}
        for i in range(len(bodies))
    }
    return VR.CUT.cut(texts, labels=VR.Rows(rows))


def test_a_recut_history_visit_that_gained_pages_gets_its_entry_and_pages_line_rebuilt(tmp_path):
    before = _one_visit("Chief complaint: influenza")
    d, sr = _recut_run(tmp_path, before)
    (row,) = json.loads((d / RL.NAME).read_text())["visits"]
    assert row["relation"] == RL.HISTORY and row["entry"].endswith("(FILE: v01.pdf, p. 1)")
    after = _one_visit("Chief complaint: influenza", "Rapid influenza swab positive. Rest and fluids.")
    (v,) = after.visits.values()
    hist = visit_recut.redecide(sr, d, after)
    rel = json.loads((d / RL.NAME).read_text())
    (row,) = rel["visits"]
    assert hist == {v.vid} and row["entry"].endswith("(FILE: v01.pdf, p. 1-2)"), row["entry"]
    assert rel["left_out"] == LEFT and rel["listed"] == [], "visit_cut's listing and left-out pages are kept"
    assert not [p for p in PKT.build(after, 128000, hist) if p.vid == v.vid], "still code's, never sent"


def test_a_recut_visit_joined_by_treatment_is_decided_again_and_sent_to_the_writer(tmp_path):
    before = _one_visit("Chief complaint: influenza")
    d, sr = _recut_run(tmp_path, before)
    after = _one_visit("Chief complaint: influenza", "Chief complaint: neck pain after the motor vehicle collision.")
    (v,) = after.visits.values()
    hist = visit_recut.redecide(sr, d, after)
    (row,) = json.loads((d / RL.NAME).read_text())["visits"]
    assert hist == set() and row["relation"] == RL.TREATMENT and "entry" not in row
    assert [p.vid for p in PKT.build(after, 128000, hist) if p.vid == v.vid], "a visit no longer HISTORY gets a packet"
    assert any("decided again" in ln for ln in sr.logs)
    assert visit_recut.redecide(sr, tmp_path / "nowhere", after) == set(), "no relation.json: nothing to decide"


def test_a_file_name_with_its_own_parentheses_is_still_a_citation():
    code = HIST_AS_CODE.replace("family.pdf", "Records (re-sent).pdf")
    assert LY.key(code) == LY.key(HIST)
