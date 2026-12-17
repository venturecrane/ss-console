"""The visit-facts method's review notes: the pages its chronology does not hold are listed, as the pages whose
leaves out are, and a visit with no date of service reads as one. Every file, name and date here
is invented.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common, paper, visit_steps
from packs.law_ca.tests import chron_support as cs, visit_support as vs
from workrunner.api import Done

NOTES = "Medical Chronology - Review Notes.docx"


def test_a_page_whose_transcription_failed_is_listed_in_the_notes(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    ctx.over["transcribe:"] = {"transcripts.json": {"pages": []}}  # the picture page comes back unread
    vs.measure_passes(ctx)  # the stand-in fact reader still states that page's facts; no real one would
    step, outcome = cs.run(ctx)
    # The page left out makes an entry no visit date dates: the chronology holds as not done (2026-12-16), and
    # the page is in the notes' list of pages left out with its reason.
    assert step == "file" and getattr(outcome, "stop_code", None) == "entries_undated", (step, outcome)
    said = paper.review_notes(cs.load_words(), {"left_out": visit_steps.left_out(ctx)})
    assert f"{vs.PT} p. 2 has no text layer and could not be read from its image" in cs.text_of(said)


class _Refused(vs.Ctx):
    """The method's matter with its picture page left for the seat to render, which it refuses
    (``page_unrenderable``)."""

    def __init__(self, tmp: Path) -> None:
        super().__init__(tmp)
        manifest = json.loads((self.records / "manifest.json").read_text())
        for f in manifest["files"]:
            for page in f["pages"]:
                if page.get("image"):
                    page["image"] = None
        (self.records / "manifest.json").write_text(json.dumps(manifest))

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "page_image":
            raise RuntimeError("ReadRefused: page_unrenderable: the page could not be rendered (pdftoppm exit 1)")
        return super().read(target, query)


def test_a_picture_page_the_seat_cannot_render_is_never_sent_to_transcribe_and_is_named_in_the_notes(
    tmp_path: Path,
) -> None:
    ctx = _Refused(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert not [k for k, _ in ctx.calls if k.startswith("transcribe:")], "an empty transcription run is never paid"
    notes = cs.text_of(cs.filed(ctx, NOTES))
    assert f"{vs.PT} p. 2 could not be opened as a picture, so it was not read" in notes


class _Held:
    """The results ``left_out`` reads, as a job of the method holds them."""

    def __init__(self, method: str, failed: list[str], residual: list[list[Any]], bills: list[str]) -> None:
        self.results = {
            "pages": {"method": method, "bills": bills},
            "labels": {"failed_pages": failed},
            "visits": {"residual": residual, "visits": []},
        }

    def result_of(self, step: str) -> Any:
        return self.results[step]


RESIDUAL = [["a.pdf", 1, "billing"], ["a.pdf", 2, "nonrecord"], ["a.pdf", 3, "undated"], ["a.pdf", 4, "partial"],
            ["b.pdf", 1, "undated"], ["b.pdf", 2, "billing"]]  # fmt: skip


def test_the_cuts_residual_pages_but_a_bills_bill_pages_and_failed_transcriptions_are_the_left_out_pages() -> None:
    held = _Held(common.VISIT_FACTS, ["b.pdf#1"], RESIDUAL, bills=["a.pdf"])  # a.pdf was sorted as a bill
    assert visit_steps.left_out(held) == [
        {"file": "b.pdf", "page": 1, "code": "transcription_failed"},
        {"file": "a.pdf", "page": 2, "code": "nonrecord"},
        {"file": "a.pdf", "page": 3, "code": "undated"},
        {"file": "a.pdf", "page": 4, "code": "partial"},
        {"file": "b.pdf", "page": 2, "code": "billing"},  # a record's page read as a bill is named
    ]


def test_each_left_out_reason_has_its_line_and_an_undated_visit_reads_as_one() -> None:
    said = common.words(cs.KIND)
    found = {
        "left_out": [{"file": "a.pdf", "page": n, "code": c} for n, c in
                     enumerate(("transcription_failed", "nonrecord", "undated", "partial", "billing"), 1)],
        "not_written": [{"date": "", "provider": said["no_facility"]}, {"date": "03/04/2025", "provider": "Clinic"}],
    }  # fmt: skip
    notes = cs.text_of(paper.review_notes(said, found))
    assert "a.pdf p. 1 has no text layer" in notes and "a.pdf p. 2 is not a medical record page" in notes
    assert "a.pdf p. 3 names no date of service" in notes and "a.pdf p. 4: some of its lines" in notes
    assert "a.pdf p. 5 reads as a bill" in notes
    assert "A visit with no date of service (no facility named) was read" in notes
    assert "A visit of 03/04/2025 (Clinic) was read" in notes and "A visit of  (" not in notes


def test_a_visit_whose_reviser_or_gap_run_came_back_empty_twice_is_named_in_the_notes(tmp_path: Path) -> None:
    ctx = vs.Ctx(tmp_path)
    ctx.over["revise:v002:0.0"] = {"additions.json": {"proposals": "none"}}  # and its :again
    ctx.over["gap:v003:0.0"] = {"rows.json": {"none": True}}  # and its :again
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    notes = cs.text_of(cs.filed(ctx, NOTES))
    line = "({}): its second read returned nothing; check that this visit is complete."
    assert f"The visit of 04/02/2025 {line.format(vs.DESERT)}" in notes
    assert f"The visit of 04/09/2025 {line.format(vs.DESERT)}" in notes
    assert "03/04/2025 (NORTHGATE" not in notes.split("Readings that returned nothing", 1)[1]


def test_a_visit_with_no_date_whose_read_came_back_empty_reads_as_one() -> None:
    said = common.words(cs.KIND)
    found = {"empty_reads": [{"date": "", "provider": said["no_facility"]}]}
    assert "The visit with no date of service (no facility named): its second read returned nothing" in cs.text_of(
        paper.review_notes(said, found)
    )
