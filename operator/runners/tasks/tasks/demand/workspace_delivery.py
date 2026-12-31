"""A demand the firm's workspace delivers: ``deliver_by_smd --by workrunner`` (2026-12-11).

The same recorder SMD's hand delivery uses (``deliver_by_smd.py``): every ``--filed`` file is read from the
matter by its id, at its size, its sha256 from a download, all in one folder; then one ``DELIVERY_PROVEN``
row, the ledger ``delivered`` with the folder and the files, and the job's daemon state terminal with the
lane's DELIVER wake, so the Operator sends its own bound reply in the request thread. What is the work
runner's own:

* ONLY ITS OWN TAKE IS RECORDED: the daemon state ``workrunner`` and the row ``running`` with a
  ``workrunner`` reason. A demand the seat's own route ran, held, delivered or failed, or one SMD recorded
  by hand, is refused, nothing written: the workspace never records over the old lane's work;
* the move is ``running -> delivered`` (no ``failed -> running`` first), with the run block
  ``workrunner_delivery, by: code`` (``run_meta.py``): nobody stepped in;
* ``--notify`` needs no today-only filing date: the read-back of every file by id and sha256 above is the
  proof (a filing just before midnight is delivered the next morning, as the chronology's is);
* after the record the take's queued copy of the envelope is set aside: the job has ended.
"""

from __future__ import annotations

from typing import Any, Callable

from .. import hand_delivery, hand_notify, run_record, smd_stop, spend
from ..hand_delivery import Refused
from ..work_kind_proof import WORKSPACE_STATE
from ..proof import watch

#: ``--by`` for the work runner's own delivery (``document_deliverables/support/seat_calls.py`` ``BY``).
DOCUMENT_DELIVERABLES = "workrunner"
DOCUMENT_DELIVERABLES_EVENT = "workrunner_delivery"


def recordable_row(d: Any, task_id: str, *, same: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    """The row of the workspace's own take, every check passed. Raises Refused."""
    row, _st, _env = hand_delivery.check_task(
        d,
        task_id,
        noun="demand",
        recordable=frozenset(),
        resumable_daemon=frozenset({WORKSPACE_STATE}),
        refused_why="the Document Deliverables System records a delivery only for a demand the firm's workspace took",
        requester_keys=("requested_by", "request_ref"),
        reply_kind="demand_task",
        finishable=same,
        queued_ok=True,
    )
    if row.get("state") == "delivered":
        return row  # this tool's own write, cut short: the checks below held when it landed
    if not str(row.get("reason") or "").startswith(DOCUMENT_DELIVERABLES):
        raise Refused(f"job {task_id} is running but not in the firm's workspace (no workrunner reason)")
    return row


def plan(
    d: Any,
    task_id: str,
    *,
    env: dict[str, Any],
    folder_id: str,
    checked: list[dict[str, Any]],
    notify: bool,
    same: Callable[[dict[str, Any]], bool],
) -> dict[str, Any]:
    """The workspace's delivery of ``checked`` (each file read back by id and sha256). Raises Refused."""
    files = [{"name": f["name"], "size": f["bytes"], "role": f["role"]} for f in checked]
    row = recordable_row(d, task_id, same=same)
    cents = spend.recorded_cents(d.task_dir(task_id), d.WORK_KIND, int(row.get("cents") or 0))
    records: list[tuple[str, dict[str, Any]]] = []
    if row.get("state") != "delivered":
        delivery = {"files": files, "coverage_report": any(f["role"] == "coverage_report" for f in files)}
        delivery.update(cents=cents, delivered_by=DOCUMENT_DELIVERABLES, by=DOCUMENT_DELIVERABLES)
        run = run_record.block(DOCUMENT_DELIVERABLES_EVENT, by="code", with_release=True)
        records.append(("delivered", {"cents": cents, "folder_id": folder_id, "delivery": delivery, "run": run}))
    if notify:
        email = f"the Operator WILL email the requester: {hand_notify.subject_of(str(env.get('request_ref') or ''))}"
    else:
        email = hand_notify.NO_EMAIL
    wake = {"cents": cents, "folder_id": folder_id, "files": files, "delivered_by": DOCUMENT_DELIVERABLES}
    task = d._compose_wake(task_id, "delivered", wake)
    return {
        "task_id": task_id,
        "from_state": row.get("state"),
        "email": email,
        "checked": [{"file_id": f["file_id"], "on_matter": True, "sha256": f["sha256"]} for f in checked],
        "proof_first": True,
        "records": records,
        "proof": hand_delivery.proof_request(
            d, task_id, checked, review="released", attempt=watch._attempt(d, task_id)
        ),
        "state": {
            "state": "delivered",
            "delivered_by": DOCUMENT_DELIVERABLES,
            "reason": None,
            "wake": hand_notify.wake(task, notify),
        },
    }


def apply(d: Any, p: dict[str, Any]) -> None:
    """The plan's writes, then the take's queued envelope set aside: the job has ended."""
    hand_delivery.apply(d, p)
    smd_stop.set_aside_queue_copy(d, p["task_id"], "delivered by the firm's workspace")


__all__ = ["DOCUMENT_DELIVERABLES", "DOCUMENT_DELIVERABLES_EVENT", "apply", "plan", "recordable_row"]
