"""Every document class on the seat: the folder each is filed in, a class with no kind, and a revision in place."""

from __future__ import annotations

import ast
import hashlib
import time
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import seat_job
from workrunner_adapters.tests.test_seat_job import JOB, FakeSeat, _run

DRAFTING = Path(__file__).resolve().parents[2] / "runners" / "jobs" / "jobs" / "drafting"


def _old_lane_titles() -> dict[str, str]:
    tree = ast.parse((DRAFTING / "run.py").read_text(encoding="utf-8"))
    node = next(
        n for n in tree.body if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "TITLES" for t in n.targets)
    )
    return ast.literal_eval(node.value)


def test_each_class_is_filed_in_the_folder_the_old_lane_names() -> None:
    assert seat_job.TITLES == _old_lane_titles() and set(seat_job.KIND_OF) == set(seat_job.TITLES)
    # The old lane's own spelling (drafting/finish.py _names, run.py _frozen_date), so a drift fails here.
    assert 'f"{self._title} {self.date_stamp} (Operator {self.job.job_id[-6:]})"' in (DRAFTING / "finish.py").read_text(
        encoding="utf-8"
    )
    assert 'time.strftime("%m-%d-%y", t)' in (DRAFTING / "run.py").read_text(encoding="utf-8")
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

    def __init__(self) -> None:
        super().__init__()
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
            got["job"]["revise"] = REVISE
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
