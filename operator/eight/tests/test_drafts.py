"""A later draft handed back as a new file is not saved as one. Every value is invented."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from eight import drafts
from eight.plumbing import CASE_FILES, LISTING
from eight.tests.stand import Stand
from eight.tests.stand import stand as own
from eight.tests.test_strip import word

__all__ = ["own"]  # the fixture
DRAFT = "Draft - Opening Statement"


def listed(home: Path, *names: str) -> None:
    """The matter's list as last laid out: names without their extension, as the client's system has them."""
    rows = [{"id": f"file-{i}", "name": n, "ext": ".docx", "updated": f"2026-01-0{i + 1}T00:00:00Z"}
            for i, n in enumerate(names)]  # fmt: skip
    (home / LISTING).parent.mkdir(parents=True, exist_ok=True)
    (home / LISTING).write_text(json.dumps(rows))


def test_a_later_draft_is_of_the_newest_one_there_is(tmp_path: Path) -> None:
    listed(tmp_path, DRAFT, f"{DRAFT} - Revision 1", f"{DRAFT} - Revision 2")
    assert drafts.revises(tmp_path, f"{DRAFT} - Revision 3.docx") == ("file-2", f"{DRAFT} - Revision 2.docx")


@pytest.mark.parametrize("name", ["Witness Outline (v2).docx", "Amended Witness Outline.docx",
                                  "Witness Outline - Second Revision 03-04-26.docx"])  # fmt: skip
def test_any_mark_of_a_later_draft_is_one(tmp_path: Path, name: str) -> None:
    listed(tmp_path, "Witness Outline")
    assert drafts.revises(tmp_path, name) == ("file-0", "Witness Outline.docx")


@pytest.mark.parametrize("name", ["Client Questions - 03-04-26.docx", "Witness Outline - attorney notes.docx",
                                  "Witness Outline.docx", "Witness Outline v2.pdf", "Revision 2.docx"])  # fmt: skip
def test_a_document_of_its_own_is_not(tmp_path: Path, name: str) -> None:
    listed(tmp_path, "Client Questions - 02-01-26", "Witness Outline", "Revised")
    assert drafts.revises(tmp_path, name) is None


def test_a_file_only_fetched_counts_and_nothing_known_is_no_draft(tmp_path: Path) -> None:
    assert drafts.revises(tmp_path, "Outline v2.docx") is None
    (tmp_path / CASE_FILES).mkdir(parents=True)
    (tmp_path / CASE_FILES / "file-7 Outline.docx").write_bytes(b"x")
    assert drafts.revises(tmp_path, "Outline v2.docx") == ("file-7", "Outline.docx")


def test_it_is_todays_rule_to_the_letter(tmp_path: Path) -> None:
    today = pytest.importorskip("workrunner_adapters.result_drafts")
    names = [
        "A Memo",
        "A Memo Rev. 2",
        "a memo, version 3",
        "Updated A Memo 1/2/2026",
        "Third Revision A Memo",
        "B.docx",
    ]
    names += ["", "Revised", "Memo v", "A Memo 2nd Revision", "Amended B", "Reversion 2 B", "A-Memo.v4", "B revised 7"]
    listed(tmp_path, *names[:6])
    for name in [*names, *(f"{n}.docx" for n in names)]:
        was, now = today.filed_as_new(name, tmp_path, []), drafts.revises(tmp_path, name)
        assert drafts.key(name) == today.draft_key(name)
        assert (was and was["reference"]) == (now and now[1]), name


def two_drafts(own: Stand) -> dict[str, str]:
    """Two documents on the matter, and a Worker that hands back a later draft of each as a new file."""
    names = ("One Paper", "Other Paper")
    ids = {n: own.seat.add_file(f"{n}.docx", word("Theirs.")) for n in names}
    rows = [{"id": i, "name": n, "ext": ".docx", "updated": "2026-01-01T00:00:00Z"} for n, i in ids.items()]

    def new() -> None:
        listed(own.row_home)
        (own.row_home / LISTING).write_text(json.dumps(rows))
        files = [{"path": own.work(f"{n} v2.docx", "Theirs and ours."), "folder_name": "Work"} for n in names]
        own.back("new_document", "They are there.", *files)

    own.does["worker"] = new
    return ids


def test_two_later_drafts_handed_back_as_new_go_back_once_and_are_saved_as_versions(own: Stand) -> None:
    ids = two_drafts(own)

    def fixed() -> None:
        files = list[dict[str, str]]()
        for name, fid in ids.items():
            own.fetch(fid)
            files.append({"path": own.work(f"{name} v2.docx", "Theirs and ours."), "file_id": fid})
        own.back("revision", "They are changed.", *files)

    own.does["fix refused"] = fixed
    assert own.go() == "filed" and own.steps().count("fix refused") == 1
    told = own.given("fix refused")
    assert all(f"{n} v2.docx is a later draft of {n}.docx" in told and f"`fetch` {i}" in told for n, i in ids.items())
    assert own.sent() == ["send_version"] * 2 and {f["id"] for f in own.seat.files()} == set(ids.values())
    assert own.replies() == ["They are changed."]


def test_handed_back_as_new_a_second_time_they_are_smds(own: Stand) -> None:
    ids = two_drafts(own)
    own.does["fix refused"] = own.does["worker"]
    assert own.smds() == "not_ready_to_save" and not own.sent() and len(own.seat.files()) == len(ids)
