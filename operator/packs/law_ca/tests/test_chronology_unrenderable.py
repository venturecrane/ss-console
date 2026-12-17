"""A page whose picture cannot be made is the page's, never the job's (review, 2026-12-07).

The seat refuses the ``page_image`` read of a page it cannot render (``page_unrenderable``); before, the
failure reached the runner as its own defect and set the whole job aside. Each case runs the fictional
matter end to end with one page's picture refused, at each place a picture is asked for: the sorter's
first pages and the read (one page, two places), the image reads that check values (``cite``), and the
transcriber of a scanned page (``labels``). The job delivers and the notes name the page to be read by hand. A page the seat cannot
render fails every time, so it counts as settled for its file's coverage: the file is covered, a later
update reads none of it again (its visits would go in twice), and only the pages actually read are debited
(second review, 2026-12-08). A page that was read (by its text layer, or before the picture failed) stays
covered and debited.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.tests import chron_support as kind

PALO, ORTHO = "Palo_Verde_PT_Records.pdf", "Saguaro_Valley_Ortho_Notes.pdf"
EVERY_FILE = {ORTHO, PALO, "Saguaro_Valley_Imaging.pdf", "Saguaro_Valley_Billing.pdf"}
ALL_PAGES = 12  # the matter's records and bills, every page read and debited when nothing is refused


class Unrenderable(kind.Ctx):
    """The fictional matter with ``pages`` of ``file`` given no text layer, and their pictures refused while
    ``steps`` run (every step when None), as the seat refuses one through the runner's pipe."""

    def __init__(
        self,
        tmp: Path,
        file: str,
        *pages: int,
        textless: bool = True,
        steps: set[str] | None = None,
        case: str = "new",
        **over: Any,
    ) -> None:
        super().__init__(tmp, case, **over)
        self.refused, self.steps = {(file, n) for n in pages}, steps
        self.asked: list[str] = []
        if textless:
            manifest = json.loads((self.records / "manifest.json").read_text())
            for f in manifest["files"]:
                for p in f["pages"]:
                    if (f["file"], p["page"]) in self.refused:
                        p.update({"has_text_layer": False, "text": None, "image": None})
            (self.records / "manifest.json").write_text(json.dumps(manifest))

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "page_image" and (query["file"], query["page"]) in self.refused:
            self.asked.append(self.step)
            if self.steps is None or self.step in self.steps:
                raise RuntimeError("ReadRefused: page_unrenderable: the page could not be rendered (pdftoppm exit 1)")
            # rendered: the fixture's text stands in for the picture, as the stand-in reader expects
            folder = kind.FIXTURE / "records" / Path(query["file"]).stem
            seen = folder / f"page-{query['page']:02d}.image.txt"
            return {"path": str(seen if seen.is_file() else folder / f"page-{query['page']:02d}.txt")}
        return super().read(target, query)


def _delivered(ctx: Unrenderable) -> tuple[str, dict[str, Any]]:
    last, outcome = kind.run(ctx)
    assert last == "file", (last, outcome)
    notes = kind.text_of(kind.filed(ctx, "Medical Chronology - Review Notes.docx"))
    return notes, ctx.results["file"]


def _covered(filed: dict[str, Any]) -> set[str]:
    return {c["file"] for c in filed["covered"]}


def _read_of(filed: dict[str, Any], file: str) -> list[int]:
    return next(c["pages"] for c in filed["read"] if c["file"] == file)


def test_a_first_page_that_cannot_be_rendered_is_named_its_file_covered_and_only_the_pages_read_debited(
    tmp_path: Path,
) -> None:
    ctx = Unrenderable(tmp_path, PALO, 2)
    notes, filed = _delivered(ctx)
    assert ctx.asked[:1] == ["inventory"] and "pages" in ctx.asked  # the sorter's first pages, then the read
    assert f"{PALO} p. 2 could not be opened as a picture, so it was not read" in notes
    assert notes.count(f"{PALO} p. 2") == 1  # named once, never also as a page whose reader named no one
    assert _covered(filed) == EVERY_FILE  # never read again: the page fails every time
    assert _read_of(filed, PALO) == [1, 3, 4] and filed["pages_read"] == ALL_PAGES - 1  # p. 2 never debited
    batches = ctx.results["pages"]["batches"]
    assert {"file": PALO, "page": 2} not in [p for b in batches for p in b["pages"]]


def test_a_later_page_that_cannot_be_rendered_for_the_read_is_named_and_never_debited(tmp_path: Path) -> None:
    ctx = Unrenderable(tmp_path, PALO, 3)
    notes, filed = _delivered(ctx)
    assert ctx.asked[:1] == ["pages"]  # not a first page: only the read asks for it
    assert f"{PALO} p. 3 could not be opened as a picture, so it was not read" in notes
    assert _covered(filed) == EVERY_FILE
    assert _read_of(filed, PALO) == [1, 2, 4] and filed["pages_read"] == ALL_PAGES - 1


def test_an_update_after_an_unrenderable_page_reads_none_of_its_file_again(tmp_path: Path) -> None:
    # The second review (2026-12-08): left uncovered, the file's readable pages were read, paid for and
    # written again by every update, their visits inserted twice; the page fails every time.
    (tmp_path / "new").mkdir()
    (tmp_path / "update").mkdir()
    first = Unrenderable(tmp_path / "new", PALO, 2)
    _notes, filed = _delivered(first)
    covered = [c["file_id"] or c["file"] for c in filed["covered"]]
    update = Unrenderable(tmp_path / "update", PALO, 2, case="update")
    (update.tmp / "covered.json").write_text(json.dumps({"covered": covered}))
    last, outcome = kind.run(update, until="pages")
    assert last == "pages", (last, outcome)
    planned = update.results["pages"]
    assert PALO not in {f["file"] for f in planned["files"]}  # nothing of it planned, read or written again
    assert all(p["file"] != PALO for b in planned["batches"] for p in b["pages"])
    assert "pages" not in update.asked and "inventory" not in update.asked  # p. 2 is not even asked again


def test_a_file_whose_first_pages_all_cannot_be_rendered_skips_the_sort_and_is_read(tmp_path: Path) -> None:
    # The second review (2026-12-08): shown with nothing, the sorter could judge it "other" and set it aside
    # unread, and no note named its pages. Such a file is not judged: it is read as a record.
    def unseen_is_other(listed: dict[str, Any]) -> dict[str, Any]:
        """The correct sorter, except that a file it is shown nothing of looks like nothing it knows."""
        judged = kind.sorter()(listed)
        unseen = {f["file"] for f in listed["files"] if not f["first_pages"]}
        for f in judged["files"]:
            if f["file"] in unseen:
                f.update({"kind": "other", "reason": "unclassified"})
        return judged

    ctx = Unrenderable(tmp_path, PALO, 1, 2, sorter=unseen_is_other)
    notes, filed = _delivered(ctx)
    assert PALO in {f["file"] for f in ctx.results["pages"]["files"]}  # read, not set aside
    for n in (1, 2):
        assert f"{PALO} p. {n} could not be opened as a picture, so it was not read" in notes
    assert _read_of(filed, PALO) == [3, 4]


def test_a_page_read_by_its_text_whose_picture_cannot_be_made_for_a_value_check_is_named_and_stays_read(
    tmp_path: Path,
) -> None:
    ctx = Unrenderable(tmp_path, ORTHO, 1, textless=False)  # read by its text layer; only cite asks a picture
    notes, filed = _delivered(ctx)
    assert ctx.asked == ["cite"]
    # The notes say in plain words why its picture could not be made; the seat's own words stay in the result.
    said = f"{ORTHO} p. 1 could not be opened as a picture (the page could not be rendered); its text was checked"
    assert said in notes and "pdftoppm" not in notes and "page_unrenderable" not in notes
    assert "page_unrenderable" in ctx.results["cite"]["unshown"][0]["reason"]
    assert _covered(filed) == EVERY_FILE  # it was read: covered and debited as every other page
    assert filed["pages_read"] == ALL_PAGES


def test_a_scanned_page_whose_picture_cannot_be_made_for_the_transcriber_reads_as_failed_and_is_named(
    tmp_path: Path,
) -> None:
    ctx = Unrenderable(tmp_path, PALO, 4, steps={"labels"})  # rendered for the read; not for the transcriber
    notes, filed = _delivered(ctx)
    assert "labels" in ctx.asked
    assert ctx.results["labels"]["failed_pages"] == [f"{PALO}#4"]
    assert not [k for k, _ in ctx.calls if k.startswith("transcribe:")], "no run for a group with no picture"
    assert f"{PALO} p. 4 has no text layer and could not be read from its image" in notes
    assert _covered(filed) == EVERY_FILE
    assert filed["pages_read"] == ALL_PAGES


IMAGING = "Saguaro_Valley_Imaging.pdf"


def test_a_file_no_page_of_which_can_be_rendered_is_covered_with_nothing_debited(tmp_path: Path) -> None:
    # The third review (2026-12-08): left uncovered, every later update planned it again, read nothing of
    # it, counted its pages against the allowance and went to help instead of asking no_new_records.
    ctx = Unrenderable(tmp_path, IMAGING, 1, 2)
    notes, filed = _delivered(ctx)
    for n in (1, 2):
        assert f"{IMAGING} p. {n} could not be opened as a picture, so it was not read" in notes
    assert _covered(filed) == EVERY_FILE  # covered, so no later update plans it again
    assert _read_of(filed, IMAGING) == [] and filed["pages_read"] == ALL_PAGES - 2  # nothing of it debited


def test_an_update_with_nothing_new_after_an_unrenderable_file_asks_no_new_records(tmp_path: Path) -> None:
    (tmp_path / "new").mkdir()
    (tmp_path / "update").mkdir()
    _notes, filed = _delivered(Unrenderable(tmp_path / "new", IMAGING, 1, 2))
    update = Unrenderable(tmp_path / "update", IMAGING, 1, 2, case="update")
    # Nothing new since: the matter's only other file was covered by a delivery between the two.
    covered = [c["file_id"] or c["file"] for c in filed["covered"]] + ["Palo_Verde_PT_Records_2.pdf"]
    (update.tmp / "covered.json").write_text(json.dumps({"covered": covered}))
    last, outcome = kind.run(update, until="inventory")
    assert (last, getattr(outcome, "question_code", None)) == ("inventory", "no_new_records")
    assert update.asked == []  # its pages are neither asked for nor counted again
