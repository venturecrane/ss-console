"""Another case's paper in the matter file is not a candidate
(``served_holds.set_aside_foreign``, 2026-12-02).

The shape (2026-11-30, three requests): a served set from an unrelated case sat
in the matter's discovery folder, printing another case number and naming none
of the matter's parties. By code, before any read, such a paper is set aside:
not a served set, not a hold for SMD, not a response that answers one of ours,
and not in the firm's reply. A paper naming any party of record stays.
Every name and number here is invented.
"""

from __future__ import annotations

import json
from pathlib import Path

from test_drafting_served_find import CAPTION, CLIENT, DEF, END, Fake, bare, matter, response, rfp, run, srog, values

from jobs.drafting import served, served_find

STRANGERS = (
    "SUPERIOR COURT OF THE STATE OF CALIFORNIA\nZETA SAMPLE, Plaintiff,\nv.\nETA SAMPLE LLC, Defendant.\n"
    "CASE NO.: 12AB345678\n"
)


def _set(caption: str, asking: str, responding: str, title: str = "REQUESTS FOR ADMISSION") -> list[str]:
    return [
        caption + f"{title}, SET ONE\nPROPOUNDING PARTY: {asking}\nRESPONDING PARTY: {responding}\nSET NO.: ONE\n",
        bare(title, 2),
        END,
    ]


OURS = [{"id": "s1", "name": "Def SROGs.pdf", "pages": srog()}, {"id": "p1", "name": "Def RFPs.pdf", "pages": rfp()}]
READS = {
    "SPECIAL INTERROGATORIES, SET": values("special_interrogatories", 22),
    "DEMAND FOR PRODUCTION AND INSPECTION": values("requests_for_production", 19),
}


def _find(tmp_path: Path, extra: list[dict], reads: dict | None = None) -> tuple[Path, Fake]:
    data, jd = matter(tmp_path, [*OURS, *extra])
    fake = Fake({**(reads or {}), **READS})  # the test's own words are matched first
    run(data, jd, fake)
    return jd, fake


def _row(jd: Path, doc_id: str) -> dict:
    rows = json.loads((jd / served_find.REPORT).read_text())["candidates"]
    return [r for r in rows if r.get("id") == doc_id][-1]  # its last row: what the finder settled


def _sources(jd: Path) -> list[str]:
    return [s["source"] for s in json.loads((jd / served.FILE).read_text())["sets"]]


def test_a_set_between_strangers_in_another_case_is_set_aside_and_our_sets_draft(tmp_path: Path) -> None:
    stray = {
        "id": "x1",
        "name": "REQ RFA to Owner.docx",
        "pages": _set(STRANGERS, "Person B Sample", "Person C Sample"),
    }
    jd, fake = _find(tmp_path, [stray], {"Person C": values("requests_for_admission", 2)})
    assert _sources(jd) == ["s1", "p1"]  # no hold, no stop: our two sets draft
    assert not any("Person C" in t for t in fake.seen)  # never read, never paid for
    assert _row(jd, "x1")["kind"] == "other_case" and "12AB345678" in _row(jd, "x1")["why"]
    reply = served.reply_lines(
        served.outcomes(served.read(jd, [CLIENT]), served.plan_units(served.read(jd, [CLIENT])), {})
    )
    assert not any("REQ RFA" in line for line in reply)  # never in the firm's reply


def test_another_cases_paper_of_a_kind_outside_the_list_is_set_aside_too(tmp_path: Path) -> None:
    stray = {"id": "x2", "name": "Deposition notice.pdf",
             "pages": _set(STRANGERS, "Person B Sample", "Person C Sample", "NOTICE OF DEPOSITION")}  # fmt: skip
    jd, _fake = _find(tmp_path, [stray])
    assert _sources(jd) == ["s1", "p1"] and _row(jd, "x2")["kind"] == "other_case"


def test_a_paper_naming_a_party_of_record_is_never_set_aside_for_its_number(tmp_path: Path) -> None:
    """A guard: our own case's paper with a mistyped number names our client, so
    it stays the finder's to read and its read decides it."""
    typo = CAPTION.replace("Case No. 30-0001", "Case No. 30-0010")
    paper = {"id": "t1", "name": "RFAs.pdf", "pages": _set(typo, f"Defendant {DEF}", "Plaintiff GAMMA EXAMPLE")}
    jd, _fake = _find(tmp_path, [paper], {"REQUESTS FOR ADMISSION": values("requests_for_admission", 2)})
    assert "t1" in _sources(jd) and _row(jd, "t1")["kind"] != "other_case"


def test_our_number_printed_with_a_suffix_and_names_abbreviated_is_held_visibly_never_set_aside(
    tmp_path: Path,
) -> None:
    """The review's input (2026-12-02): the matter's number printed with a court
    suffix, and each party's name abbreviated so no full name is on the paper.
    The numbers share their digits and a name's word is there: not certain, so
    the set is held for SMD where the firm sees it, never dropped unseen."""
    cap = (
        "SUPERIOR COURT OF THE STATE OF CALIFORNIA\nG. EXAMPLE, Plaintiff,\nv.\nDELTA EX. CORP., Defendant.\n"
        "CASE NO.: 30-0001-CU-PA\n"
    )
    paper = {
        "id": "t2",
        "name": "RFAs to Plaintiff.pdf",
        "pages": _set(cap, "Defendant DELTA EX.", "Plaintiff G. EXAMPLE"),
    }
    jd, _fake = _find(tmp_path, [paper], {"REQUESTS FOR ADMISSION": values("requests_for_admission", 2)})
    assert _row(jd, "t2")["kind"] != "other_case"
    held = [s for s in json.loads((jd / served.FILE).read_text())["sets"] if s["source"] == "t2"]
    assert held and served.held(held[0])  # kept as a set SMD prepares: in the reply, not set aside


def test_another_cases_served_response_does_not_answer_our_set(tmp_path: Path) -> None:
    """A served response from an unrelated case, same kind, set and asking party
    on its face, must not drop the matter's owed set as already answered."""
    pages = response("SPECIAL INTERROGATORIES", responding="Plaintiff ZETA SAMPLE")
    pages[0] = STRANGERS + pages[0].split("Case No. 30-0001\n", 1)[1].replace("GAMMA EXAMPLE", "ZETA SAMPLE").replace(
        DEF, "ETA SAMPLE LLC"
    )
    pages = [pg.replace("Gamma Example", "Zeta Sample") for pg in pages]
    answer = {"id": "r1", "name": "Responses to SROGs.pdf", "pages": pages, "created": "2026-10-20T09:00:00"}
    jd, _fake = _find(tmp_path, [answer])
    assert _sources(jd) == ["s1", "p1"] and _row(jd, "r1")["kind"] == "other_case"
