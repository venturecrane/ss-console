"""A response to an Order to Show Cause (drafting/osc.py, osc_points.py,
osc_values.py, library_setup/osc_frame.py; design 2026-12-03, kind 3).

Every name, number and sentence is invented (Example / Exampletown / CV-0001,
25CV01234)."""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import re
from pathlib import Path

import pytest
import yaml

from drafting_testkit import ScriptedClient, make_inputs, make_job, seat_with, standard_docs
from jobs_testkit import PRICING, make_pdf
from jobs.drafting import firm_rules, format_check, osc, osc_points, osc_values
from jobs.drafting.outcome import Verdict
from jobs.drafting.run import DraftingRun
from jobs.library_setup import frame_make as M, osc_frame as O
from jobs.library_setup.make import Unusable

CHECKER = Path(__file__).resolve().parents[3] / "templates" / "drafting" / "drafting_gate_check.py"
SOURCE = {"matter_id": "m", "file_id": "f", "name": "", "sha256": "0" * 64}
IDENTITY = ["EXAMPLE & EXAMPLE, LLP", "1 Example Way", "Exampletown, California 90000"]
BLOCKS = [["Alpha Example, Esq. (SBN 000001)"]]
LEAD = {
    "email": "admin@firm.example",
    "block": ["Alpha Example, Esq. (SBN 000001)", *IDENTITY],
}
#: Design section 9, example 3, with the testkit's own matter (CV-0001).
REQUEST = "Response to the OSC on 100001.\n1) We served Delta on 9/2.\n2) The hearing is 12/12.\n3) We ask the Court to discharge the OSC."
POINTS = ["We served Delta on 9/2.", "The hearing is 12/12.", "We ask the Court to discharge the OSC."]


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))
    spec = tmp_path / "specs"
    spec.mkdir()
    monkeypatch.setenv(firm_rules.ENV_DIR, str(spec))


# ---- the firm's own filed response, invented ---------------------------------------------


def filed_response(numbered: bool = True) -> bytes:
    import docx

    d = docx.Document()
    for t in ["Alpha Example, Esq. (SBN 000001)", *IDENTITY, "Attorneys for Plaintiff GAMMA EXAMPLE"]:
        d.add_paragraph(t)
    d.add_paragraph("SUPERIOR COURT OF THE STATE OF CALIFORNIA")
    d.add_paragraph("FOR THE COUNTY OF EXAMPLETOWN")
    tb = d.add_table(rows=1, cols=2)
    tb.cell(0, 0).text = "GAMMA EXAMPLE, Plaintiff, v. DELTA EXAMPLE, Defendant."
    tb.cell(0, 1).text = (
        "Case No. 25CV09999 PLAINTIFF GAMMA EXAMPLE'S RESPONSE TO ORDER TO SHOW CAUSE RE: FAILURE TO FILE "
        "PROOF OF SERVICE Date: March 3, 2026 Time: 8:30 a.m. Dept.: 22"
    )
    lead = "1. " if numbered else ""
    for t in [
        "TO THE COURT AND ALL PARTIES AND THEIR ATTORNEYS OF RECORD:",
        "Plaintiff GAMMA EXAMPLE hereby responds to the Court's Order to Show Cause re: Failure to File Proof of "
        "Service, set for hearing on March 3, 2026, at 8:30 a.m. in Department 22, as follows:",
        f"{lead}Defendant DELTA EXAMPLE was served on January 9, 2026 at Exampletown.",
        "///",
        "Plaintiff asks that the OSC be discharged.",
        "/ / /",
        "Dated: February 20, 2026",
        "EXAMPLE & EXAMPLE, LLP",
        "By: ______________________",
        "Alpha Example",
        "Attorneys for Plaintiff GAMMA EXAMPLE",
        "PROOF OF SERVICE",
        "I served the foregoing on Delta Example.",
    ]:
        d.add_paragraph(t)
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def frame_blob() -> bytes:
    return O.make_osc_frame(filed_response(), IDENTITY, BLOCKS).data


# ---- the frame maker --------------------------------------------------------------------


def test_the_frame_keeps_the_firms_words_and_marks_every_case_value():
    texts = osc.firm_frame._body_texts(frame_blob())
    body = "\n".join(texts)
    assert "[[osc.title]]PLAINTIFF [[v.plaintiff]]'S RESPONSE TO ORDER TO SHOW CAUSE RE: [[v.osc_subject]]" in texts
    assert "[[v.osc_hearing_date]]" in body and "[[v.osc_hearing_time]]" in body and "[[v.department]]" in body
    # no case fact of the source paper survives: its dates, time, department, case number, parties, points
    for fact in ("March 3", "8:30", "25CV09999", "GAMMA", "DELTA", "January 9", "February 20", "Department 22"):
        assert fact not in body, fact
    assert "[[osc.points.numbered]]" in texts
    assert "[[frame.set_type.osc_response]]" in texts


def test_the_frame_keeps_the_firms_closing_prose_and_drops_slash_fillers():
    # Probe 5: the firm's Response closes with its own paragraph before the Dated line, and
    # its pages end in "///" fillers. Red without the tail region: the closing was read as a point.
    body = "\n".join(osc.firm_frame._body_texts(frame_blob()))
    assert "Plaintiff asks that the OSC be discharged." in body
    assert "///" not in body
    of = osc.read_frame(frame_blob())
    assert of is not None
    closing = [t for t, _ in of.frame.blocks[osc.firm_frame.CLOSING]]
    assert closing[0] == "Plaintiff asks that the OSC be discharged." and any(t.startswith("Dated") for t in closing)


def test_a_plain_frame_keeps_closing_prose_only_by_count():
    plain = filed_response(numbered=False)
    without = "\n".join(osc.firm_frame._body_texts(O.make_osc_frame(plain, IDENTITY, BLOCKS, front=2).data))
    assert "discharged" not in without  # with unnumbered points, nothing says where his points end
    counted = O.make_osc_frame(plain, IDENTITY, BLOCKS, front=2, tail=1).data
    assert "Plaintiff asks that the OSC be discharged." in "\n".join(osc.firm_frame._body_texts(counted))


def test_the_frame_says_whether_the_firm_numbers_its_points():
    plain = O.make_osc_frame(filed_response(numbered=False), IDENTITY, BLOCKS, front=2).data
    assert "[[osc.points.plain]]" in osc.firm_frame._body_texts(plain)


def test_a_paper_with_no_response_title_makes_no_frame():
    import docx

    d = docx.Document()
    d.add_paragraph("A letter to the client about the case.")
    b = io.BytesIO()
    d.save(b)
    with pytest.raises(Unusable):
        O.make_osc_frame(b.getvalue(), IDENTITY, BLOCKS)


def test_the_marks_name_the_hearing_and_the_cmc_by_the_words_near_them():
    text = (
        "The OSC re: dismissal is set for hearing on March 3, 2026. The Case Management Conference is continued to "
        "April 7, 2026 in Dept. 22."
    )
    got = M.osc_marks(text)
    assert "[[v.osc_hearing_date]]" in got and "[[v.cmc_date]]" in got and "[[v.department]]" in got
    assert "March 3" not in got and "April 7" not in got


# ---- his points ----------------------------------------------------------------------------


def test_points_are_his_bytes_in_his_order():
    got = osc_points.prove(REQUEST, POINTS)
    assert [p.text for p in got.points] == POINTS
    assert all(REQUEST[p.start : p.end] == p.text for p in got.points)
    assert got.unused == ["Response to the OSC on 100001."]


def test_a_reworded_or_reordered_point_is_refused():
    with pytest.raises(osc_points.PointsUnproven, match="word for word"):
        osc_points.prove(REQUEST, ["We served Delta on September 2."])
    with pytest.raises(osc_points.PointsUnproven, match="comes before"):
        osc_points.prove(REQUEST, [POINTS[1], POINTS[0]])


def test_a_wrapped_point_keeps_his_bytes():
    email = "1) We served Delta\non 9/2."
    got = osc_points.prove(email, ["We served Delta on 9/2."])
    assert got.points[0].text == "We served Delta\non 9/2."
    assert osc.points_md(got.points, True) == ["1. We served Delta on 9/2."]


# ---- the court's values --------------------------------------------------------------------


def paper_row(tmp_path: Path, doc_id: str, name: str, pages: list[str], kind: str = "pdf") -> dict:
    text = "\n".join(f"[p.{i}]\n{t}" for i, t in enumerate(pages, 1))
    p = tmp_path / f"{doc_id}.txt"
    p.write_text(text, encoding="utf-8")
    return {"id": doc_id, "name": name, "kind": kind, "ext": ".pdf", "text_path": str(p), "pages": len(pages)}


COURT_HEAD = "SUPERIOR COURT OF THE STATE OF CALIFORNIA\nCOUNTY OF EXAMPLETOWN\nCase No. 25CV01234\n"
NOTICE = (
    COURT_HEAD
    + "NOTICE OF ORDER TO SHOW CAUSE re: Failure to File Proof of Service\nHearing: December 15, 2025 at 8:30 a.m., Dept. 14"
)
CONTINUED = COURT_HEAD + "MINUTE ORDER\nThe OSC is continued to January 20, 2026 at 9:00 a.m. in Dept. 14."


def test_the_newest_paper_sets_the_hearing_when_the_osc_was_continued(tmp_path):
    rows = [
        paper_row(tmp_path, "a", "Notice of OSC 11-1-25.pdf", [NOTICE]),
        paper_row(tmp_path, "b", "Minute Order 12-15-25.pdf", [CONTINUED]),
    ]
    papers = osc_values.court_papers(rows, "25CV01234")
    answer = {
        "notices": [
            {
                "value": "osc_hearing",
                "date": "2025-12-15",
                "time": "8:30 a.m.",
                "department": "14",
                "doc": "a",
                "page": 1,
            },
            {
                "value": "osc_hearing",
                "date": "2026-01-20",
                "time": "9:00 a.m.",
                "department": "14",
                "doc": "b",
                "page": 1,
            },
        ]
    }
    got = osc_values.check(answer, papers)
    assert got["osc_hearing"]["date"] == "2026-01-20" and got["osc_hearing"]["doc"] == "b"
    assert got["time"]["value"] == "9:00 a.m."


def test_a_date_found_only_in_an_email_is_never_the_courts(tmp_path):
    email = (
        COURT_HEAD
        + "From: x@firm.example\nSent: today\nTo: y@firm.example\nSubject: OSC\nThe hearing is December 12, 2025."
    )
    rows = [
        paper_row(tmp_path, "e", "Re OSC.msg", [email], kind="email"),
        paper_row(tmp_path, "e2", "fwd.pdf", [email]),
    ]
    assert osc_values.court_papers(rows, "25CV01234") == []


def test_a_date_not_on_its_cited_page_is_refused(tmp_path):
    papers = osc_values.court_papers([paper_row(tmp_path, "a", "Notice of OSC.pdf", [NOTICE])], "25CV01234")
    got = osc_values.check({"notices": [{"value": "osc_hearing", "date": "2025-12-12", "doc": "a", "page": 1}]}, papers)
    assert got["osc_hearing"] is None
    assert any("2025-12-12" in r for r in got["refused"])


def test_a_paper_with_another_case_number_is_not_a_court_paper_of_this_case(tmp_path):
    other = NOTICE.replace("25CV01234", "25CV07777")
    rows = [paper_row(tmp_path, "a", "Notice of OSC.pdf", [other])]
    assert osc_values.court_papers(rows, "25CV01234") == []
    papers = osc_values.court_papers([paper_row(tmp_path, "b", "Notice.pdf", [NOTICE])], "25CV01234")
    got = osc_values.check({"notices": [{"value": "osc_hearing", "date": "2025-12-15", "doc": "a", "page": 1}]}, papers)
    assert got["osc_hearing"] is None and got["refused"]


def test_a_time_or_department_not_printed_is_refused(tmp_path):
    papers = osc_values.court_papers([paper_row(tmp_path, "a", "Notice of OSC.pdf", [NOTICE])], "25CV01234")
    n = {"value": "osc_hearing", "date": "2025-12-15", "time": "10:00 a.m.", "department": "9", "doc": "a", "page": 1}
    got = osc_values.check({"notices": [n]}, papers)
    assert got["osc_hearing"]["date"] == "2025-12-15"
    assert got["time"] is None and got["department"] is None and len(got["refused"]) == 2


# ---- the differences, design section 9 example 3 -----------------------------------------


def test_example_three_states_the_hearing_date_difference():
    pts = osc_points.prove(
        "Response to the OSC on 2291. 1) We served Kell on 9/2. 2) The hearing is 12/12. 3) We ask the Court to "
        "discharge the OSC.",
        ["We served Kell on 9/2.", "The hearing is 12/12.", "We ask the Court to discharge the OSC."],
    )
    values = {"osc_hearing": {"date": "2025-12-15", "name": "Notice of OSC.pdf", "doc": "a", "page": 1}}
    said = osc_points.differences(pts.points, values, "25CV01234")
    assert said == [
        {
            "kind": "point_date",
            "point": 2,
            "what": "hearing",
            "given": "December 12",
            "court": "December 15",
            "paper": "Notice of OSC",
            "source": "notice",
        }
    ]
    assert osc.statement(said[0]) == (
        "Point 2 gives the hearing as December 12. The court's notice gives December 15 (Notice of OSC). "
        "Left as you wrote it."
    )


def test_a_point_naming_another_case_number_is_stated():
    pts = osc_points.prove("1) Case 25CV09999 was served.", ["Case 25CV09999 was served."])
    said = osc_points.differences(pts.points, {}, "25CV01234")
    assert said[0]["kind"] == "point_case" and said[0]["given"] == "25CV09999"


def test_a_date_in_a_point_not_about_the_hearing_is_his_fact():
    pts = osc_points.prove("1) We served Kell on 9/2.", ["We served Kell on 9/2."])
    values = {"osc_hearing": {"date": "2025-12-15", "name": "Notice.pdf", "doc": "a", "page": 1}}
    assert osc_points.differences(pts.points, values, "25CV01234") == []


def test_the_calendar_disagreeing_is_stated_and_the_papers_date_prints():
    import datetime as dt

    s = osc_values.calendar_statement("2025-12-15", [dt.date(2025, 12, 16)], "Notice of OSC.pdf")
    assert s is not None and s["court"] == "December 15, 2025" and s["calendar"] == "December 16, 2025"
    assert osc_values.calendar_statement("2025-12-15", [dt.date(2025, 12, 15)], "Notice of OSC.pdf") is None


# ---- the document ---------------------------------------------------------------------------


def test_a_value_no_paper_sets_prints_the_marker_only_in_its_place():
    of = osc.read_frame(frame_blob())
    assert of is not None
    fields = {
        "case_number": {"value": "CV-0001"},
        "plaintiffs": [{"value": "GAMMA EXAMPLE"}],
        "defendants": [{"value": "DELTA EXAMPLE"}],
    }
    values = osc.values_of({}, fields, LEAD["block"])
    pts = osc_points.prove(REQUEST, POINTS).points
    md = osc.document_md(of, fields, LEAD["block"], values, pts)
    assert "{{ATTORNEY: the OSC hearing date; no court paper in the file sets it}}" in md
    assert osc.unplaced_markers(md) == []
    assert "Dated:\n" in md + "\n" and "February 20" not in md  # no day known: nothing printed
    signed = osc.document_md(
        of, fields, LEAD["block"], osc.values_of({}, fields, LEAD["block"], dt.date(2026, 3, 4)), pts
    )
    # The firm's own Dated line: its month and year, the day left for the attorney (probe 5).
    assert "Dated: March ___, 2026" in signed and "February 20" not in signed
    assert osc.unplaced_markers(md + "\n\n{{ATTORNEY: anything else}}") == ["{{ATTORNEY: anything else}}"]


# ---- the job, end to end at $0 ------------------------------------------------------------


NOTICE_CV = (
    "SUPERIOR COURT OF THE STATE OF CALIFORNIA\nCOUNTY OF EXAMPLETOWN\nGAMMA EXAMPLE v. DELTA EXAMPLE\n"
    "Case No. CV-0001\nNOTICE OF ORDER TO SHOW CAUSE re: Failure to File Proof of Service\n"
    "Hearing: December 15, 2025 at 8:30 a.m., Dept. 14"
)
VALUES_ANSWER = json.dumps(
    {
        "notices": [
            {
                "value": "osc_hearing",
                "date": "2025-12-15",
                "time": "8:30 a.m.",
                "department": "14",
                "doc": "d4",
                "page": 1,
            }
        ],
        "subject": {"text": "re: Failure to File Proof of Service", "doc": "d4", "page": 1},
    }
)


class OscClient(ScriptedClient):
    def __init__(self, points: list[str] | None = None, values: str = VALUES_ANSWER) -> None:
        super().__init__()
        self.points, self.values = (POINTS if points is None else points), values

    def _answer(self, params):
        system = json.dumps(params.get("system"))
        if "THE ATTORNEY'S POINTS" in system:
            return json.dumps({"points": self.points})
        if "THE COURT'S DATES" in system:
            return self.values
        return super()._answer(params)


def _docs(notice: bool = True) -> list:
    docs = standard_docs()
    if notice:
        docs.append(("d4", "Notice of OSC 11-1-25.pdf", make_pdf([NOTICE_CV]), "f-plead"))
    return docs


def _run(tmp_path: Path, client, frame: bool = True, docs=None, request: str = REQUEST):
    root = tmp_path / "run"
    root.mkdir(parents=True, exist_ok=True)
    (root / "pricing.json").write_text(json.dumps(PRICING), encoding="utf-8")
    inputs = make_inputs(root / "inputs", attorneys=[LEAD])
    if frame:
        blob = frame_blob()
        (inputs / "osc.docx").write_bytes(blob)
        data = yaml.safe_load((inputs / "drafting-firm.yaml").read_text())
        data["format"]["firm_bases"] = {"osc_response": {"path": "osc.docx", "contract": "styles", "source": SOURCE}}
        data["inputs"]["osc.docx"] = hashlib.sha256(blob).hexdigest()
        (inputs / "drafting-firm.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    jd = make_job(root / "job", cls="osc_response")
    doc = json.loads((jd / "job.json").read_text())
    doc["request_text"] = request
    (jd / "job.json").write_text(json.dumps(doc))
    seat = seat_with(_docs() if docs is None else docs)
    r = DraftingRun(
        jd,
        inputs_dir=str(inputs),
        pricing=str(root / "pricing.json"),
        seat_factory=lambda: seat,
        client=client,
        log=lambda _m: None,
        readback_pause=0.0,
    )
    return r, r.run(), seat


def _text(path: Path) -> str:
    import docx

    return format_check.doc_text(docx.Document(io.BytesIO(path.read_bytes())))


def test_the_job_delivers_his_points_word_for_word_with_the_courts_values(tmp_path):
    from jobs.demand import deliver

    client = OscClient()
    r, v, _seat = _run(tmp_path, client)
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert [f["role"] for f in v.files] == ["draft", "attorney_notes"]
    assert v.proof and v.proof["review"] == "code_only"
    # no compose, audit, repair or review call: the points and values are the only reads
    calls = json.dumps([c.get("system") for c in client.calls])
    for prompt in ("COMPOSE-PROMPT", "AUDIT-PROMPT", "REPAIR-PROMPT", "INDEPENDENT PRE-DELIVERY REVIEW"):
        assert prompt not in calls
    text = _text(deliver.out_dir(r.data) / v.files[0]["name"])
    assert "Case No. CV-0001" in text and "December 15, 2025" in text and "8:30 a.m." in text and "14" in text
    at = 0
    for p in POINTS:
        i = text.find(p, at)
        assert i >= 0, p
        at = i + len(p)
    assert "RESPONSE TO ORDER TO SHOW CAUSE RE: FAILURE TO FILE PROOF OF SERVICE" in text
    assert "Order to Show Cause re: Failure to File Proof of Service, set for hearing on December 15, 2025" in text
    assert "re: re:" not in text.lower()
    # the Dated line: the month and year the draft is made, the day blank for the attorney
    dated = [ln for ln in text.splitlines() if ln.strip().startswith("Dated:")]
    assert dated and all(re.fullmatch(r"Dated: [A-Z][a-z]+ _+, \d{4}", ln.strip()) for ln in dated)
    # his point 2 says 12/12; the notice says December 15: said once in the reply, the document keeps his words
    assert [s["point"] for s in v.osc_statements] == [2]
    row = v.to_list()[0]
    assert row["osc_statements"][0]["court"] == "December 15"


def test_no_frame_fails_no_firm_exemplar_before_anything_is_paid(tmp_path):
    client = OscClient()
    _r, v, seat = _run(tmp_path, client, frame=False)
    assert v.outcome == "failed" and v.reason.startswith("no_firm_exemplar")
    assert client.calls == []


def test_no_court_paper_holds_the_job_for_smd(tmp_path):
    docs = [d for d in standard_docs() if d[0] != "d3"]  # no complaint and no notice
    _r, v, _seat = _run(tmp_path, OscClient(), docs=docs)
    assert v.outcome == "held" and v.reason.startswith("no_court_paper")


def test_no_points_in_the_email_holds_the_job_for_smd(tmp_path):
    _r, v, _seat = _run(tmp_path, OscClient(points=[]), request="Please prepare a response to the OSC.")
    assert v.outcome == "held" and v.reason.startswith("request_incomplete")


def test_the_verdict_leaves_out_an_empty_statement_list():
    assert "osc_statements" not in Verdict("delivered").to_list()[0]
    assert Verdict("delivered", osc_statements=[{"kind": "calendar"}]).to_list()[0]["osc_statements"]


def test_the_rehearsal_scores_a_recorded_case_against_its_key(tmp_path):
    from jobs.drafting import osc_rehearse

    case = {
        "request": REQUEST,
        "points": POINTS,
        "values": json.loads(VALUES_ANSWER),
        "papers": [{"id": "d4", "name": "Notice of OSC 11-1-25.pdf", "pages": {"1": NOTICE_CV}}],
        "case_number": "CV-0001",
        "fields": {"plaintiffs": [{"value": "GAMMA EXAMPLE"}], "defendants": [{"value": "DELTA EXAMPLE"}]},
        "block": LEAD["block"],
    }
    key = {"osc_hearing": "2025-12-15", "department": "14", "time": "8:30 a.m.", "statements": [2]}
    got = osc_rehearse.score(frame_blob(), case, key)
    assert got["misses"] == [], got
    wrong = osc_rehearse.score(frame_blob(), case, {**key, "osc_hearing": "2025-12-12"})
    assert any("osc_hearing" in m for m in wrong["misses"])


# ---- review r145: five holes, each failing without its fix ---------------------------------


def test_a_paper_date_read_from_the_paper_sorts_with_one_read_from_a_file_name():
    """F1: "2027-02-20" (printed on the newer paper) against "20270110" (an older
    paper's file name): one format, so the newer paper's hearing stands."""
    old = osc_values.Paper(
        "a", "Notice of OSC 01-10-27.pdf", {1: "OSC hearing set for March 4, 2027 Dept. 9"}, "20270110"
    )
    new = osc_values.Paper(
        "b", "Notice of Continuance.pdf", {1: "Dated February 20, 2027. OSC continued to April 15, 2027"}, "0000"
    )
    answer = {
        "notices": [
            {"value": "osc_hearing", "date": "2027-03-04", "doc": "a", "page": 1},
            {"value": "osc_hearing", "date": "2027-04-15", "doc": "b", "page": 1, "paper_date": "2027-02-20"},
        ]
    }
    got = osc_values.check(answer, [old, new])
    assert got["osc_hearing"]["date"] == "2027-04-15"


def test_the_time_and_department_come_only_from_the_hearing_dates_own_notice():
    """F2: the newer paper continues the OSC and prints no time or department;
    the older notice's 8:30 and Dept. 9 belong to another hearing: markers stay."""
    old = osc_values.Paper(
        "a", "Notice of OSC 01-10-27.pdf", {1: "OSC hearing March 4, 2027 at 8:30 a.m. in Dept. 9"}, "20270110"
    )
    new = osc_values.Paper("b", "Minute Order 02-20-27.pdf", {1: "OSC continued to April 15, 2027."}, "20270220")
    first = {"value": "osc_hearing", "date": "2027-03-04", "time": "8:30 a.m.", "department": "9", "doc": "a"}
    answer = {"notices": [{**first, "page": 1}, {"value": "osc_hearing", "date": "2027-04-15", "doc": "b", "page": 1}]}
    got = osc_values.check(answer, [new, old])
    assert got["osc_hearing"]["date"] == "2027-04-15"
    assert got["time"] is None and got["department"] is None


@pytest.mark.parametrize(
    "email,claimed",
    [
        # a point cut short: "and filed the proof on 9/5." is left between point 1 and point 2
        (
            "1) We served Roe on 9/2 and filed the proof on 9/5.\n2) Ask to discharge.",
            ["We served Roe on 9/2", "Ask to discharge."],
        ),
        # a point dropped: point 2 sits between the read's two points
        ("1) Alpha point.\n2) Beta point.\n3) Gamma point.", ["Alpha point.", "Gamma point."]),
    ],
)
def test_a_dropped_or_cut_short_point_is_refused(email, claimed):
    """F3: words between the first point and the last that no point uses."""
    with pytest.raises(osc_points.PointsUnproven):
        osc_points.prove(email, claimed)


def test_numbering_labels_between_points_are_not_left_out_words():
    email = "Hi,\n1) Alpha point.\n\n(b) Beta point.\n- Gamma point.\nThanks"
    got = osc_points.prove(email, ["Alpha point.", "Beta point.", "Gamma point."])
    assert [p.text for p in got.points] == ["Alpha point.", "Beta point.", "Gamma point."]


def test_a_trial_date_in_the_caption_is_not_a_hearing_line():
    """F4: "Trial Date:" after the hearing's "Date:" is another date."""
    _title, hearing = O.title_and_hearing(
        "Case No. ZZ99CV0001 | PLAINTIFF'S RESPONSE TO ORDER TO SHOW CAUSE RE: DISMISSAL Date: Jan 2 Time: 8:30 "
        "Dept.: 9 Action Filed: 1/1/25 Trial Date: None set"
    )
    assert [k for _label, k in hearing] == ["osc_hearing_date", "osc_hearing_time", "department"]


def test_a_point_naming_the_hearing_and_the_cmc_compares_each_date_with_its_own():
    """F5: 3/4 follows "hearing", 5/6 follows "CMC": both agree, nothing to say."""
    text = "The OSC hearing is 3/4 and the CMC is 5/6."
    pts = osc_points.prove(f"1) {text}", [text])
    vals = {
        "osc_hearing": {"date": "2027-03-04", "name": "Notice of OSC.pdf"},
        "cmc": {"date": "2027-05-06", "name": "Notice of CMC.pdf"},
    }
    assert osc_points.differences(pts.points, vals, "ZZ99CV0001") == []
    vals["cmc"]["date"] = "2027-05-07"
    said = osc_points.differences(pts.points, vals, "ZZ99CV0001")
    assert [(s["what"], s["given"]) for s in said] == [("CMC", "May 6")]


def test_points_the_read_cannot_prove_fail_with_their_own_code(tmp_path):
    _r, v, _seat = _run(tmp_path, OscClient(points=["We served Delta", "The hearing is 12/12."]))
    assert v.outcome == "failed" and v.reason.startswith("osc_points_unproven"), v.reason


def test_court_values_the_read_never_returns_fail_with_their_own_code(tmp_path):
    _r, v, _seat = _run(tmp_path, OscClient(values="no json here"))
    assert v.outcome == "failed" and v.reason.startswith("osc_values_unread"), v.reason
