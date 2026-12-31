"""Record a demand SMD finished and filed by hand as the demand job's delivery.

    python -m tasks.demand.deliver_by_smd <job_id> --filed <file_id>[:<role>] ... --by <you> [--notify] --dry-run
    python -m tasks.demand.deliver_by_smd <job_id> --filed <file_id>[:<role>] ... --by <you> [--notify] --confirm <digest>

    # the work runner's own delivery of a demand the firm's workspace took (workspace_delivery.py):
    python -m tasks.demand.deliver_by_smd <job_id> --filed <file_id>:<role> ... --by workrunner --notify --dry-run

WHY THIS EXISTS (2026-12-09). The drafting lane and the chronology each had a
recorder for a document SMD finished by hand (``drafting/deliver_by_smd.py``,
``medchron/deliver_by_smd.py``); the demand lane had none. A demand letter SMD
finished and filed by hand left its job ``failed`` for good: the delivery was
never recorded, and nothing proved which files were filed.

THE FILES ARE READ FROM THE MATTER, NOT TYPED. Each ``--filed`` names one file
id (and its role, ``demand`` unless given: ``gap_audit``, ``attorney_notes``,
``coverage_report``). The tool reads each one by id from the matter the job
files on (the envelope's ``file_to``, else its ``matter``), with the seat's own
Smokeball client: its name, its size, its folder, and its sha256 from a
download. A file id not on the matter, deleted, or in another folder than the
rest is refused before anything is written.

RECORDING SENDS NO EMAIL. Without ``--notify`` this records the delivery and
arms no wake: the requester is not emailed. ``--notify`` arms the lane's own
DELIVER wake, so the Operator sends its bound reply in the request thread, and
it is refused unless every file was filed today in the seat's timezone (or
``--filed-at`` names a time within 24 hours): ``hand_notify.check_files``. The
dry run says in one line whether an email will be sent.

What it writes, in the demand lane's own order (``demand_work_kind._report``: the
proof before the record, ``proof/watch.settle``):

  1. one ``DELIVERY_PROVEN`` row with each file's id, size and sha256;
  2. the ledger row moves ``failed`` -> ``running`` -> ``delivered``, with the
     folder and the files (name, size, role);
  3. the job's daemon state goes terminal (``delivered``), with no wake; with
     ``--notify``, the lane's DELIVER wake pending.

A run cut short is finished by running it again (``hand_delivery.check_job``).
What it refuses, nothing written: a held job (withdraw it first with
``tasks.stop``), a job running or queued, one already delivered or with a
delivered reply claimed, another live job on the same matter or for the same
request, a job dir with no envelope. The live run must repeat the dry run's
digest.

Root only, on the seat, with the jobs venv's python; any environment name the
shell does not set is read from the running daemon's own environment, by name
only (``hand_delivery.daemon_env``). Runbook: ``docs/runbooks/operator/demand-deliver-by-smd.md``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from records_contract import both_names

from .. import budget, daemon as daemon_mod, demand_work_kind, hand_delivery, hand_notify, seat_config, spend
from ..broker_client import BrokerError
from ..hand_delivery import Refused
from ..proof import readback, watch
from . import workspace_delivery

REPLY_KIND = "demand_task"
#: The ledger state a hand delivery is recorded from: a job that failed, or one
#: SMD stopped (``tasks.stop`` records it ``failed`` with a ``stopped_by_smd:`` reason).
RECORDABLE_FROM = frozenset({"failed"})
#: Daemon states of a job that has ended (the stop's own is ``stopped_by_smd``).
ENDED_DAEMON = frozenset({"failed", "stopped_by_smd"})
#: The roles the lane files under (``demand/deliver.py`` ``write_manifest``); the wake names files by them.
ROLES = ("demand", "gap_audit", "attorney_notes", "coverage_report")
DEFAULT_ROLE = "demand"
#: Another job in one of these states blocks the record (the ledger's one unfinished demand per matter).
LIVE = frozenset({"submitted", "running"})
#: What the tool needs from the daemon's environment (``daemon.build``, ``demand_work_kind.build_work_kind``),
#: and the Smokeball settings the read of the matter needs (``hand_notify.ENV_NAMES``).
ENV = (
    daemon_mod.SOCKET_ENV,
    seat_config.SLUG_VAR,
    daemon_mod.RUN_DIR_ENV,
    demand_work_kind.QUEUE_ENV,
    budget.PRICING_ENV,
    *hand_notify.ENV_NAMES,
)


def parse_filed(values: list[str], *, need_demand: bool = True) -> list[tuple[str, str]]:
    """``[(file_id, role)]`` from ``--filed <file_id>[:<role>]``. Raises Refused. ``need_demand`` false (the
    work runner's own delivery): a gap audit alone, or the Coverage Posture Report, is a delivery too, as the
    seat's own route files it."""
    out: list[tuple[str, str]] = []
    for raw in values or []:
        fid, _sep, role = str(raw).strip().partition(":")
        fid, role = fid.strip(), (role.strip() or DEFAULT_ROLE)
        if not fid:
            raise Refused(f"--filed {raw!r} names no file id")
        if role not in ROLES:
            raise Refused(f"--filed {raw}: the role must be one of {list(ROLES)}")
        out.append((fid, role))
    if not out:
        raise Refused("--filed must name every file filed on the matter, by its file id")
    if len({fid for fid, _r in out}) != len(out):
        raise Refused("--filed names one file id twice")
    if need_demand and not any(role == "demand" for _f, role in out):
        raise Refused("--filed must name the filed demand letter (role demand)")
    if not any(role in ("demand", "gap_audit", "coverage_report") for _f, role in out):
        raise Refused("--filed must name the demand, the gap audit or the Coverage Posture Report")
    return out


def _envelope(d: Any, task_id: str) -> dict[str, Any]:
    try:
        env = both_names.read_json(Path(d.task_dir(task_id)) / "envelope.json")
    except (OSError, ValueError) as exc:
        raise Refused(f"job {task_id} has no readable envelope in its job dir ({exc}); nothing was written") from exc
    if not isinstance(env, dict):
        raise Refused(f"job {task_id}'s envelope is not an object; nothing was written")
    return env


def filed_matter(env: dict[str, Any]) -> str:
    """The matter the demand files on: the envelope's ``file_to`` (a rehearsal), else its ``matter``."""
    for key in ("file_to", "matter"):
        m = env.get(key)
        if isinstance(m, dict) and str(m.get("id") or "").strip():
            return str(m["id"]).strip()
    raise Refused("the job's envelope names no matter the demand was filed to; nothing was written")


def _one_file(seat: Any, matter_id: str, row: dict[str, Any] | None, fid: str, role: str, scratch: Path) -> dict:
    """One filed file as read back from the matter: id, name, size, sha256, role, folder."""
    if row is None or row.get("deleted"):
        raise Refused(f"file {fid} is not on matter {matter_id} in Smokeball now; nothing was written")
    sha = readback.remote_sha_settled(seat, matter_id, fid, scratch)
    if sha is None:
        raise Refused(
            f"file {fid} on matter {matter_id} could not be downloaded to read its sha256; nothing was written"
        )
    raw = {"file_id": fid, "name": readback.vendor_name(row), "bytes": row.get("size"), "sha256": sha}
    clean = hand_delivery.checked_file(raw, need_sha=True, need_name=True)
    return {**clean, "role": role, "folder_id": str(row.get("folderId") or "")}


def read_filed(seat: Any, matter_id: str, filed: list[tuple[str, str]], scratch: Path) -> tuple[str, list[dict]]:
    """``(folder_id, files)``: every ``--filed`` id read from the matter, all in one folder. Raises Refused."""
    rows = hand_notify._listing(seat, matter_id)
    files = [_one_file(seat, matter_id, rows.get(fid), fid, role, scratch) for fid, role in filed]
    folders = {f.pop("folder_id") for f in files}
    if len(folders) != 1 or "" in folders:
        raise Refused("the filed files are not in one folder on the matter; a delivery is one dated folder")
    return folders.pop(), files


def _stored_files(row: dict[str, Any]) -> list[Any] | None:
    try:
        return (json.loads(row.get("delivery_json") or "{}") or {}).get("files")
    except ValueError:
        return None


def _twin(d: Any, row: dict[str, Any]) -> str | None:
    """Another job that a delivery of this one would collide with: one live on
    the same matter, or one for the same request email (a re-run) not failed."""
    client = hand_delivery.client(d)
    for other in client._request({"action": "demand_task_status"}).get("jobs") or []:
        oid = str(other.get("id") or "")
        if oid == row.get("id") or other.get("state") in ("failed", "held"):
            continue
        if other.get("state") in LIVE and other.get("matter_id") == row.get("matter_id"):
            return oid
        full = client._request({"action": "demand_task_status", "task_id": oid}).get("job") or {}
        if full.get("request_ref") and full.get("request_ref") == row.get("request_ref"):
            return oid
    return None


def _recordable_row(d: Any, task_id: str, folder_id: str, files: list[dict[str, Any]]) -> dict[str, Any]:
    """The job's ledger row, when this tool may record it. Raises Refused."""

    def ours(row: dict[str, Any]) -> bool:
        return row.get("folder_id") == folder_id and _stored_files(row) == files

    row, _st, _env = hand_delivery.check_task(
        d,
        task_id,
        noun="demand",
        recordable=RECORDABLE_FROM,
        resumable_daemon=ENDED_DAEMON,
        refused_why="only a failed or withdrawn demand is recorded as delivered by SMD",
        requester_keys=("requested_by", "request_ref"),
        reply_kind=REPLY_KIND,
        finishable=ours,
    )
    twin = _twin(d, row)
    if twin is not None:
        raise Refused(
            f"job {twin} is live on the same matter or for the same request email; recording {task_id} "
            "would collide with it. Nothing was written"
        )
    return row


def _refuse_held(d: Any, task_id: str) -> None:
    first = d.broker.status(task_id)
    if first is not None and first.get("state") == "held":
        raise Refused(
            f"job {task_id} is held. Withdraw it first (operator/bin/work-kind-proof.sh <seat> withdraw demand "
            f"{task_id} --by <you> --why '<reason>'), then record the delivery; nothing was written"
        )


def _email(
    seat: Any, matter_id: str, env: dict, files: list[dict], *, notify: bool, filed_at: str | None, now: Any
) -> dict[str, Any]:
    """Whether the requester gets the Operator's bound reply: never without ``notify``."""
    if not notify:
        return {"email": hand_notify.NO_EMAIL}
    rec = {"filed_at": filed_at} if filed_at else {}
    when = now or datetime.now(timezone.utc)
    checked = hand_notify.check_files(seat, matter_id, files, rec, now=when, tz=hand_notify.seat_tz())
    subject = hand_notify.subject_of(str(env.get("request_ref") or ""))
    return {"email": f"the Operator WILL email the requester: {subject}", "checked": checked}


def plan(
    d: Any,
    task_id: str,
    filed: list[tuple[str, str]],
    *,
    by: str,
    notify: bool = False,
    filed_at: str | None = None,
    seat_factory: Callable[[], Any] | None = None,
    now: Any = None,
) -> dict[str, Any]:
    """Every check, and what would be written. Raises Refused. No wake unless ``notify``."""
    if not str(by or "").strip():
        raise Refused("--by is required: who at SMD filed the demand")
    _refuse_held(d, task_id)
    env = _envelope(d, task_id)
    matter_id = filed_matter(env)
    seat = hand_notify.matter_seat(seat_factory or hand_notify._seat_client)
    folder_id, checked = read_filed(seat, matter_id, filed, Path(d.task_dir(task_id)) / ".readback")
    files = [{"name": f["name"], "size": f["bytes"], "role": f["role"]} for f in checked]
    if by.strip() == workspace_delivery.DOCUMENT_DELIVERABLES:
        # The firm's workspace's own delivery of its own take (workspace_delivery.py), never SMD's by hand.
        def same(row: dict[str, Any]) -> bool:
            return row.get("folder_id") == folder_id and _stored_files(row) == files

        return workspace_delivery.plan(
            d, task_id, env=env, folder_id=folder_id, checked=checked, notify=notify, same=same
        )
    row = _recordable_row(d, task_id, folder_id, files)
    cents = spend.recorded_cents(d.task_dir(task_id), d.WORK_KIND, int(row.get("cents") or 0))
    records: list[tuple[str, dict[str, Any]]] = [("running", {})] if row.get("state") == "failed" else []
    if row.get("state") != "delivered":
        delivery = {"files": files, "coverage_report": False, "cents": cents, "delivered_by": "smd"}
        delivery["by"] = f"smd:{by.strip()[:120]}"
        records.append(("delivered", {"cents": cents, "folder_id": folder_id, "delivery": delivery}))
    email = _email(seat, matter_id, env, checked, notify=notify, filed_at=filed_at, now=now)
    wake_fields = {"cents": cents, "folder_id": folder_id, "files": files, "delivered_by": "smd"}
    task = d._compose_wake(task_id, "delivered", wake_fields)
    return {
        "task_id": task_id,
        "from_state": row.get("state"),
        **email,
        "proof_first": True,
        "records": records,
        "proof": hand_delivery.proof_request(
            d, task_id, checked, review="released", attempt=watch._attempt(d, task_id)
        ),
        "state": {"state": "delivered", "delivered_by": "smd", "reason": None, "wake": hand_notify.wake(task, notify)},
    }


def apply(d: Any, p: dict[str, Any]) -> None:
    """The plan's writes, in the lane's order: the proof, the ledger, the daemon state (and for the work
    runner's own delivery, its take's queued envelope set aside after)."""
    if p.get("state", {}).get("delivered_by") == workspace_delivery.DOCUMENT_DELIVERABLES:
        workspace_delivery.apply(d, p)
        return
    hand_delivery.apply(d, p)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tasks.demand.deliver_by_smd", description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("task_id")
    ap.add_argument(
        "--filed",
        action="append",
        default=[],
        metavar="FILE_ID[:ROLE]",
        help=f"one file filed on the matter, by its file id; role {'/'.join(ROLES)} (default {DEFAULT_ROLE})",
    )
    ap.add_argument("--by", default="", help="who at SMD filed the demand (required)")
    ap.add_argument(
        "--notify",
        action="store_true",
        help="arm the DELIVER wake so the Operator sends its bound reply (refused unless every file was filed today)",
    )
    ap.add_argument(
        "--filed-at", default=None, help="with --notify: when the files were filed (ISO 8601), if not today"
    )
    ap.add_argument("--dry-run", action="store_true", help="print what would be written and its digest; write nothing")
    ap.add_argument("--confirm", default=None, help="the digest the dry run printed")
    a = ap.parse_args(argv)
    if not a.filed:
        ap.error("--filed is required: every file filed on the matter, by its file id")
    if not a.by.strip():
        ap.error("--by is required: who at SMD filed the demand")
    if a.filed_at and not a.notify:
        ap.error("--filed-at is for --notify only")
    for k, v in hand_delivery.daemon_env([n for n in ENV if not os.environ.get(n)]).items():
        os.environ[k] = v
    d = demand_work_kind.build_work_kind(daemon_mod.build())
    after = (
        "the daemon dispatches its DELIVER wake on its next tick and the Operator sends its bound reply"
        if a.notify
        else "no wake and no email (tell the requester by hand, or record with --notify)"
    )
    return hand_delivery.run_cli(
        d,
        lambda work_kind: plan(
            work_kind,
            a.task_id,
            parse_filed(a.filed, need_demand=a.by.strip() != workspace_delivery.DOCUMENT_DELIVERABLES),
            by=a.by,
            notify=a.notify,
            filed_at=a.filed_at,
        ),
        dry_run=a.dry_run,
        confirm=a.confirm,
        use_digest=True,
        partial=(BrokerError,),
        done=f"recorded {a.task_id} delivered; {after}",
        applier=apply,
    )


__all__ = [
    "ENV",
    "REPLY_KIND",
    "ROLES",
    "Refused",
    "apply",
    "filed_matter",
    "main",
    "parse_filed",
    "plan",
    "read_filed",
]


if __name__ == "__main__":
    sys.exit(main())
