"""A delivered file's role is decided from the file, and every named set gets a change (2026-12-14).

Two causes, measured on one revision finished by hand that day:

1. The three oldest deliveries that filed exhibits recorded the exhibit PDFs and the index of exhibits as
   "draft". The revision laid the index out as a set document and never laid the PDFs out, so a change naming
   an exhibit that exists was refused as naming one no exhibit is. Now the labels the delivery filed are read
   from its own files (the index's listing first, an exhibit PDF's name beside it), and each file's role is
   decided from the file wherever the recorded one is missing or contradicts it.
2. The request asked for all three discovery sets, and the reply changed one. Now a revision is held
   (``revise_set_unchanged``) before anything is written when a set the request names has no admitted change.

Every party, matter, file name and label here is invented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents.revise import coverage, exhibits, units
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


# ---- every set the request names gets a change ----------------------------------------------------------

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


def _run(tmp: Path, ask: str, quote: str, touched: tuple[str, ...], **more: bytes) -> tuple[Any, Ctx]:
    changes = [_change(quote, _FIX[f][0], "whole", "replace", _FIX[f][1], file=f, cites=[REPORT]) for f in touched]
    ctx = Ctx(tmp, ask, {"propose": {"changes": changes}, "check": _all_met}, _sets(**more))
    (tmp / "matter" / REPORT).write_text("Driver of vehicle 1: Lee Moss. Passenger: Ana Ruiz.\n")
    return _through(ctx, SPEC, "discovery_set"), ctx


ALL_THREE = ("Please correct all three sets to reflect who was actually driving.",
             "correct all three sets to reflect who was actually driving")  # fmt: skip
BY_TYPE = ("Please correct the SROG, RFP and RFA to reflect who was actually driving.",
           "correct the SROG, RFP and RFA to reflect who was actually driving")  # fmt: skip


@pytest.mark.parametrize("ask,quote", [ALL_THREE, BY_TYPE])
def test_a_request_naming_three_sets_whose_reply_changes_one_is_held_and_nothing_is_filed(
    tmp_path: Path, ask: str, quote: str
) -> None:
    """FALSIFIER: drop coverage.unchanged from build and the one changed set is filed as the whole revision."""
    held, ctx = _run(tmp_path, ask, quote, (SROG,))
    assert isinstance(held, NeedHelp) and held.stop_code == coverage.SET_UNCHANGED, held
    assert RFPS in held.tried and RFA in held.tried and ctx.effects == []


@pytest.mark.parametrize("ask,quote", [ALL_THREE, BY_TYPE])
def test_a_request_naming_three_sets_whose_reply_changes_all_three_is_filed(
    tmp_path: Path, ask: str, quote: str
) -> None:
    got, ctx = _run(tmp_path, ask, quote, (SROG, RFPS, RFA))
    assert isinstance(got, Done), got
    assert {SROG, RFPS, RFA} <= {p["name"] for p in ctx.effects}


def test_a_request_naming_one_set_whose_reply_changes_it_is_filed(tmp_path: Path) -> None:
    ask = "Please correct the special interrogatories to reflect who was actually driving."
    got, ctx = _run(tmp_path, ask, "correct the special interrogatories to reflect who was actually driving", (SROG,))
    assert isinstance(got, Done), got
    assert {p["name"] for p in ctx.effects} == {SROG}


def test_an_index_of_exhibits_beside_the_sets_is_never_a_set_the_request_names(tmp_path: Path) -> None:
    """The index is laid out beside the sets, named like the production set: "all three sets" is the three."""
    index_name = "Index Exhibits Production, Set 1 - Vale - 2026-01-05.docx"
    docs = {n: units.read(d) for n, d in _sets(**{index_name: _index("A", "B")}).items()}
    assert coverage.named_sets(ALL_THREE[0], docs) == sorted([SROG, RFPS, RFA])
    got, _ctx = _run(tmp_path, *ALL_THREE, (SROG, RFPS, RFA), **{index_name: _index("A", "B")})
    assert isinstance(got, Done), got


@pytest.mark.parametrize(
    "ask,named",
    [
        ("Correct the RFA to match the SROG responses on who was driving.", [RFA]),
        ("Fix each set so it says Lee Moss was driving.", sorted([SROG, RFPS, RFA])),
        ("Change the answer to every request in the RFA to say Lee Moss was driving.", [RFA]),
        ("Please correct the Special Interrogatories Set One to say Lee Moss was driving.", [SROG]),
    ],
)
def test_the_sets_a_request_names_are_read_by_code_from_its_words(ask: str, named: list[str]) -> None:
    """A set named as where something already is, is no set to change; "every request" is the items of one."""
    docs = {n: units.read(d) for n, d in _sets().items()}
    assert coverage.named_sets(ask, docs) == named
