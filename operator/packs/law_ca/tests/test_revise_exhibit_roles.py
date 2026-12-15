"""A delivered file's role is decided from the file, and every delivered set gets a decision (2026-12-14).

Two causes, measured on one revision finished by hand that day:

1. The three oldest deliveries that filed exhibits recorded the exhibit PDFs and the index of exhibits as
   "draft". The revision laid the index out as a set document and never laid the PDFs out, so a change naming
   an exhibit that exists was refused as naming one no exhibit is. Now the labels the delivery filed are read
   from its own files (the index's listing first, an exhibit PDF's name beside it), and each file's role is
   decided from the file wherever the recorded one is missing or contradicts it.
2. The request asked for all three discovery sets, and the reply changed one and said nothing of the others.
   Now the reply decides every delivered set: its changes, or the request's own words that leave it, judged by
   the checker; a set with neither is asked for once more, then held (``revise_set_unchanged``).

Every party, matter, file name and label here is invented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents.revise import coverage, exhibits, named, units
from packs.law_ca.tests import revise_support as rs
from packs.law_ca.tests.test_revise_exhibit_review import Matter
from packs.law_ca.tests.test_revise_flow import _BOLD, SPEC, Ctx, _all_met, _change, _filed, _set_doc, _through
from workrunner.api import Done, NeedHelp

RFP = "Responses to Requests for Production, Set One - Vale - 2026-01-05.docx"
#: The older deliveries' index: named like the production set, so its name alone reads as that set.
INDEX = "Index Exhibits Production, Set 1 - Vale - 2026-01-05.docx"
PDFS = [f"Exhibit {x} - Clinic Records {x} - Vale - 2026-01-05.pdf" for x in "ABCD"]


def _index(*labels: str, heading: str = "INDEX OF EXHIBITS") -> bytes:
    p, r = rs.para, rs.run
    body = p(r(heading, _BOLD))
    for n, x in enumerate(labels, 1):
        body += p(r(f"EXHIBIT {x}: CLINIC RECORDS {n}")) + p(r(f"{n}. 10{n} Clinic records.pdf (2 pages)"))
    return rs.docx(body)


def _rfp() -> bytes:
    return _set_doc("RESPONSES TO REQUESTS FOR PRODUCTION, SET ONE", "REQUEST FOR PRODUCTION", 3)


def _came(role_pdf: str, role_index: str, *, pdfs: bool) -> dict[str, dict[str, str]]:
    came = {RFP: {"delivery": "job-old", "role": "draft"}, INDEX: {"delivery": "job-old", "role": role_index}}
    if pdfs:
        came |= {n: {"delivery": "job-old", "role": role_pdf} for n in PDFS}
    return came


def _naming(tmp: Path, label: str, came: dict[str, dict[str, str]], *, pdfs: bool) -> Matter:
    ask = f"Please change the response to RFP 2 to refer to Exhibit {label}."
    quote = f"change the response to RFP 2 to refer to Exhibit {label}"
    text = f"Responding Party produces the clinic records attached as Exhibit {label}."
    delivered = {RFP: _rfp(), INDEX: _index("A", "B", "C", "D")}
    if pdfs:
        delivered |= {n: b"%PDF exhibit" for n in PDFS}
    ctx = Matter(tmp, ask, {"propose": {"changes": [_change(quote, "item:2", "whole", "replace", text, file=RFP)]},
                            "check": _all_met}, delivered)  # fmt: skip
    ctx.came, ctx.cut_queries = came, []
    return ctx


@pytest.mark.parametrize(
    "role_pdf,role_index,pdfs",
    [
        ("draft", "draft", False),  # the measured case: both recorded as drafts, the PDFs never laid out
        ("draft", "draft", True),  # both recorded as drafts, the PDFs laid out
        ("exhibit", "draft", True),  # the later deliveries: the index alone recorded as a draft
        ("exhibit", "exhibit_index", True),  # recorded correctly: as before
    ],
)
def test_a_change_naming_an_exhibit_the_delivery_filed_is_filed_whatever_role_was_recorded(
    tmp_path: Path, role_pdf: str, role_index: str, pdfs: bool
) -> None:
    """FALSIFIER: read the known labels from the exhibit PDFs' names alone (as before) and the measured case is
    refused as naming an exhibit no exhibit is."""
    ctx = _naming(tmp_path, "C", _came(role_pdf, role_index, pdfs=pdfs), pdfs=pdfs)
    got = _through(ctx)
    assert isinstance(got, Done), got
    assert "Exhibit C." in units.read(_filed(ctx, RFP)).unit("item:2").parts["whole"]


@pytest.mark.parametrize("pdfs", [False, True])
def test_an_exhibit_the_delivery_never_filed_is_still_refused(tmp_path: Path, pdfs: bool) -> None:
    ctx = _naming(tmp_path, "F", _came("draft", "draft", pdfs=pdfs), pdfs=pdfs)
    held = _through(ctx)
    assert isinstance(held, NeedHelp) and held.stop_code == "revise_change_refused" and "Exhibit F" in held.tried
    assert ctx.effects == []


def test_each_role_is_decided_from_the_file_where_the_record_contradicts_it(tmp_path: Path) -> None:
    """The index recorded as a draft is an index; an exhibit PDF recorded as a draft is an exhibit; a set
    recorded as an index is a draft; the firm's note and a court form keep theirs."""
    folder = tmp_path / "delivered"
    folder.mkdir()
    files = {RFP: _rfp(), INDEX: _index("A", "B"), PDFS[0]: b"%PDF", "Scan 0042.pdf": b"%PDF",
             "Check before serving.docx": _index("A")}  # fmt: skip
    for name, data in files.items():
        (folder / name).write_bytes(data)
    came = {RFP: {"delivery": "j", "role": "exhibit_index"}, INDEX: {"delivery": "j", "role": "draft"},
            PDFS[0]: {"delivery": "j", "role": "draft"}, "Scan 0042.pdf": {"delivery": "j", "role": ""},
            "Check before serving.docx": {"delivery": "j", "role": "attorney_notes"}}  # fmt: skip
    got = {n: v["role"] for n, v in exhibits.decided_roles(came, folder).items()}
    assert got == {RFP: "draft", INDEX: "exhibit_index", PDFS[0]: "exhibit",
                   "Scan 0042.pdf": "exhibit",  # beside its delivery's index of exhibits
                   "Check before serving.docx": "attorney_notes"}  # fmt: skip


def test_an_index_is_read_from_its_structure_never_its_name() -> None:
    """An index headed in other words is one; a set or a brief with an index at its end is not."""
    assert exhibits.index_listing(units.read(_index("A", "C", heading="PLAINTIFF'S INDEX OF EXHIBITS"))) == ["A", "C"]
    assert exhibits.index_listing(units.read(_index("B"))) == ["B"]
    p, r = rs.para, rs.run
    assert exhibits.index_listing(units.read(_rfp())) is None
    brief = rs.docx(
        p(r("MEDIATION BRIEF", _BOLD))
        + "".join(
            p(r(f"The plaintiff was treated at the clinic on visit {k}, and the records show it.")) for k in range(8)
        )
        + p(r("INDEX OF EXHIBITS", _BOLD))
        + p(r("EXHIBIT A: CLINIC RECORDS"))
    )
    assert exhibits.index_listing(units.read(brief)) is None


_FACTS = [
    "On March 3, 2025, Defendant ran the red light and struck Plaintiff's car. (Exhibit A, Collision Report.)",
    "Plaintiff was taken to Mesa General Hospital, where imaging showed a herniation. (Exhibit B.)",
    "Plaintiff's past medical specials total $96,412.18. (Exhibit C, Billing Summary.)",
]


@pytest.mark.parametrize(
    "case,lines",
    [
        # A mediation brief: its facts cite exhibits, then its own index of them.
        ("mediation brief", ["PLAINTIFF'S MEDIATION BRIEF", "STATEMENT OF FACTS", *_FACTS, "INDEX OF EXHIBITS",
                             "Exhibit A - Collision Report", "Exhibit B - Records", "Exhibit C - Bills"]),
        # A declaration: numbered paragraphs that attach exhibits, then an index.
        ("declaration", ["DECLARATION OF ANA RUIZ IN SUPPORT OF MOTION",
                         *(f"{k}. I am the attorney of record; attached as Exhibit {x} is a true copy of the records."
                           for k, x in enumerate("ABC", 1)),
                         "I declare under penalty of perjury that the foregoing is true.", "INDEX OF EXHIBITS",
                         "EXHIBIT A: RECORDS"]),
        # A short brief whose numbered argument headings each cite an exhibit.
        ("numbered brief", ["PLAINTIFF'S MEDIATION BRIEF", "1. Liability is clear. See Exhibit A.",
                            "2. Damages are documented. See Exhibit B.", "INDEX OF EXHIBITS",
                            "Exhibit A - Police report", "Exhibit B - Medical bills"]),
        # A notice that lodges exhibits says so in a sentence.
        ("notice", ["NOTICE OF LODGING OF EXHIBITS", "Plaintiff lodges the following exhibits; see index of exhibits:",
                    "Exhibit 1 - Deposition", "Exhibit 2 - Photos"]),
    ],
)  # fmt: skip
def test_a_document_that_cites_exhibits_in_its_own_sentences_is_never_an_index(case: str, lines: list[str]) -> None:
    """Review of #4655: a brief whose index was most of its lines was read as an index of exhibits. Only a
    document with no prose is one. FALSIFIER: count listing lines against the rest and the numbered brief is
    an index."""
    doc = units.read(rs.docx("".join(rs.para(rs.run(ln)) for ln in lines)))
    assert exhibits.index_listing(doc) is None, case


def test_a_new_exhibit_takes_the_label_after_those_the_index_lists_when_no_pdf_was_laid_out(tmp_path: Path) -> None:
    """The index lists A to D and no PDF is laid out: a new exhibit is E, never A again, and its index line goes
    into the index file, filed with its decided role."""
    ask = "Please attach the scene photos as an exhibit to the response to RFP 1."
    quote = "attach the scene photos as an exhibit to the response to RFP 1"
    changes = [
        _change(quote, "item:1", "whole", "replace", "Responding Party produces the scene photographs as Exhibit E.",
                file=RFP),
        _change(quote, "", "whole", "exhibit_add", file=RFP, source={"file": "101 Scene Photos.pdf", "pages": ["1-2"]},
                responses=[1], thing="the scene photos"),
    ]  # fmt: skip
    ctx = Matter(tmp_path, ask, {"propose": {"changes": changes}, "check": _all_met},
                 {RFP: _rfp(), INDEX: _index("A", "B", "C", "D")})  # fmt: skip
    ctx.came, ctx.cut_queries = _came("draft", "draft", pdfs=False), []
    ctx.pdfs = {"101 Scene Photos.pdf": (2_000, 2)}
    got = _through(ctx)
    assert isinstance(got, Done), got
    filed = {p["name"]: p for p in ctx.effects}
    assert "Exhibit E - Scene Photos.pdf" in filed and filed[INDEX]["role"] == "exhibit_index"
    assert (
        units.read(_filed(ctx, INDEX)).unit("exhibit_index").parts["whole"].splitlines()[-2]
        == "EXHIBIT E: Scene Photos"
    )


# ---- every delivered set gets a decision: its changes, or the request's words that leave it ---------------

SROG = "Special Interrogatories Set One.docx"
RFPS = "Requests for Production Set One.docx"
RFA = "Requests for Admission Set One.docx"
REPORT = "101 Incident Report.txt"


def _sets(**more: bytes) -> dict[str, bytes]:
    return {
        SROG: _set_doc("PLAINTIFF'S SPECIAL INTERROGATORIES, SET ONE", "SPECIAL INTERROGATORY", 3),
        RFPS: _set_doc("PLAINTIFF'S REQUESTS FOR PRODUCTION, SET ONE", "REQUEST FOR PRODUCTION", 3),
        RFA: _set_doc("PLAINTIFF'S REQUESTS FOR ADMISSION, SET ONE", "REQUEST FOR ADMISSION", 3),
        **more,
    }


_FIX = {
    SROG: ("item:2", "State all facts showing that Lee Moss was driving."),
    RFPS: ("item:1", "Produce all documents showing that Lee Moss was driving."),
    RFA: ("item:3", "Admit that Lee Moss was driving."),
}
ASK = "Please correct all three sets to reflect who was actually driving."
QUOTE = "correct all three sets to reflect who was actually driving"


def _reply(quote: str, touched: tuple[str, ...], left: list[dict[str, str]] | None = None) -> dict[str, Any]:
    changes = [_change(quote, _FIX[f][0], "whole", "replace", _FIX[f][1], file=f, cites=[REPORT]) for f in touched]
    return {"changes": changes, **({coverage.KEY: left} if left is not None else {})}


def _run(tmp: Path, ask: str, runs: dict[str, Any], **more: bytes) -> tuple[Any, Ctx]:
    ctx = Ctx(tmp, ask, {"check": _all_met, **runs}, _sets(**more))
    (tmp / "matter" / REPORT).write_text("Driver of vehicle 1: Lee Moss. Passenger: Ana Ruiz.\n")
    return _through(ctx, SPEC, "discovery_set"), ctx


def _left(file: str, quote: str = "reflect who was actually driving", why: str = "It names no driver.") -> dict:
    return {"file": file, "quote": quote, "why": why}


def test_a_reply_that_leaves_two_sets_without_a_decision_is_asked_again_then_held_and_nothing_is_filed(
    tmp_path: Path,
) -> None:
    """The measured case: three sets asked for, one changed, nothing said of the other two. FALSIFIER: drop
    coverage.decided from _admitted and the one changed set is filed as the whole revision."""
    once = _reply(QUOTE, (SROG,))
    held, ctx = _run(tmp_path, ASK, {"propose": once, "propose_again": once})
    assert isinstance(held, NeedHelp) and held.stop_code == coverage.SET_UNCHANGED, held
    assert RFPS in held.tried and RFA in held.tried and ctx.effects == []
    assert ctx.calls == ["propose", "propose_again"]  # asked once more, then held
    assert RFPS in ctx.briefs["propose"] and coverage.KEY in ctx.briefs["propose"]


def test_a_reply_that_changes_every_set_is_filed(tmp_path: Path) -> None:
    got, ctx = _run(tmp_path, ASK, {"propose": _reply(QUOTE, (SROG, RFPS, RFA))})
    assert isinstance(got, Done), got
    assert {SROG, RFPS, RFA} <= {p["name"] for p in ctx.effects}


def test_a_set_left_with_the_requests_own_words_is_judged_by_the_checker_and_filed_when_met(tmp_path: Path) -> None:
    """A correction that touches nothing in one set leaves it, with the request's words and a reason; the
    checker sees that set beside the changes and judges it, and the set is not filed again."""
    reply = _reply(QUOTE, (SROG, RFA), [_left(RFPS)])
    got, ctx = _run(tmp_path, ASK, {"propose": reply})
    assert isinstance(got, Done), got
    assert {p["name"] for p in ctx.effects} >= {SROG, RFA} and RFPS not in {p["name"] for p in ctx.effects}
    assert "no_change" in ctx.briefs["check"] and RFPS in ctx.briefs["check"]


def test_a_set_left_that_the_request_asks_of_fails_the_check_and_nothing_is_filed(tmp_path: Path) -> None:
    reply = _reply(QUOTE, (SROG, RFA), [_left(RFPS)])

    def verdicts(ctx: Ctx) -> dict[str, Any]:
        rows = [{"id": 1, "verdict": "met", "say": ""}, {"id": 2, "verdict": "met", "say": ""}]
        return {"changes": [*rows, {"id": coverage.ROW_BASE + 1, "verdict": "not_met", "say": "It asks all three."}]}

    held, ctx = _run(tmp_path, ASK, {"propose": reply, "check": verdicts})
    assert isinstance(held, NeedHelp) and held.stop_code == "revise_check_failed" and RFPS in held.tried, held
    assert ctx.effects == []


@pytest.mark.parametrize(
    "left,why",
    [
        (_left(RFPS, quote="the production set is fine as it is"), "not the request's own words"),
        (_left("Mediation Brief.docx"), "no delivered set"),
        (_left(SROG), "both changes and leaves"),
        (_left(RFPS, why=""), "no reason"),
    ],
)
def test_a_decision_code_cannot_take_is_refused(tmp_path: Path, left: dict[str, str], why: str) -> None:
    reply = _reply(QUOTE, (SROG, RFA), [left, _left(RFPS)] if left["file"] != RFPS else [left])
    held, ctx = _run(tmp_path, ASK, {"propose": reply, "propose_again": reply})
    assert isinstance(held, NeedHelp) and held.stop_code == coverage.SET_UNCHANGED and why in held.tried, held
    assert ctx.effects == []


def test_a_request_about_one_set_leaves_the_others_with_its_own_words(tmp_path: Path) -> None:
    ask = "Please correct the special interrogatories to reflect who was actually driving."
    quote = "correct the special interrogatories to reflect who was actually driving"
    reply = _reply(quote, (SROG,), [_left(RFPS, quote="the special interrogatories"),
                                    _left(RFA, quote="the special interrogatories")])  # fmt: skip
    got, ctx = _run(tmp_path, ask, {"propose": reply})
    assert isinstance(got, Done), got
    assert {p["name"] for p in ctx.effects} == {SROG}


def test_an_index_of_exhibits_beside_the_sets_is_never_a_set_to_decide(tmp_path: Path) -> None:
    """The index is laid out beside the sets and named like the production set: it is never in scope."""
    index_name = "Index Exhibits Production, Set 1 - Vale - 2026-01-05.docx"
    docs = {n: units.read(d) for n, d in _sets(**{index_name: _index("A", "B")}).items()}
    assert coverage.scope(docs) == sorted([SROG, RFPS, RFA])
    got, _ctx = _run(tmp_path, ASK, {"propose": _reply(QUOTE, (SROG, RFPS, RFA))}, **{index_name: _index("A", "B")})
    assert isinstance(got, Done), got


def test_one_condition_briefs_and_decides_a_single_set_and_marks_another_requests_sets() -> None:
    """Review of #4655: with one set in scope the brief said nothing while the rule still demanded an entry.
    The brief and the rule now share one condition, any set in scope."""
    docs = {SROG: units.read(_sets()[SROG])}
    assert coverage.KEY in coverage.brief(docs) and coverage.scope(docs) == [SROG]
    both = {n: units.read(d) for n, d in _sets().items()}
    told = coverage.brief(both, {RFA: {"delivery": "job-other", "role": "draft", "elsewhere": "1"}})
    assert f"- {RFA} (filed for another request" in told and f"- {SROG}\n" in told


_INDEX_ASK = 'In the index of exhibits, please change "EXHIBIT B: CLINIC RECORDS 2" to read MEDICAL BILLS.'
_INDEX_QUOTE = 'change "EXHIBIT B: CLINIC RECORDS 2" to read MEDICAL BILLS'


def _index_change(tmp: Path, left: list[dict[str, str]] | None) -> tuple[Any, Matter]:
    """The reviewer's probe: one set delivered, the change to its index of exhibits alone."""
    delivered = {RFP: _rfp(), INDEX: _index("A", "B", "C", "D"), **{n: b"%PDF x" for n in PDFS}}
    docs = {n: units.read(d) for n, d in delivered.items() if n.endswith(".docx")}
    (t,) = named.pin(_INDEX_ASK, docs)
    new = docs[t.file].unit(t.unit).parts[t.part].replace("EXHIBIT B: CLINIC RECORDS 2", "EXHIBIT B: MEDICAL BILLS")
    reply: dict[str, Any] = {"changes": [_change(_INDEX_QUOTE, t.unit, t.part, "replace", new, file=t.file)]}
    if left is not None:
        reply[coverage.KEY] = left
    ctx = Matter(tmp, _INDEX_ASK, {"propose": reply, "propose_again": reply, "check": _all_met}, delivered)
    ctx.came, ctx.cut_queries = _came("exhibit", "exhibit_index", pdfs=True), []
    return _through(ctx), ctx


def test_a_one_set_delivery_whose_change_is_to_its_index_is_briefed_and_filed_with_the_set_left(
    tmp_path: Path,
) -> None:
    left = [{"file": RFP, "quote": "In the index of exhibits", "why": "The change is to the index alone."}]
    got, ctx = _index_change(tmp_path, left)
    assert isinstance(got, Done), got
    assert coverage.KEY in ctx.briefs["propose"] and RFP in ctx.briefs["propose"]
    assert ctx.calls[:1] == ["propose"] and "propose_again" not in ctx.calls
    assert {p["name"] for p in ctx.effects} == {INDEX}


def test_a_one_set_delivery_whose_reply_ignores_the_brief_is_asked_once_more_then_held(tmp_path: Path) -> None:
    held, ctx = _index_change(tmp_path, None)
    assert isinstance(held, NeedHelp) and held.stop_code == coverage.SET_UNCHANGED, held
    assert coverage.KEY in ctx.briefs["propose_again"] and ctx.effects == []


def test_a_one_set_delivery_with_a_change_to_the_set_itself_needs_no_entry(tmp_path: Path) -> None:
    ask = "Please correct the special interrogatories to reflect who was actually driving."
    quote = "correct the special interrogatories to reflect who was actually driving"
    ctx = Ctx(tmp_path, ask, {"propose": _reply(quote, (SROG,)), "check": _all_met}, {SROG: _sets()[SROG]})
    (tmp_path / "matter" / REPORT).write_text("Driver of vehicle 1: Lee Moss. Passenger: Ana Ruiz.\n")
    got = _through(ctx, SPEC, "discovery_set")
    assert isinstance(got, Done), got
    assert {p["name"] for p in ctx.effects} == {SROG} and ctx.calls[:1] == ["propose"]
