"""Records laid out before are found where their own lay-out put them (2026-12-14).

A pulled matter is laid out as ``<file id> <name>`` and an email's attachments under the records' own
``.attachments``; the index rebuilt for a saved home looked for each file under its bare name, so every page that
had to be rendered from one failed as ``page_unrenderable``. A rehearsal's replay then showed the sorter 16 of
its 20 files and its saved answers no longer matched (``saved_answer_stale:sort``). The kept ``.index.json``
now says where each file is while it is still there. Every name and file here is invented.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from workrunner_adapters import case_folder, chron_pages, chron_records, readiness_quick, readiness_sweep
from workrunner_adapters.chron_records import ToolFailed
from workrunner_adapters.tests.chron_fakes import FakeTools, fake_eml, fake_pdf


class SourceTools(FakeTools):
    """Renders a page only from a file that is there, as pdftoppm does."""

    def render(self, pdf: Path, page: int, dest: Path) -> None:
        if not pdf.is_file():
            raise ToolFailed("pdftoppm exit 1")
        super().render(pdf, page, dest)


def _pulled_case(tmp: Path) -> Path:
    """A case whose matter was pulled from the seat (``<id> <name>``) and laid out once, with a saved email."""
    case = tmp / "case"
    matter = case / "matter"
    matter.mkdir(parents=True)
    (matter / "a7 Mesa Imaging Scan.pdf").write_bytes(fake_pdf("", ""))  # no text layer: rendered when shown
    (matter / "e2 Records From Clinic.eml").write_bytes(
        fake_eml(("Lab Panel.pdf", fake_pdf("", "")), ("Ledger.pdf", fake_pdf("")))
    )
    chron_records.lay_out(matter, case / "records", SourceTools(), ids=chron_records.split_id)
    return case


def _every_page(records: Path, tools: FakeTools, cuts: Path) -> int:
    rows = json.loads((records / chron_records.MANIFEST).read_text(encoding="utf-8"))["files"]
    made = 0
    for row in rows:
        for page in row["pages"]:
            assert chron_pages.page_image(records, cuts, chron_pages._key(row), page["page"], tools).is_file()
            made += 1
    return made


def test_every_page_of_a_pulled_matter_laid_out_before_renders(tmp_path: Path) -> None:
    case = _pulled_case(tmp_path)
    records = tmp_path / "replay" / "records"
    case_folder.laid_out_before(case, records)
    tools = SourceTools()
    rows = json.loads((records / chron_records.MANIFEST).read_text(encoding="utf-8"))["files"]
    assert any(r.get("parent_file_id") for r in rows) and any(r.get("file_id") == "a7" for r in rows)
    pages = sum(len(r["pages"]) for r in rows)
    assert _every_page(records, tools, tmp_path / "cuts") == len(tools.rendered) == pages >= 3  # scan + attached


def test_a_kept_index_entry_whose_file_is_gone_falls_back_to_the_name(tmp_path: Path) -> None:
    case = tmp_path / "case"
    (case / "matter").mkdir(parents=True)
    (case / "matter" / "Urgent Care.pdf").write_bytes(fake_pdf(""))
    chron_records.lay_out(case / "matter", case / "records", SourceTools(), ids=case_folder.plain_id)
    kept = case / "records" / chron_records.INDEX
    kept.write_text(json.dumps({"Urgent Care.pdf": str(tmp_path / "moved" / "Urgent Care.pdf")}), encoding="utf-8")
    records = tmp_path / "replay" / "records"
    case_folder.laid_out_before(case, records)
    assert _every_page(records, SourceTools(), tmp_path / "cuts") == 1


def test_without_the_kept_index_a_pulled_file_is_still_unrenderable(tmp_path: Path) -> None:
    """The falsifier: the same case with its kept index removed fails as it did before."""
    case = _pulled_case(tmp_path)
    (case / "records" / chron_records.INDEX).unlink()
    records = tmp_path / "replay" / "records"
    case_folder.laid_out_before(case, records)
    with pytest.raises(chron_pages.ReadRefused, match="page_unrenderable"):
        _every_page(records, SourceTools(), tmp_path / "cuts")


def test_a_picture_the_replay_cannot_make_is_counted_and_names_the_replay_never_a_changed_step(
    tmp_path: Path,
) -> None:
    """The class, not the lookup: pages a replay cannot render change what a step is shown, so a stale answer
    after them is the replay's own input and says so; it is never read as a step that changed."""
    case = _pulled_case(tmp_path)
    (case / "records" / chron_records.INDEX).unlink()  # the sources lost, as the bare-name lookup lost them
    records = tmp_path / "replay" / "records"
    case_folder.laid_out_before(case, records)
    door = case_folder.CaseDoorway(
        matter="m1", folders={"records": records}, filed=tmp_path / "filed", state_dir=tmp_path / "state",
        tools=SourceTools(),
    )  # fmt: skip
    with pytest.raises(chron_pages.ReadRefused, match="page_unrenderable"):
        door.read("page_image", {"matter": "m1", "file": "a7", "page": 1})
    assert door.unrenderable == 1
    line = {"ending": "help_attempts_exhausted", "served": {"saved_answer_stale:sort": 1}, "pages_unrenderable": 4}
    got = readiness_sweep.outcome(line, tmp_path)
    assert got == {"outcome": "not_replayable", "code": "replay_pages_unrenderable:sort"}
    assert readiness_quick.changed_since_saved(Counter({got["code"]: 1})) == ""  # never a changed step
    assert readiness_sweep.outcome({**line, "pages_unrenderable": 0}, tmp_path)["code"] == "saved_answer_stale:sort"
