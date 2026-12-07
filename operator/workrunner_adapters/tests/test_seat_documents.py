"""Every document class on the seat: the folder each is filed in, a class with no kind, and a revision in place."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import seat_job
from workrunner_adapters.tests.test_seat_job import JOB, FakeSeat, _run


def test_every_class_switched_on_has_the_drafting_lanes_folder_title() -> None:
    from jobs.drafting import folder  # the one home of the folder name, which the drafting lane also uses

    assert set(seat_job.KIND_OF) == set(folder.TITLES)
    day = time.strptime("2026-12-06", "%Y-%m-%d")
    assert seat_job.folder_name("depo_outline", JOB, day) == "Deposition Outline 12-06-26 (Operator ZZZZZZ)"


class _Memo(FakeSeat):
    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        got = super().__call__(op, args)
        if op == "envelope":
            got["job"]["document_class"] = "memo"
        return got


def test_a_class_switched_on_with_no_kind_in_the_pack_ends_loudly_and_touches_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(seat_job.KIND_OF, "memo", "no_such_kind")
    seat = _Memo()
    assert _run(tmp_path, seat, "ok") == "kind_not_built:memo"
    assert seat.ops == ["envelope"]
    assert seat_job.unbuilt(["memo", "revise_memo", "discovery_response"]) == ["memo", "revise_memo"]


#: The fake drafter (test_rehearse_job.FAKE) writes "Responses SI 1.docx": delivered under that name, it is
#: the document the revision replaces (the kind takes a document whose own name is in delivered/ as its revision).
DELIVERED = "Responses SI 1.docx"
REVISE = {
    "prior_job_id": "01HPPPPPPPPPPPPPPPPPPPPPPP",
    "folder_id": "fo-prior",
    "units": [{"file_id": "fi-si", "name": DELIVERED, "size": 9, "sha256": "as delivered", "set_type": ""}],
}


class _Revise(FakeSeat):
    """A revise job: its envelope carries the delivered set; the seat answers a pull by id and a new version."""

    def __init__(self, revise: dict[str, Any] | None = None) -> None:
        super().__init__()
        self.revise = revise or REVISE
        self.versioned: list[dict[str, Any]] = []
        self.filed_new: list[dict[str, Any]] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "pull_files":
            self.ops.append(op)
            for name in args["files"].values():
                (Path(args["dest"]) / name).write_bytes(b"PK as the firm has it")
            return {"ok": True, "sha256": {fid: "sha-now" for fid in args["files"]}}
        if op == "file_version":
            self.ops.append(op)
            self.versioned.append(args)
            data = Path(args["path"]).read_bytes()
            got = {"ok": True, "folder_id": "fo-moved", "file_id": args["file_id"], "name": "SI renamed by staff.docx"}
            return {**got, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        got = super().__call__(op, args)
        if op == "envelope":
            got["job"]["revise"] = self.revise
            got["job"]["request_text"] = "Please shorten the objections to 3."
        if op == "file":
            self.filed_new.append(args)
        return got


def test_a_revision_files_a_new_version_of_the_delivered_file_and_its_note_beside_it(tmp_path: Path) -> None:
    seat = _Revise()
    assert _run(tmp_path, seat, "notes") == "delivered"
    assert seat.ops[:2] == ["envelope", "pull_files"] and seat.ops.count("file_version") == 1
    assert seat.versioned[0]["file_id"] == "fi-si" and seat.versioned[0]["base_sha256"] == "sha-now"
    # The findings note is a new file in the delivered folder, never a version of the firm's document.
    assert [a["folder_id"] for a in seat.filed_new] == ["fo-prior"]
    assert seat.ops[-3:] == ["stop", "deliver:dry", "deliver:confirm"]


def test_two_delivered_documents_under_one_name_end_the_revision_before_anything_is_fetched_or_written(
    tmp_path: Path,
) -> None:
    """Review fault B (2026-12-06): one thread, two deliveries of one set, both named the same."""
    twice = {
        **REVISE,
        "units": [
            {"file_id": "fi-first", "name": DELIVERED, "size": 9, "sha256": "a", "folder_id": "fo-1"},
            {"file_id": "fi-second", "name": DELIVERED, "size": 9, "sha256": "b", "folder_id": "fo-2"},
        ],
    }
    seat = _Revise(twice)
    assert _run(tmp_path, seat, "ok") == "revise_ambiguous_delivery"
    assert seat.ops == ["envelope"]


def test_a_new_version_is_read_back_until_it_lands(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Review fault A (2026-12-06): the new version materializes after the upload; one read at once saw the
    old bytes. It is read back with the filing's own tries and pause, and uploaded once."""
    import subprocess
    import sys
    import types

    import jobs.proof

    from workrunner_adapters import seat_calls

    # The read-back's tries and pause (jobs/proof/readback.py) without its seat client, which needs the jobs
    # venv: eight tries, as there, and no pause, so the test does not wait.
    readback = types.ModuleType("jobs.proof.readback")
    readback.READBACK_TRIES, readback.READBACK_PAUSE_SECONDS = 8, 0  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "jobs.proof.readback", readback)
    monkeypatch.setattr(jobs.proof, "readback", readback, raising=False)

    seat = seat_calls.RealSeat("hermes-example", Path(__file__).resolve().parents[3], log=lambda _line: None)
    doc = tmp_path / "Responses SI 1.docx"
    doc.write_bytes(b"revised")
    ours = hashlib.sha256(b"revised").hexdigest()
    reads = iter(["base", "base", "base", ours])  # before the upload, then twice still the old bytes, then ours
    sent: list[str] = []

    def connector(script: str, *args: str) -> dict[str, Any]:
        if script == seat_calls.VERSION_SCRIPT:
            sent.append(args[1])
            return {"ok": True}
        return {"ok": True, "version": "v1", "folder_id": "fo-1", "name": doc.name, "deleted": False}

    monkeypatch.setattr(seat, "_connector", connector)
    monkeypatch.setattr(seat, "_remote_sha", lambda _m, _f: next(reads))
    monkeypatch.setattr(seat, "_root", lambda argv, stdin=b"": subprocess.CompletedProcess(argv, 0, b"", b""))
    got = seat("file_version", {"matter_id": "m-1", "file_id": "fi-si", "base_sha256": "base", "path": str(doc)})
    assert got["ok"] and got["sha256"] == ours and sent == ["fi-si"]
