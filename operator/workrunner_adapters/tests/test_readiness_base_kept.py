"""A replayed revision's delivered file is laid out as filed from any copy this workspace keeps, and says why when
none does (readiness_asof.py). Invented ids, names and bytes.

The 12-13 sweep could not replay 10 past revisions: each delivered file had since been replaced on the matter
(``revise_base_changed_since_submit``) or was gone from it (``revise_delivered_file_missing``), and only a job
home's kept files were searched. These cover what the fix adds: a file gone from the matter, a copy filed by hand
under another name in a hand-work folder, a copy deleted by the sweep (its ledger line), and the bounds on what a
hand-work folder may give (exact size, exact sha256, no links).
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from workrunner_adapters import readiness_asof, readiness_pick, readiness_sweep
from workrunner_adapters.readiness_asof import Where
from workrunner_adapters.readiness_rebuild import RebuiltEnvelope

JOB, PRIOR = "01JQ9Z8Y7X6W5V4T3S2R1Q0P9N", "01JQ1B2C3D4E5F6G7H8J9K0M1N"
ONE, TWO = "f-2001", "f-2002"
SET_ONE = b"PK first set of answers as filed (invented)"
SET_TWO = b"PK second set of answers as filed (invented)"
NOW = b"PK the revision's own version (invented)"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def block(*pairs: tuple[str, bytes]) -> dict[str, Any]:
    return {"prior_job_id": PRIOR, "folder_id": "fo-9",
            "units": [{"file_id": f, "name": f"{f}.docx", "size": len(b), "sha256": sha(b)} for f, b in pairs]}  # fmt: skip


class Matter:
    """The matter now: ``gone`` files are not on it (the seat refuses the whole pull), the rest hold ``NOW``."""

    def __init__(self, revise: dict[str, Any], gone: frozenset[str] = frozenset()) -> None:
        self.revise, self.gone = revise, gone

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "envelope":
            return {"ok": False, "error": "not_queued"}
        if op == "kept_envelope":
            return {"ok": True, "job": {"job_id": JOB, "document_class": "discovery_response", "revise": self.revise}}
        if op == "pull_files":
            if self.gone & set(args["files"]):
                return {"ok": False, "error": readiness_asof.MISSING}
            for name in args["files"].values():
                (Path(args["dest"]) / name).write_bytes(NOW)
            return {"ok": True, "sha256": {fid: sha(NOW) for fid in args["files"]}}
        return {"ok": False, "error": "no_such_op"}


def pull(tmp: Path, matter: Matter, where: Where, files: dict[str, str]) -> tuple[dict[str, Any], Path]:
    door = RebuiltEnvelope(matter, JOB, {"job": JOB}, "change the answer", True)
    door.where = where
    assert door("envelope", {"job": JOB})["ok"]
    dest = tmp / "delivered"
    dest.mkdir(exist_ok=True)
    return door("pull_files", {"matter_id": "m-9", "files": files, "dest": str(dest)}), dest


def kept_home(root: Path, data: bytes) -> None:
    kept = root / PRIOR / "state" / "u1" / "kept" / "3"
    kept.mkdir(parents=True, exist_ok=True)
    (kept / sha(data)).write_bytes(data)


def test_a_file_gone_from_the_matter_is_laid_out_from_its_kept_copy(tmp_path: Path) -> None:
    kept_home(tmp_path / "workrunner", SET_ONE)
    kept_home(tmp_path / "workrunner", SET_TWO)
    where = Where([tmp_path / "workrunner"], [], None)
    got, dest = pull(tmp_path, Matter(block((ONE, SET_ONE), (TWO, SET_TWO)), frozenset({TWO})), where,
                     {ONE: "One.docx", TWO: "Two.docx"})  # fmt: skip
    assert got == {"ok": True, "sha256": {ONE: sha(SET_ONE), TWO: sha(SET_TWO)}}
    assert (dest / "One.docx").read_bytes() == SET_ONE and (dest / "Two.docx").read_bytes() == SET_TWO


def test_a_file_gone_with_no_copy_stays_the_seats_answer(tmp_path: Path) -> None:
    got, _ = pull(tmp_path, Matter(block((ONE, SET_ONE)), frozenset({ONE})), Where([], [], None), {ONE: "One.docx"})
    assert got == {"ok": False, "error": readiness_asof.MISSING}
    code = "revise_" + readiness_asof.MISSING  # seat_revise ``lay_out_delivered``: revise_<error>
    assert code.startswith(readiness_sweep.NOT_REPLAYABLE)  # the replay's inputs, never the job's own stop
    assert readiness_pick.input_failure({"outcome": "not_replayable", "code": code}) == code
    assert readiness_sweep.outcome({"ending": code}, tmp_path) == {"outcome": "not_replayable", "code": code}


def test_a_hand_filed_copy_under_another_name_in_a_case_folder_is_found_by_its_sha(tmp_path: Path) -> None:
    folder = tmp_path / "cases" / "c-41" / "final"
    folder.mkdir(parents=True)
    (folder / "answers v3 FINAL.docx").write_bytes(SET_ONE)
    (folder / "same size other bytes.docx").write_bytes(SET_ONE.replace(b"first", b"FIRST"))
    got, dest = pull(tmp_path, Matter(block((ONE, SET_ONE))), Where([], [tmp_path / "cases"], None), {ONE: "One.docx"})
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
    assert readiness_asof.loose_bytes(sha(SET_ONE), len(SET_ONE), [work]) is None
    (work / "w-1" / "real.docx").write_bytes(SET_ONE)
    assert readiness_asof.loose_bytes(sha(SET_ONE), len(SET_ONE), [work]) == SET_ONE
    assert readiness_asof.loose_bytes(sha(SET_ONE), None, [work]) is None  # no size named: nothing is read
    assert readiness_asof.loose_bytes(sha(SET_ONE), readiness_asof.LOOSE_MAX_BYTES + 1, [work]) is None


def test_bytes_the_sweep_deleted_say_so_for_a_changed_file_and_a_gone_one(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    (ledger / "workrunner_01JQ1B-2026-11-01.sha256").write_text(
        f"{sha(b'other')}  ./state/kept/3/x\n{sha(SET_ONE)}  ./state/u1/kept/3/{sha(SET_ONE)}\n"
    )
    where = Where([tmp_path / "workrunner"], [tmp_path / "work"], ledger)
    changed, _ = pull(tmp_path, Matter(block((ONE, SET_ONE))), where, {ONE: "One.docx"})
    gone, _ = pull(tmp_path, Matter(block((ONE, SET_ONE)), frozenset({ONE})), where, {ONE: "One.docx"})
    assert changed == gone == {"ok": False, "error": readiness_asof.SWEPT}
    code = "revise_" + readiness_asof.SWEPT  # seat_revise ``lay_out_delivered``: revise_<error>
    assert code.startswith(readiness_sweep.NOT_REPLAYABLE)
    assert readiness_pick.input_failure({"outcome": "stopped", "code": code}) == code


def test_a_sha_only_named_in_a_ledgers_path_column_is_not_swept(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    (ledger / "x-2026-11-02.sha256").write_text(f"{sha(b'other')}  ./kept/{sha(SET_ONE)}\n")
    assert not readiness_asof.swept(sha(SET_ONE), ledger)
    got, _ = pull(tmp_path, Matter(block((ONE, SET_ONE))), Where([], [], ledger), {ONE: "One.docx"})
    assert got == {"ok": False, "error": readiness_asof.CHANGED}
