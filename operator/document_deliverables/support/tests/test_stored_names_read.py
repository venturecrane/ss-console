"""What the workspace reads off a seat's volume and rows, in the names a seat writes today and in the ones it will.

FALSIFIER of every case: take the pair out of ``bin/lib/seat_names.py``, or the one read's call to it.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from document_deliverables.support.work_kind_queues import WORK_KIND_QUEUES
from document_deliverables.seat.calls.seat_calls import RealSeat
from document_deliverables.seat.calls.seat_revise import deliveries_of, forms_of

TASK, PRIOR = f"01H{'K' * 23}", f"01H{'P' * 23}"
OLD = {"job_id": TASK, "lane": "drafting", "document_class": "memo",
       "revise": {"prior_job_id": PRIOR, "forms": [{"name": "F.pdf", "prior_job_id": PRIOR}],
                  "units": [{"file_id": "f1", "folder_id": "d1", "prior_job_id": PRIOR}]}}  # fmt: skip
NEW = {"task_id": TASK, "work_kind": "drafting", "document_class": "memo",
       "revise": {"prior_task_id": PRIOR, "forms": [{"name": "F.pdf", "prior_task_id": PRIOR}],
                  "units": [{"file_id": "f1", "folder_id": "d1", "prior_task_id": PRIOR}]}}  # fmt: skip
#: The queue an op reads -> the folder its claimed tasks are kept in, today's name and the coming one.
KEPT = {
    "envelope": ("drafting-jobs", "drafting-tasks"),
    "chron_envelope": ("jobs", "tasks"),
    "demand_envelope": ("demand-jobs", "demand-tasks"),
    "litigation_envelope": ("litigation-jobs", "litigation-tasks"),
    "negotiation_envelope": ("negotiation-jobs", "negotiation-tasks"),
}


def seat_with(files: dict[str, Any]) -> RealSeat:
    seat = RealSeat.__new__(RealSeat)
    seat.layout = {"TASKS_RUN": "/run/jobs", "DRAFTING_QUEUE": "/q", **{work_kind.queue: "/q" for work_kind in WORK_KIND_QUEUES.values()}}  # fmt: skip
    held = {path: json.dumps(said).encode() for path, said in files.items()}
    seat._read_file = lambda path, *_a, **_k: held.get(path)  # type: ignore[method-assign]
    return seat


def test_every_queue_has_its_case() -> None:
    assert set(KEPT) == {"envelope", *WORK_KIND_QUEUES}


@pytest.mark.parametrize("op", KEPT)
def test_a_claimed_task_is_read_from_either_folder(op: str) -> None:
    old, new = (f"/run/jobs/{folder}/{TASK}/envelope.json" for folder in KEPT[op])
    today = seat_with({old: OLD}).op_kept_envelope(TASK, op)
    assert today == {"ok": True, "task": NEW}
    assert seat_with({new: NEW}).op_kept_envelope(TASK, op) == today
    # A volume half moved: this task under the new name while others are still under the old one, and the reverse.
    other = f"01H{'Z' * 23}"
    assert seat_with({new: NEW, old.replace(TASK, other): OLD}).op_kept_envelope(TASK, op) == today
    assert seat_with({old: OLD, new.replace(TASK, other): NEW}).op_kept_envelope(TASK, op) == today


@pytest.mark.parametrize("op", KEPT)
def test_a_folder_of_neither_name_is_no_task_as_today(op: str) -> None:
    odd = {f"/run/jobs/{KEPT[op][0]}-moved/{TASK}/envelope.json": OLD}
    assert seat_with(odd).op_kept_envelope(TASK, op) == {"ok": False, "error": "not_queued"}


def test_a_waiting_task_reads_the_same_in_either_spelling() -> None:
    for said in (OLD, NEW):
        seat = seat_with({f"/q/{TASK}.json": said})
        assert seat.op_envelope(TASK) == seat.op_chron_envelope(TASK) == {"ok": True, "task": NEW}
    got = seat_with({f"/q/{TASK}.json": NEW}).op_envelope(TASK)["task"]["revise"]
    assert forms_of(got) == {"F.pdf": {"delivery": PRIOR}} and deliveries_of(got) == deliveries_of(NEW["revise"])


def test_a_tasks_approved_pages_are_read_from_either_folder() -> None:
    said = {"approvals": [{"pages": 40}, {"pages": 2}]}
    for folder, pages in (("jobs", 42), ("tasks", 42), ("work", 0)):
        seat = seat_with({f"/run/jobs/{folder}/{TASK}/allowance-approval.json": said})
        assert seat.op_chron_approval_file(TASK) == {"ok": True, "approved_pages": pages}


def _answer(field: str, reason: str, *tasks: str) -> dict[str, Any]:
    on = [{"id": f"t{n}", key: "demand", "matter_id": "m1", "envelope": {}} for n, key in enumerate(tasks)]
    return {"ok": True, "supports": ["tasks"],
            "row": {"id": TASK, "reason": reason, "envelope": {field: "demand", "tasks": on}, "tasks": on}}  # fmt: skip


def test_a_handed_request_reads_the_same_in_either_spelling(monkeypatch: pytest.MonkeyPatch) -> None:
    seat, said = seat_with({}), {}
    monkeypatch.setattr(seat, "_handed", lambda *_a: said["now"])

    def read(answer: dict[str, Any]) -> dict[str, Any]:
        said["now"] = answer
        return seat.op_handover_row(TASK)

    today = read(_answer("lane", "job_stopped", "lane", "lane"))
    assert today == _answer("work_kind", "task_stopped", "work_kind", "work_kind")
    assert read(_answer("work_kind", "task_stopped", "work_kind", "work_kind")) == today
    assert read(_answer("work_kind", "job_stopped", "lane", "work_kind")) == today  # a row half in each
    refused = {"ok": False, "error": "already_delivered"}
    assert read(refused) == refused
    odd = _answer("trade", "work_ceased", "trade")
    assert read(odd) == odd  # a name nobody knows reaches the reader as it was said
