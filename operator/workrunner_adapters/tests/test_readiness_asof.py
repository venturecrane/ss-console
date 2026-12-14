"""A replayed revision sees its delivered documents as they stood at its submit (readiness_asof.py), and the
request's words as the job was given them (readiness_rebuild ``_seat_words``). Invented ids, words and bytes.

A revision files new versions of the files it revises, so a replay made after it was delivered would pull its
own output by those ids: the words the request quoted are gone and code pinning the request finds nothing it
names (``revise_not_pinned``). The block names each file's sha256 as the earlier delivery filed it.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from workrunner_adapters import readiness_asof
from workrunner_adapters.readiness_rebuild import RebuiltEnvelope

JOB, PRIOR, FILE = "01JQ7Z8K3M4N5P6R7S8T9V0W1X", "01JQ0A1B2C3D4E5F6G7H8J9K0M", "f-1001"
BEFORE = b"PK the delivered responses: 'the defendant was not driving' (invented)"
AFTER = b"PK the revised responses (invented)"
SHA_BEFORE = hashlib.sha256(BEFORE).hexdigest()


def _kept(root: Path) -> None:
    """The earlier job's home on this workspace, its runner state keeping the filed bytes by sha256."""
    kept = root / PRIOR / "state" / "kept" / "1"
    kept.mkdir(parents=True)
    (kept / SHA_BEFORE).write_bytes(BEFORE)


class MatterSeat:
    """The matter as it is now: the file holds the revision's own new version."""

    def __init__(self) -> None:
        self.block = {"prior_job_id": PRIOR, "folder_id": "fo-1",
                      "files": [{"role": "draft", "file_id": FILE, "name": "Responses.docx", "size": len(BEFORE),
                                 "sha256": SHA_BEFORE}]}  # fmt: skip

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "envelope":
            return {"ok": False, "error": "not_queued"}
        if op == "kept_envelope":
            return {"ok": True, "job": {"job_id": JOB, "document_class": "discovery_response", "revise": self.block}}
        if op == "pull_files":
            for fid, name in args["files"].items():
                (Path(args["dest"]) / name).write_bytes(AFTER)
            return {"ok": True, "sha256": {fid: hashlib.sha256(AFTER).hexdigest() for fid in args["files"]}}
        return {"ok": False, "error": "no_such_op"}


def _door(roots: list[Path]) -> RebuiltEnvelope:
    door = RebuiltEnvelope(MatterSeat(), JOB, {"job": JOB}, "fix the answer", True)
    door.where = readiness_asof.Where(kept=roots, loose=[], ledger=None)
    assert door("envelope", {"job": JOB})["ok"] and door.base == {FILE: SHA_BEFORE}
    return door


def test_a_revisions_document_is_laid_out_as_filed_before_it_from_the_workspaces_kept_copy(tmp_path: Path) -> None:
    _kept(tmp_path / "workrunner")
    dest = tmp_path / "delivered"
    dest.mkdir()
    got = _door([tmp_path / "workrunner"])("pull_files", {"matter_id": "m-7", "files": {FILE: "Responses.docx"},
                                                          "dest": str(dest)})  # fmt: skip
    assert got == {"ok": True, "sha256": {FILE: SHA_BEFORE}}
    assert (dest / "Responses.docx").read_bytes() == BEFORE  # the words the request quoted are there to pin


def test_with_no_kept_copy_the_replay_ends_on_its_inputs_never_on_the_jobs_stop(tmp_path: Path) -> None:
    dest = tmp_path / "delivered"
    dest.mkdir()
    got = _door([tmp_path / "nowhere"])("pull_files", {"matter_id": "m-7", "files": {FILE: "Responses.docx"},
                                                       "dest": str(dest)})  # fmt: skip
    assert got == {"ok": False, "error": readiness_asof.CHANGED}
    from workrunner_adapters import readiness_pick, readiness_sweep

    code = "revise_" + readiness_asof.CHANGED  # seat_revise ``lay_out_delivered``: revise_<error>
    assert code.startswith(readiness_sweep.NOT_REPLAYABLE)
    assert readiness_pick.input_failure({"outcome": "stopped", "code": code}) == code


def test_a_file_the_matter_holds_as_filed_is_left_as_it_is(tmp_path: Path) -> None:
    got = readiness_asof.base_as_of_submit({"ok": True, "sha256": {FILE: SHA_BEFORE}}, {"files": {FILE: "R.docx"}},
                                           {FILE: SHA_BEFORE}, readiness_asof.Where([tmp_path], [], None))  # fmt: skip
    assert got == {"ok": True, "sha256": {FILE: SHA_BEFORE}}


class LedgerSeat:
    """A drafting row whose words are whole, and a request index holding the email they came from."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "drafting_record":
            return {"ok": True, "job_id": JOB, "matter_id": "m-7", "matter_number": "M-7",
                    "document_class": "memo", "requester": "a@firm.example", "request_ref": "<r1@firm.example>",
                    "state": "delivered", "request_words": "the words as submitted"}  # fmt: skip
        if op == "request_text":
            return {"ok": True, "text": "the email, with its signature and the thread below it"}
        return {"ok": False, "error": "not_queued"}


def test_the_rebuild_takes_the_words_as_submitted_when_the_rows_copy_is_whole() -> None:
    door = RebuiltEnvelope(LedgerSeat(), JOB, {"job": JOB}, "", False)
    got = door("envelope", {"job": JOB})
    assert got["ok"] and got["job"]["request_text"] == "the words as submitted"
