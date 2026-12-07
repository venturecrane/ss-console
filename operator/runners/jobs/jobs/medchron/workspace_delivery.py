"""The checks of a chronology the firm's workspace delivers (``deliver_by_smd --by workrunner``).

Split from ``deliver_by_smd.py``, which keeps the record, the digest and the
writes; these are the work runner's own refusals, each a gate of the move onto
the rebuilt job runner (2026-12-07):

* ``row``: only an open take is recorded (the daemon state ``workrunner``, the
  row ``running`` with a ``workrunner`` reason, not the allowance wait); a
  running cost on the row must be the work runner's own (``progress --cents``),
  never the old route's; an update reads no file an earlier delivery covers; and
  the pages read fit the cycle's pages left plus SMD's approved pages, read
  from the ledger now (``over_allowance_unapproved``).
* ``gate``: with ``--notify``, every filed file is read back from the matter by
  its id, at its size, and its sha256 compared, never by the date it was filed:
  a work-runner delivery may be recorded the day after its filing (a joint
  matter filed across two days, a filing just before midnight, a retry next
  morning), and the hand route's today-or-24-hours rule (``hand_notify``) would
  refuse it forever.
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable

from .. import hand_delivery, hand_notify
from ..hand_delivery import Refused
from ..lane_proof import WORKSPACE_STATE
from ..proof import readback
from . import allowance

WORKRUNNER = WORKSPACE_STATE
#: The code a delivery past the allowance with no approval is refused under.
OVER_ALLOWANCE = "over_allowance_unapproved"


def _already_covered(d: Any, env: dict[str, Any], read: dict[str, int]) -> list[str]:
    """The files read that an earlier delivery on the matter already covers."""
    matter_id = str((env.get("matter") or {}).get("id") or "")
    if not matter_id:
        raise Refused("the job's envelope names no matter id; an update's new pages cannot be checked")
    got = hand_delivery.client(d)._request({"action": "medchron_job_status", "matter_id": matter_id})
    before = set((got.get("matter") or {}).get("covered_document_ids") or [])
    return sorted(before & set(read))


def _within_allowance(d: Any, job_id: str, pages: int) -> None:
    """The pages read fit the cycle's pages left (this job's own work left out) plus
    the pages SMD approved for this job; refused under ``OVER_ALLOWANCE`` otherwise."""
    state = d.broker.allowance(exclude_job_id=job_id)
    left = int(state.get("remaining") or 0) if state.get("authored") else 0
    approved = allowance.approved_pages(d.job_dir(job_id))
    if pages > left + approved:
        raise Refused(
            f"{OVER_ALLOWANCE}: the delivery read {pages:,} pages and the cycle has {left:,} left with "
            f"{approved:,} approved past the allowance for this job; nothing was written"
        )


def row(
    d: Any, job_id: str, fields: dict[str, Any], *, update: bool, same: Callable[[dict[str, Any]], bool]
) -> dict[str, Any]:
    """The ledger row of the work runner's delivery, every check passed. Raises Refused."""
    got, st, env = hand_delivery.check_job(
        d,
        job_id,
        noun="chronology",
        recordable=frozenset(),
        resumable_daemon=frozenset({WORKRUNNER}),
        refused_why="the work runner records a delivery only for a job the firm's workspace took",
        requester_keys=("requested_by", "request_ref"),
        reply_kind="medchron_job",
        finishable=same,
        queued_ok=True,
    )
    if got.get("state") == "delivered":
        return got  # this tool's own write, cut short: the checks below held when it landed
    reason = str(got.get("reason") or "")
    if not reason.startswith(WORKRUNNER):
        raise Refused(f"job {job_id} is running but not in the firm's workspace (no workrunner reason)")
    if reason.startswith(allowance.WORKSPACE_WAITING):
        raise Refused(f"job {job_id} waits on SMD's approval of pages past the allowance; nothing was written")
    cents = int(got.get("cents") or 0)
    if cents > 0 and cents != st.get("cents"):
        raise Refused(
            f"job {job_id} carries a cost the work runner did not record ({cents:,} cents); its delivery "
            "would replace it. Nothing was written"
        )
    twice = _already_covered(d, env, fields["delivery"]["pages_read"]) if update else []
    if twice:
        raise Refused(
            f"an update reads only files no delivery on the matter covers; {len(twice)} read here are covered "
            f"already (e.g. {twice[0]}), and their pages would be debited twice. Nothing was written"
        )
    _within_allowance(d, job_id, int(fields["pages"]))
    return got


def _sha(seat: Any, matter_id: str, file_id: str, scratch: Any) -> str | None:
    """The file's sha256 as the vendor serves it, with the filing's own tries and pause."""
    for attempt in range(readback.READBACK_TRIES):
        if attempt:
            time.sleep(readback.READBACK_PAUSE_SECONDS)
        got = readback.remote_sha(seat, matter_id, file_id, scratch)
        if got is not None:
            return got
    return None


def gate(d: Any, job_id: str, files: list[dict[str, Any]], *, notify: bool, seat_factory: Any = None) -> dict[str, Any]:
    """``{"email": ..., "checked": [...]}``: without ``notify`` nothing is read and no email
    is sent; with it every file reads back by id, size and sha256, or ``Refused``."""
    if not notify:
        return {"email": hand_notify.NO_EMAIL}
    try:
        env = json.loads((d.job_dir(job_id) / "envelope.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"--notify needs the job's envelope ({exc}); nothing was written") from exc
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
        got = _sha(seat, matter_id, str(f["file_id"]), d.job_dir(job_id) / ".readback")
        if got != f["sha256"]:
            raise Refused(
                f"{label} does not read back at the record's sha256 ({got or 'no download'}); nothing was written"
            )
        checked.append({"file_id": str(f["file_id"]), "on_matter": True, "sha256": got})
    subject = hand_notify.subject_of(str(env.get("request_ref") or ""))
    return {"email": f"the Operator WILL email the requester: {subject}", "checked": checked}


__all__ = ["OVER_ALLOWANCE", "gate", "row"]
