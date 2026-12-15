"""Every delivered file a revision lays out keeps the role its delivery recorded, attorney notes included
(seat_revise.py ``roles_of``, review of #4626). A set's revise block names its notes under ``notes`` with no role
field: read as a draft, a formatting revision would write the notes again in the firm's formatting. Invented ids
and hashes only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from workrunner_adapters import seat_revise

SHA_U, SHA_N, SHA_F = "1" * 64, "2" * 64, "3" * 64


def _pull(a: dict[str, Any]) -> dict[str, Any]:
    for name in a["files"].values():
        (Path(a["dest"]) / name).write_bytes(b"x" * 7)
    return {"ok": True, "sha256": {"u-1": SHA_U, "n-1": SHA_N, "f-1": SHA_F}}


def _roles(tmp_path: Path, revise: dict[str, Any]) -> dict[str, str]:
    laid = seat_revise.lay_out_delivered(lambda op, a: _pull(a), {"matter_id": "m-9", "revise": revise}, tmp_path)
    return {name: e["role"] for name, e in seat_revise.came_from(laid).items()}


def test_a_set_deliverys_notes_are_laid_out_as_attorney_notes_and_its_units_as_drafts(tmp_path: Path) -> None:
    revise = {
        "prior_job_id": "job-old",
        "folder_id": "fold-x",
        "units": [{"file_id": "u-1", "name": "Responses SI 1.docx", "size": 10, "sha256": SHA_U}],
        "notes": {"file_id": "n-1", "name": "Attorney notes.docx", "size": 5, "sha256": SHA_N, "folder_id": "fold-x"},
    }
    assert _roles(tmp_path, revise) == {"Responses SI 1.docx": "draft", "Attorney notes.docx": "attorney_notes"}


def test_a_file_keeps_its_own_role_and_one_with_none_is_never_called_a_draft(tmp_path: Path) -> None:
    revise = {
        "prior_job_id": "job-old",
        "folder_id": "fold-x",
        "files": [
            {"file_id": "u-1", "name": "Brief.docx", "size": 10, "sha256": SHA_U, "role": "draft"},
            {"file_id": "n-1", "name": "Index.docx", "size": 5, "sha256": SHA_N, "role": "exhibit_index"},
            {"file_id": "f-1", "name": "Unsaid.docx", "size": 5, "sha256": SHA_F},
        ],
    }
    assert _roles(tmp_path, revise) == {"Brief.docx": "draft", "Index.docx": "exhibit_index", "Unsaid.docx": ""}


def test_a_set_filed_for_another_request_reaches_the_runner_marked_so(tmp_path: Path) -> None:
    """The broker's ``every_filed`` lays out sets of the kinds a request names from other requests' deliveries
    (marked ``elsewhere``); the runner's brief says which sets those are (revise/coverage.py ``brief``)."""
    revise = {
        "prior_job_id": "job-here",
        "folder_id": "fold-x",
        "units": [
            {"file_id": "u-1", "name": "Responses to RFP, Set One.docx"},
            {
                "file_id": "f-1",
                "name": "Responses to RFA, Set One.docx",
                "prior_job_id": "job-there",
                "elsewhere": True,
            },
        ],
    }
    laid = seat_revise.lay_out_delivered(lambda op, a: _pull(a), {"matter_id": "m-9", "revise": revise}, tmp_path)
    came = seat_revise.came_from(laid)
    assert came["Responses to RFA, Set One.docx"].get("elsewhere") == "1"
    assert "elsewhere" not in came["Responses to RFP, Set One.docx"]
