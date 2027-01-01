"""The checks of a chronology the firm's workspace delivers (``deliver_by_smd --by workrunner``).

Split from ``deliver_by_smd.py``, which keeps the record, the digest and the
writes; these are the workspace's own refusals, each a gate of the move onto
the Document Deliverables System (2026-12-07):

* ``row``: only an open take is recorded (the daemon state ``workrunner``, the
  row ``running`` with a ``workrunner`` reason, not the allowance wait); a
  running cost on the row must be the workspace's own (``progress --cents``),
  never the old route's; an update reads no file an earlier delivery covers; and
  the pages read fit the cycle's pages left plus SMD's approved pages, read
  from the ledger now (``over_allowance_unapproved``).
* ``gate``: with ``--notify``, every filed file is read back from the matter by
  its id, at its size, and its sha256 compared, never by the date it was filed:
  a workspace delivery may be recorded the day after its filing (a joint
  matter filed across two days, a filing just before midnight, a retry next
  morning), and the hand route's today-or-24-hours rule (``hand_notify``) would
  refuse it forever.
"""

from __future__ import annotations

from typing import Any, Callable

from records_contract import both_names

from .. import hand_delivery, hand_notify
from ..hand_delivery import Refused
from ..work_kind_proof import WORKSPACE_STATE
from ..proof import readback
from . import allowance

DOCUMENT_DELIVERABLES = WORKSPACE_STATE
#: The code a delivery past the allowance with no approval is refused under.
OVER_ALLOWANCE = "over_allowance_unapproved"


def _already_covered(d: Any, env: dict[str, Any], read: dict[str, int]) -> list[str]:
    """The files read that an earlier delivery on the matter already covers."""
    matter_id = str((env.get("matter") or {}).get("id") or "")
    if not matter_id:
        raise Refused("the task's envelope names no matter id; an update's new pages cannot be checked")
    got = hand_delivery.client(d)._request({"action": "medchron_task_status", "matter_id": matter_id})
    before = set((got.get("matter") or {}).get("covered_document_ids") or [])
    return sorted(before & set(read))


def _within_allowance(d: Any, task_id: str, pages: int) -> None:
    """The pages read fit the cycle's pages left (this task's own work left out) plus
    the pages SMD approved for this task; refused under ``OVER_ALLOWANCE`` otherwise."""
    state = d.broker.allowance(exclude_task_id=task_id)
    left = int(state.get("remaining") or 0) if state.get("authored") else 0
    approved = allowance.approved_pages(d.task_dir(task_id))
    if pages > left + approved:
        raise Refused(
            f"{OVER_ALLOWANCE}: the delivery read {pages:,} pages and the cycle has {left:,} left with "
            f"{approved:,} approved past the allowance for this task; nothing was written"
        )


def row(
    d: Any, task_id: str, fields: dict[str, Any], *, update: bool, same: Callable[[dict[str, Any]], bool]
) -> dict[str, Any]:
    """The ledger row of the workspace's delivery, every check passed. Raises Refused."""
    got, st, env = hand_delivery.check_task(
        d,
        task_id,
        noun="chronology",
        recordable=frozenset(),
        resumable_daemon=frozenset({DOCUMENT_DELIVERABLES}),
        refused_why="the Document Deliverables System records a delivery only for a task the firm's workspace took",
        requester_keys=("requested_by", "request_ref"),
        reply_kind="medchron_task",
        finishable=same,
        queued_ok=True,
    )
    if got.get("state") == "delivered":
        return got  # this tool's own write, cut short: the checks below held when it landed
    reason = str(got.get("reason") or "")
    if not reason.startswith(DOCUMENT_DELIVERABLES):
        raise Refused(f"task {task_id} is running but not in the firm's workspace (no workrunner reason)")
    if reason.startswith(allowance.WORKSPACE_WAITING):
        raise Refused(f"task {task_id} waits on SMD's approval of pages past the allowance; nothing was written")
    cents = int(got.get("cents") or 0)
    if cents > 0 and cents != st.get("cents"):
        raise Refused(
            f"task {task_id} carries a cost the Document Deliverables System did not record ({cents:,} cents); its delivery "
            "would replace it. Nothing was written"
        )
    twice = _already_covered(d, env, fields["delivery"]["pages_read"]) if update else []
    if twice:
        raise Refused(
            f"an update reads only files no delivery on the matter covers; {len(twice)} read here are covered "
            f"already (e.g. {twice[0]}), and their pages would be debited twice. Nothing was written"
        )
    _within_allowance(d, task_id, int(fields["pages"]))
    return got


def gate(
    d: Any, task_id: str, files: list[dict[str, Any]], *, notify: bool, seat_factory: Any = None
) -> dict[str, Any]:
    """``{"email": ..., "checked": [...]}``: without ``notify`` nothing is read and no email
    is sent; with it every file reads back by id, size and sha256, or ``Refused``."""
    if not notify:
        return {"email": hand_notify.NO_EMAIL}
    try:
        env = both_names.read_json(d.task_dir(task_id) / "envelope.json")
    except (OSError, ValueError) as exc:
        raise Refused(f"--notify needs the task's envelope ({exc}); nothing was written") from exc
    matter_id = hand_notify.matter_id_of(env)
    if not matter_id:
        raise Refused("--notify needs the matter the files were filed to, and the envelope names none")
    seat = hand_notify.matter_seat(seat_factory or hand_notify._seat_client)
    rows = hand_notify._listing(seat, matter_id)
    checked = []
    for f in files:
        label = f"file {f['file_id']} ({f.get('name') or 'unnamed'})"
        on = rows.get(str(f["file_id"]))
        if on is None or on.get("deleted"):
            raise Refused(f"{label} is not on matter {matter_id} in Smokeball now; nothing was written")
        if on.get("size") is not None and int(on.get("size") or 0) != int(f["bytes"]):
            raise Refused(f"{label} is {on.get('size')} bytes on the matter, not {f['bytes']}; nothing was written")
        got = readback.remote_sha_settled(seat, matter_id, str(f["file_id"]), d.task_dir(task_id) / ".readback")
        if got != f["sha256"]:
            raise Refused(
                f"{label} does not read back at the record's sha256 ({got or 'no download'}); nothing was written"
            )
        checked.append({"file_id": str(f["file_id"]), "on_matter": True, "sha256": got})
    subject = hand_notify.subject_of(str(env.get("request_ref") or ""))
    return {"email": f"the Operator WILL email the requester: {subject}", "checked": checked}


__all__ = ["OVER_ALLOWANCE", "gate", "row"]
