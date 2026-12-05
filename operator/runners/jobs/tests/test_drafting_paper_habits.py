"""The quality checker's paper habits (``jobs/drafting/paper/habits.py``): a
first draft that departs from a habit every one of the firm's own papers of
its kind shares is stopped before filing, not sent with a note.

The known case (2026-12-04): a discovery-response draft laid on the wrong
paper, with another footer, the wrong Responding Party, "Claimant" and
"Respondent" where the firm's papers say "Plaintiff" and "Defendant", and
another spacing under each label. Every name, number and word here is invented.
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from types import SimpleNamespace

import docx
import pytest
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

from jobs.drafting import endings, outcome, repair_budget, served, unit_holds
from jobs.drafting.outcome import DraftingFailed
from jobs.drafting.paper import habits
from test_drafting_proof_findings import _checker, pricing  # noqa: F401 - pytest fixtures (the checker is autouse)
from test_drafting_served import ResponsesClient, _response_doc, _response_run, _set, _write_served

LABEL = "SPECIAL INTERROGATORY NO. {n}:"
ANSWER = "RESPONSE TO SPECIAL INTERROGATORY NO. {n}:"


def _page_field(p) -> None:
    """A PAGE field as Word writes it, with a cached result."""
    for kind, text in (("begin", None), (None, " PAGE "), ("separate", None), (None, "7"), ("end", None)):
        r = OxmlElement("w:r")
        if kind:
            fc = OxmlElement("w:fldChar")
            fc.set(qn("w:fldCharType"), kind)
            r.append(fc)
        elif text == " PAGE ":
            it = OxmlElement("w:instrText")
            it.text = text
            r.append(it)
        else:
            t = OxmlElement("w:t")
            t.text = text
            r.append(t)
        p._p.append(r)


def paper(
    *,
    client: str = "Quill Marlowe",
    other: str = "Brindle Hollow Co.",
    roles: tuple[str, str] = ("Plaintiff", "Defendant"),
    responding_role: str | None = None,
    footer: str = "firm",
    blank_after_label: bool = True,
    space_after: int = 0,
    items: int = 3,
    title: str = "RESPONSES TO SPECIAL INTERROGATORIES, SET ONE",
) -> bytes:
    """A discovery-response paper. ``footer``: ``firm`` (a page field and the
    title under it) or ``other`` (a typed line, no page field)."""
    us, them = roles
    d = docx.Document()
    for line in ("Tamsin Oakhurst, State Bar No. 400123", "OAKHURST & VALE", f"Attorneys for {us} {client}"):
        d.add_paragraph(line)
    d.add_paragraph("SUPERIOR COURT OF THE STATE OF CALIFORNIA")
    d.add_paragraph("FOR THE COUNTY OF LARKSPUR")
    d.add_paragraph(f"{client.upper()}, {us}, v. {other.upper()}, {them}.")
    d.add_paragraph("Case No. 26CV00417")
    d.add_paragraph(f"{us.upper()} {client.upper()}'S {title}")
    d.add_paragraph(f"PROPOUNDING PARTY:\t{them} {other}")
    d.add_paragraph(f"RESPONDING PARTY:\t{responding_role or us} {client}")
    d.add_paragraph("SET NO.:\tOne")
    for n in range(1, items + 1):
        for lab, body in ((LABEL, "State the facts."), (ANSWER, "Responding party responds.")):
            p = d.add_paragraph()
            run = p.add_run(lab.format(n=n))
            run.bold = True
            run.underline = True
            p.paragraph_format.space_after = Pt(space_after)
            if blank_after_label:
                d.add_paragraph("")
            d.add_paragraph(body)
    f = d.sections[0].footer.paragraphs[0]
    if footer == "firm":
        _page_field(f)
        d.sections[0].footer.add_paragraph(f"{us.upper()}'S {title}")
    else:
        f.add_run("Prepared on stock pleading paper")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _firm() -> list[bytes]:
    return [
        paper(client="Quill Marlowe", other="Brindle Hollow Co.", items=3),
        paper(
            client="Odile Fenwick",
            other="Sparrow Lane Inc.",
            items=5,
            title="RESPONSES TO SPECIAL INTERROGATORIES, SET TWO",
        ),
        paper(client="Ansel Graywood", other="Pell & Rook LLC", items=2),
    ]


def _wrong_paper() -> bytes:
    """The known case: another footer, the wrong Responding Party, Claimant and
    Respondent, and no blank line and twelve points under each label."""
    return paper(
        client="Wren Talbot",
        other="Corvid Mills",
        roles=("Claimant", "Respondent"),
        footer="other",
        blank_after_label=False,
        space_after=12,
    )


def test_the_firms_papers_hold_their_shared_habits_and_no_client_word():
    h = habits.learn(habits.measure(b) for b in _firm())
    assert h.documents == 3
    assert h.held["footer.page_field"] is True and h.held["footer.title"] is True
    assert h.held["party_line:RESPONDING PARTY:.role"] == "plaintiff"
    assert h.held["role:plaintiff"] is True and h.held["role:claimant"] is False
    assert h.held["label.shape:SPECIAL INTERROGATORY NO. #:"] is True
    assert h.held["label.spacing"].startswith("blank_before=") and "blank_after=1" in h.held["label.spacing"]
    assert h.held["caption:case_number"] is True
    shown = json.dumps(h.held) + json.dumps(sorted(h.seen))
    for word in ("Marlowe", "Fenwick", "Graywood", "Brindle", "Oakhurst", "LARKSPUR", "26CV"):
        assert word not in shown


def test_a_draft_on_the_firms_own_paper_passes():
    h = habits.learn(habits.measure(b) for b in _firm())
    draft = paper(client="Hollis Brae", other="Thistle Works", items=4)
    assert habits.departures(h, habits.measure(draft)) == []


def test_the_known_wrong_paper_draft_is_stopped_on_each_of_its_departures():
    h = habits.learn(habits.measure(b) for b in _firm())
    found = {n: (w, g) for n, w, g in habits.departures(h, habits.measure(_wrong_paper()))}
    assert found["footer.page_field"] == (True, False)
    assert found["footer.title"] == (True, False)
    assert found["party_line:RESPONDING PARTY:.role"] == ("plaintiff", "claimant")
    assert found["party_line:PROPOUNDING PARTY:.role"] == ("defendant", "respondent")
    assert found["role:claimant"] == (False, True) and found["role:respondent"] == (False, True)
    assert found["role:plaintiff"] == (True, False) and found["role:defendant"] == (True, False)
    assert "label.spacing" in found
    reason = habits.reason(
        "discovery_response/special_interrogatories", h, list(habits.departures(h, habits.measure(_wrong_paper())))
    )
    assert reason.startswith(habits.CODE + ": ")
    for word in ("Talbot", "Corvid", "Oakhurst", "stock pleading"):
        assert word not in reason


def test_the_wrong_responding_party_alone_is_stopped():
    h = habits.learn(habits.measure(b) for b in _firm())
    found = habits.departures(h, habits.measure(paper(client="Hollis Brae", responding_role="Defendant")))
    assert [(n, w, g) for n, w, g in found if n.startswith("party_line")] == [
        ("party_line:RESPONDING PARTY:.role", "plaintiff", "defendant")
    ]


def test_a_label_no_firm_paper_has_departs_and_a_field_the_firm_varies_on_never_stops():
    firm = _firm()[:2] + [paper(client="Ansel Graywood", blank_after_label=False)]
    h = habits.learn(habits.measure(b) for b in firm)
    assert "label.spacing" not in h.held  # the firm's papers disagree: never a habit
    odd = paper(client="Hollis Brae")
    m = habits.measure(odd)
    m["label.shape:SPECIAL INTERROGATORY NUMBER #:"] = True
    found = habits.departures(h, m)
    assert found == [("label.shape:SPECIAL INTERROGATORY NUMBER #:", False, True)]


def test_one_firm_paper_is_a_layout_not_a_habit():
    h = habits.learn([habits.measure(_firm()[0])])
    assert h.held == {} and habits.departures(h, habits.measure(_wrong_paper())) == []


def _run(tmp_path: Path, papers: list[Path]) -> SimpleNamespace:
    firm = SimpleNamespace(exemplar_paths=lambda cls, set_type=None: papers)
    logged: list[str] = []
    return SimpleNamespace(cls="discovery_response", firm=firm, log=logged.append, logged=logged, data=tmp_path)


def _files(tmp_path: Path, blobs: list[bytes]) -> list[Path]:
    out = []
    for i, b in enumerate(blobs):
        p = tmp_path / f"firm-{i}.docx"
        p.write_bytes(b)
        out.append(p)
    return out


def test_a_rendered_draft_off_the_firms_paper_is_refused_with_the_code(tmp_path):
    run = _run(tmp_path, _files(tmp_path, _firm()))
    unit = SimpleNamespace(data=tmp_path, variant="special_interrogatories")
    draft = tmp_path / "draft.docx"
    draft.write_bytes(_wrong_paper())
    with pytest.raises(DraftingFailed) as e:
        habits.stop_if_departs(run, unit, draft)
    assert str(e.value).startswith("firm_paper_departure: the draft departs from ")
    assert outcome.REASON_CODES.count(habits.CODE) == 1
    assert endings.ENDINGS[habits.CODE].owner == "smd" and endings.ENDINGS[habits.CODE].message == "none"
    draft.write_bytes(paper(client="Hollis Brae"))
    habits.stop_if_departs(run, unit, draft)  # on the firm's paper: no stop
    assert any("0 departure(s)" in line for line in run.logged)


def test_with_too_few_firm_papers_nothing_is_checked_and_a_paper_that_does_not_read_teaches_nothing(tmp_path):
    bad = tmp_path / "bad.docx"
    bad.write_bytes(b"not a word file")
    run = _run(tmp_path, [*_files(tmp_path, _firm()[:1]), bad])
    draft = tmp_path / "draft.docx"
    draft.write_bytes(_wrong_paper())
    habits.stop_if_departs(run, SimpleNamespace(data=tmp_path, variant="special_interrogatories"), draft)
    assert any("did not read" in line for line in run.logged)


def test_the_replay_prints_counts_and_field_names_only(tmp_path):
    for i, b in enumerate(_firm()):
        (tmp_path / "firm" / "si").mkdir(parents=True, exist_ok=True)
        (tmp_path / "firm" / "si" / f"{i}.docx").write_bytes(b)
    (tmp_path / "drafts" / "si").mkdir(parents=True)
    (tmp_path / "drafts" / "si" / "a.docx").write_bytes(_wrong_paper())
    (tmp_path / "drafts" / "si" / "b.docx").write_bytes(paper(client="Hollis Brae"))
    out = habits.replay(tmp_path / "firm", tmp_path / "drafts")
    assert out[0].startswith("si: firm papers 3 (3 read), habits held ") and out[0].endswith("stopped 1")
    assert "  stopped by footer.page_field: 1" in out
    assert not re.search(r"Talbot|Corvid|Brae|Marlowe", "\n".join(out))


# ---- the job: a served set off the firm's paper is held alone ----------------------------------

SI = "Responses to Special Interrogatories, Set One"
RFP = "Responses to Requests for Production, Set One"


@pytest.fixture
def _off_paper_for_si(monkeypatch: pytest.MonkeyPatch) -> None:
    """The firm's papers of the special-interrogatory responses are ones every
    render departs from; the production responses have none (nothing checked)."""
    firm = [
        paper(client="Quill Marlowe", roles=("Claimant", "Respondent")),
        paper(client="Odile Fenwick", roles=("Claimant", "Respondent")),
    ]
    monkeypatch.setattr(
        habits, "firm_papers", lambda run, u: firm if getattr(u, "variant", None) == "special_interrogatories" else []
    )


def test_a_served_set_departing_from_the_firms_paper_is_held_alone_and_the_other_delivers(
    tmp_path, pricing, _off_paper_for_si
):
    client = ResponsesClient(
        by_label={
            SI: _response_doc("SPECIAL INTERROGATORY", "SPECIAL INTERROGATORIES", 3),
            RFP: _response_doc("REQUEST FOR PRODUCTION", "REQUESTS FOR PRODUCTION", 2),
        }
    )
    r = _response_run(tmp_path, pricing, client)
    _write_served(
        r.job.job_dir, [_set("special_interrogatories", 3, "operator"), _set("requests_for_production", 2, "operator")]
    )
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert len([f for f in v.files if f["role"] == "draft"]) == 1
    held = unit_holds.load(r.data)
    assert list(held) == ["set-1"] and held["set-1"]["reason"].startswith(habits.CODE + ": ")
    rows = json.loads((r.data / served.OUTCOMES).read_text())["sets"]
    assert [(x["set"], x["drafted_by"]) for x in rows] == [(SI, "smd"), (RFP, "operator")]
    paged = json.loads((r.data / repair_budget.EXHAUSTED).read_text())
    assert [x["set"] for x in paged] == [SI] and "firm paper" in paged[0]["kinds"]


def test_a_single_set_off_the_firms_paper_files_nothing_and_ends_with_the_code(tmp_path, pricing, _off_paper_for_si):
    client = ResponsesClient(by_label={SI: _response_doc("SPECIAL INTERROGATORY", "SPECIAL INTERROGATORIES", 3)})
    r = _response_run(tmp_path, pricing, client)
    _write_served(r.job.job_dir, [_set("special_interrogatories", 3, "operator")])
    v = r.run()
    assert v.outcome == "failed", (v.stage, v.reason)
    assert v.reason.startswith(habits.CODE + ": the draft departs from "), v.reason
    assert "party_line:PROPOUNDING PARTY:.role expected respondent got defendant" in v.reason
    assert v.files == []
