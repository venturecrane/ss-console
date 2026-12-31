"""A rehearsal's delivered file is laid out in its earlier bytes from any copy this workspace keeps, and says why when
none does (rehearse_earlier.py). Invented ids, names and bytes.

A file still as filed, a file that changed on the matter, a file gone from it, a copy filed by hand under another name
in a hand-work folder, a copy deleted by the daily sweep (its ledger line), and the bounds on what a hand-work folder
may give (exact size, exact sha256, no links).
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from document_deliverables.support import rehearse_earlier
from document_deliverables.support.rehearse_earlier import Where

PRIOR = "01JQ1B2C3D4E5F6G7H8J9K0M1N"
ONE, TWO = "f-2001", "f-2002"
SET_ONE = b"PK first set of answers as filed (invented)"
SET_TWO = b"PK second set of answers as filed (invented)"
NOW = b"PK the revision's own version (invented)"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pull(
    tmp: Path, filed: dict[str, bytes], where: Where, files: dict[str, str], gone: bool = False
) -> tuple[dict[str, Any], Path]:
    """The seat's pull of ``files`` as the matter is now (each holds ``NOW``, or one is ``gone`` and the seat refuses
    the whole pull), taken back to the bytes ``filed``."""
    dest = tmp / "delivered"
    dest.mkdir(exist_ok=True)
    got: dict[str, Any] = {"ok": False, "error": rehearse_earlier.MISSING}
    if not gone:
        for name in files.values():
            (dest / name).write_bytes(NOW)
        got = {"ok": True, "sha256": {fid: sha(NOW) for fid in files}}
    base, sizes = {f: sha(b) for f, b in filed.items()}, {sha(b): len(b) for b in filed.values()}
    args = {"matter_id": "m-9", "files": files, "dest": str(dest)}
    return rehearse_earlier.base_as_of_submit(got, args, base, where, sizes), dest


def kept_home(root: Path, data: bytes) -> None:
    kept = root / PRIOR / "state" / "u1" / "kept" / "3"
    kept.mkdir(parents=True, exist_ok=True)
    (kept / sha(data)).write_bytes(data)


def test_a_file_gone_from_the_matter_is_laid_out_from_its_kept_copy(tmp_path: Path) -> None:
    kept_home(tmp_path / "workrunner", SET_ONE)
    kept_home(tmp_path / "workrunner", SET_TWO)
    where = Where([tmp_path / "workrunner"], [], None)
    got, dest = pull(tmp_path, {ONE: SET_ONE, TWO: SET_TWO}, where, {ONE: "One.docx", TWO: "Two.docx"}, gone=True)
    assert got == {"ok": True, "sha256": {ONE: sha(SET_ONE), TWO: sha(SET_TWO)}}
    assert (dest / "One.docx").read_bytes() == SET_ONE and (dest / "Two.docx").read_bytes() == SET_TWO


def test_a_file_gone_with_no_copy_stays_the_seats_answer(tmp_path: Path) -> None:
    got, _ = pull(tmp_path, {ONE: SET_ONE}, Where([], [], None), {ONE: "One.docx"}, gone=True)
    assert got == {"ok": False, "error": rehearse_earlier.MISSING}


def test_a_hand_filed_copy_under_another_name_in_a_case_folder_is_found_by_its_sha(tmp_path: Path) -> None:
    folder = tmp_path / "cases" / "c-41" / "final"
    folder.mkdir(parents=True)
    (folder / "answers v3 FINAL.docx").write_bytes(SET_ONE)
    (folder / "same size other bytes.docx").write_bytes(SET_ONE.replace(b"first", b"FIRST"))
    got, dest = pull(tmp_path, {ONE: SET_ONE}, Where([], [tmp_path / "cases"], None), {ONE: "One.docx"})
    assert got == {"ok": True, "sha256": {ONE: sha(SET_ONE)}} and (dest / "One.docx").read_bytes() == SET_ONE


def test_a_hand_work_file_is_read_only_at_the_filed_size_and_never_through_a_link(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.docx").write_bytes(SET_ONE)
    work = tmp_path / "work"
    (work / "w-1").mkdir(parents=True)
    (work / "w-1" / "linked.docx").symlink_to(outside / "a.docx")
    (work / "w-2").symlink_to(outside, target_is_directory=True)
    (work / "w-3" / ".venv").mkdir(parents=True)
    (work / "w-3" / ".venv" / "x.docx").write_bytes(SET_ONE)
    assert rehearse_earlier.loose_bytes(sha(SET_ONE), len(SET_ONE), [work]) is None
    (work / "w-1" / "real.docx").write_bytes(SET_ONE)
    assert rehearse_earlier.loose_bytes(sha(SET_ONE), len(SET_ONE), [work]) == SET_ONE
    assert rehearse_earlier.loose_bytes(sha(SET_ONE), None, [work]) is None  # no size named: nothing is read
    assert rehearse_earlier.loose_bytes(sha(SET_ONE), rehearse_earlier.LOOSE_MAX_BYTES + 1, [work]) is None


def test_bytes_the_sweep_deleted_say_so_for_a_changed_file_and_a_gone_one(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    (ledger / "workrunner_01JQ1B-2026-11-01.sha256").write_text(
        f"{sha(b'other')}  ./state/kept/3/x\n{sha(SET_ONE)}  ./state/u1/kept/3/{sha(SET_ONE)}\n"
    )
    where = Where([tmp_path / "workrunner"], [tmp_path / "work"], ledger)
    changed, _ = pull(tmp_path, {ONE: SET_ONE}, where, {ONE: "One.docx"})
    gone, _ = pull(tmp_path, {ONE: SET_ONE}, where, {ONE: "One.docx"}, gone=True)
    assert changed == gone == {"ok": False, "error": rehearse_earlier.SWEPT}


def test_a_sha_only_named_in_a_ledgers_path_column_is_not_swept(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    (ledger / "x-2026-11-02.sha256").write_text(f"{sha(b'other')}  ./kept/{sha(SET_ONE)}\n")
    assert not rehearse_earlier.swept(sha(SET_ONE), ledger)
    got, _ = pull(tmp_path, {ONE: SET_ONE}, Where([], [], ledger), {ONE: "One.docx"})
    assert got == {"ok": False, "error": rehearse_earlier.CHANGED}


def test_a_changed_file_comes_from_its_kept_copy_and_one_still_as_filed_is_left_alone(tmp_path: Path) -> None:
    kept_home(tmp_path / "workrunner", SET_ONE)
    where = Where([tmp_path / "workrunner"], [], None)
    got, dest = pull(tmp_path, {ONE: SET_ONE}, where, {ONE: "One.docx"})
    assert got == {"ok": True, "sha256": {ONE: sha(SET_ONE)}} and (dest / "One.docx").read_bytes() == SET_ONE
    got, dest = pull(tmp_path, {ONE: NOW}, Where([], [], None), {ONE: "One.docx"})
    assert got == {"ok": True, "sha256": {ONE: sha(NOW)}} and (dest / "One.docx").read_bytes() == NOW
