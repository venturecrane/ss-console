"""A revision's new exhibits after the bug review of #4446 (2026-12-08), each fault with the input that showed it.

- Two delivered exhibits of one name are laid out as "Exhibit A (filed copy 1 of 2).pdf": their label was
  not read, and a new exhibit took A again.
- A thread of two deliveries: a new exhibit is labelled on from its own document's delivery, and held when
  that label is already an exhibit's elsewhere on the matter.
- The old lane filed its index of exhibits as a Word file of its own: a new exhibit's lines go there,
  revised and proven like any revised document, and the new exhibit beside its set.
- A new exhibit opens with its cover, as the firm's other exhibits do.
- A cut the Doorway refuses holds under the declared stop, never failing the step.

Every name, matter and file is invented.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents.revise import exhibits, units
from packs.law_ca.tests import revise_support as rs
from packs.law_ca.tests.test_revise_flow import _BOLD, RFP, Ctx, _all_met, _change, _filed, _set_doc, _through
from workrunner.api import Done, NeedHelp

ASK = "Please attach the scene photos as an exhibit to the response to RFP 1."
QUOTE = "attach the scene photos as an exhibit to the response to RFP 1"
INDEX_FILE = "Responses to RFP Set One - Index of Exhibits.docx"


class Matter(Ctx):
    """The stand-in Ctx with the seat's ``deliveries`` read, a cover maker, and cuts by pieces."""

    came: dict[str, dict[str, str]] | None = None
    covers = False
    refuse: Exception | None = None

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == exhibits.DELIVERIES:
            if self.came is None:
                raise KeyError("no deliveries read here")
            self.reads.append(target)
            return self.came
        if target == "exhibit_cover":
            if not self.covers:
                raise KeyError("no cover maker here")
            cover = self.tmp / f"cover-{query['exhibit']}.pdf"
            cover.write_bytes(b"%PDF cover")
            return {"path": str(cover)}
        if target == "cut_pages" and self.refuse is not None:
            raise self.refuse
        if target == "cut_pages" and query.get("pieces"):
            self.reads.append(target)
            out = self.tmp / f"cut-{len(self.reads)}.pdf"
            out.write_bytes(b"%PDF " + json.dumps(query).encode())
            self.cut_queries.append(query)
            return {"path": str(out)}
        if target == "cut_pages":
            self.cut_queries.append(query)
        return super().read(target, query)

    cut_queries: list[dict[str, Any]]


def _index(*lines: str) -> str:
    p, r = rs.para, rs.run
    return p(r("INDEX OF EXHIBITS", _BOLD)) + "".join(p(r(line)) for line in lines)


def _ctx(tmp: Path, mention: str, delivered: dict[str, bytes], **more: Any) -> Matter:
    changes = [
        _change(QUOTE, "item:1", "whole", "replace", mention, file=RFP),
        _change(QUOTE, "", "whole", "exhibit_add", file=RFP, source={"file": "101 Scene Photos.pdf", "pages": ["1-2"]},
                responses=[1], thing="the scene photos"),
    ]  # fmt: skip
    ctx = Matter(tmp, ASK, {"propose": {"changes": changes}, "check": _all_met}, delivered)
    ctx.pdfs = {"101 Scene Photos.pdf": (2_000, 2)}
    ctx.cut_queries = []
    for k, v in more.items():
        setattr(ctx, k, v)
    return ctx


def _rfp(index: str = "") -> bytes:
    return _set_doc("RESPONSES TO REQUESTS FOR PRODUCTION, SET ONE", "REQUEST FOR PRODUCTION", 2, index=index)


def _new_exhibit(ctx: Matter) -> dict[str, Any]:
    return next(p for p in ctx.effects if p["name"].startswith("Exhibit") and not p.get("revises"))


def test_two_filed_copies_of_one_exhibit_still_carry_its_label(tmp_path: Path) -> None:
    delivered = {
        RFP: _rfp(_index("EXHIBIT A: MEDICAL RECORDS", "1. Mesa records.pdf (3 pages)")),
        "Exhibit A (filed copy 1 of 2).pdf": b"%PDF a1",
        "Exhibit A (filed copy 2 of 2).pdf": b"%PDF a2",
    }
    ctx = _ctx(tmp_path, "Responding Party produces the scene photographs as Exhibit B.", delivered)
    assert isinstance(_through(ctx), Done), ctx.saved
    assert "Exhibit B" in ctx.briefs["propose"] and _new_exhibit(ctx)["name"] == "Exhibit B - Scene Photos.pdf"


def test_a_new_exhibit_is_labelled_on_from_its_own_documents_delivery(tmp_path: Path) -> None:
    """The set's own delivery numbered its exhibits 1 and 2; another delivery in the thread lettered one A.
    The new exhibit is 3, after its own delivery's, never B after the other's."""
    delivered = {
        RFP: _rfp(_index("EXHIBIT 1: MEDICAL RECORDS", "1. Mesa records.pdf (3 pages)")),
        "Exhibit 1 - MEDICAL RECORDS.pdf": b"%PDF 1",
        "Exhibit 2 - MEDICAL BILLS.pdf": b"%PDF 2",
        "Exhibit A - WAGE LETTER.pdf": b"%PDF a",
    }
    came = {n: {"delivery": "job-set", "role": "exhibit"} for n in delivered}
    came[RFP]["role"] = "draft"
    came["Exhibit A - WAGE LETTER.pdf"]["delivery"] = "job-other"
    ctx = _ctx(tmp_path, "Responding Party produces the scene photographs as Exhibit 3.", delivered, came=came)
    assert isinstance(_through(ctx), Done), ctx.saved
    assert "Exhibit 3" in ctx.briefs["propose"] and _new_exhibit(ctx)["name"] == "Exhibit 3 - Scene Photos.pdf"


def test_a_label_already_an_exhibit_elsewhere_on_the_matter_holds_before_any_paid_run(tmp_path: Path) -> None:
    """The set's own delivery filed no exhibit, so its next is A; the thread's other delivery filed an
    Exhibit A. Held under the declared stop, before the propose run."""
    delivered = {RFP: _rfp(_index()), "Exhibit A - MEDICAL RECORDS.pdf": b"%PDF a"}
    came = {RFP: {"delivery": "job-set", "role": "draft"},
            "Exhibit A - MEDICAL RECORDS.pdf": {"delivery": "job-other", "role": "exhibit"}}  # fmt: skip
    ctx = _ctx(tmp_path, "Responding Party produces the scene photographs as Exhibit A.", delivered, came=came)
    held = _through(ctx)
    assert isinstance(held, NeedHelp) and held.stop_code == exhibits.STOP_LABEL_TAKEN, held
    assert ctx.calls == [] and ctx.effects == []


def test_a_separate_index_file_takes_the_new_exhibits_lines_and_the_exhibit_goes_beside_its_set(
    tmp_path: Path,
) -> None:
    """The old lane filed "Index of Exhibits" as its own Word file beside the responses (role exhibit_index):
    the new exhibit held as revise_unproven. Its lines now go into that file, a new version of it proven like
    any revised document, filed with its role; the new exhibit is filed beside the set it belongs to."""
    index = rs.docx(_index("EXHIBIT A: MEDICAL RECORDS", "1. Mesa records.pdf (3 pages)"))
    delivered = {RFP: _rfp(), INDEX_FILE: index, "Exhibit A - MEDICAL RECORDS.pdf": b"%PDF a"}
    came = {RFP: {"delivery": "job-set", "role": "draft"}, INDEX_FILE: {"delivery": "job-set", "role": "exhibit_index"},
            "Exhibit A - MEDICAL RECORDS.pdf": {"delivery": "job-set", "role": "exhibit"}}  # fmt: skip
    ctx = _ctx(tmp_path, "Responding Party produces the scene photographs as Exhibit B.", delivered, came=came)
    assert isinstance(_through(ctx), Done), ctx.saved
    filed = {p["name"]: p for p in ctx.effects}
    assert filed[INDEX_FILE]["revises"] == INDEX_FILE and filed[INDEX_FILE]["role"] == "exhibit_index"
    lines = units.read(_filed(ctx, INDEX_FILE)).unit("exhibit_index").parts["whole"].splitlines()
    before = units.read(index).unit("exhibit_index").parts["whole"].splitlines()
    assert lines[: len(before)] == before  # the index's own lines, as they were
    assert lines[-2:] == ["EXHIBIT B: Scene Photos", "1. Scene Photos.pdf (2 pages; Request No. 1)"]
    assert (
        filed["Exhibit B - Scene Photos.pdf"]["beside"] == RFP
        and "revises" not in filed["Exhibit B - Scene Photos.pdf"]
    )
    assert filed[RFP]["revises"] == RFP


def test_a_new_exhibit_opens_with_its_cover(tmp_path: Path) -> None:
    delivered = {RFP: _rfp(_index("EXHIBIT A: MEDICAL RECORDS", "1. Mesa records.pdf (3 pages)")),
                 "Exhibit A - MEDICAL RECORDS.pdf": b"%PDF a"}  # fmt: skip
    ctx = _ctx(tmp_path, "Responding Party produces the scene photographs as Exhibit B.", delivered, covers=True)
    assert isinstance(_through(ctx), Done), ctx.saved
    assert ctx.cut_queries == [
        {"matter": "M-1", "pieces": [{"cover": "B"}, {"file": "101 Scene Photos.pdf", "pages": [1, 2]}]}
    ]


@pytest.mark.parametrize(
    "refusal,stop",
    [
        (
            ValueError("cut_oversize: 101 Scene Photos.pdf pages 1, 2 came out at 90000000 bytes"),
            exhibits.STOP_TOO_LARGE,
        ),
        (ValueError("cut_unreadable: 101 Scene Photos.pdf pages 1, 2: not a PDF"), exhibits.STOP_NO_SOURCE),
        (KeyError("pages outside the file"), exhibits.STOP_NO_SOURCE),
    ],
)
def test_a_cut_the_doorway_refuses_holds_under_the_declared_stop(tmp_path: Path, refusal: Exception, stop: str) -> None:
    delivered = {RFP: _rfp(_index("EXHIBIT A: MEDICAL RECORDS", "1. Mesa records.pdf (3 pages)")),
                 "Exhibit A - MEDICAL RECORDS.pdf": b"%PDF a"}  # fmt: skip
    new = _ctx(tmp_path / "new", "Responding Party produces the scene photographs as Exhibit B.", delivered,
               refuse=refusal)  # fmt: skip
    held = _through(new)
    assert isinstance(held, NeedHelp) and held.stop_code == stop and new.effects == [], held
    quote = "append pages 1-2 of the scene photos to Exhibit A"
    append = _change(quote, "", "whole", "exhibit_add", file=RFP, exhibit="Exhibit A - MEDICAL RECORDS.pdf",
                     mode="append", source={"file": "101 Scene Photos.pdf", "pages": [1, 2]})  # fmt: skip
    old = Matter(tmp_path / "old", f"Please {quote}.", {"propose": {"changes": [append]}, "check": _all_met}, delivered)
    old.pdfs = {"101 Scene Photos.pdf": (2_000, 2), "Exhibit A - MEDICAL RECORDS.pdf": (2_000, 3)}
    old.cut_queries, old.refuse = [], refusal
    held = _through(old)
    assert isinstance(held, NeedHelp) and held.stop_code == stop and old.effects == [], held
