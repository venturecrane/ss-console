"""A task's own state file, ``daemon.json`` in its folder: read and written here for every lane.

One that does not read (cut short mid-write, or never a JSON object) used to stop the whole lane: every look reads
every folder, and the first bad one raised. It is now a task in no state any lane acts on (:data:`UNREADABLE`): never
claimed, run, answered, wiped or written over (:class:`Unreadable`), and SMD is told once. It is
written whole or not at all, so a Machine stopped mid-write leaves the state before."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from records_contract import both_names

logger = logging.getLogger("tasks.daemon")

NAME = "daemon.json"
UNREADABLE = "unreadable"
_told: set[str] = set()


class Unreadable(OSError):
    """Nothing is written over a state that does not read: the take and the reply still owed may be in it."""


def read(d: Any, task_id: str) -> dict[str, Any]:
    path = Path(d.task_dir(task_id)) / NAME
    try:
        said = both_names.read_json(path) if path.is_file() else {}
    except (OSError, ValueError) as exc:
        said = type(exc).__name__
    if isinstance(said, dict):
        return said
    _tell(d, task_id, path)
    return {"state": UNREADABLE}


def merge(d: Any, task_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    """The state with ``fields`` changed, written; :class:`Unreadable`, and the file as it was, when it does not read."""
    st = read(d, task_id)
    if st.get("state") == UNREADABLE:
        raise Unreadable(f"{d.WORK_KIND} task {task_id}: its state file does not read, so nothing was written to it")
    st = {**st, **fields}
    write(d.task_dir(task_id), st)
    return st


def write(task_dir: Path, st: dict[str, Any]) -> None:
    """Beside the file, then over it, keeping its owner and mode: a hand tool run as another user writes it too."""
    path, part = task_dir / NAME, task_dir / f".{NAME}.part"
    part.unlink(missing_ok=True)
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o666)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(both_names.stored_json(st, indent=1))
        if path.is_file():
            was = path.stat()
            if (was.st_uid, was.st_gid) != (os.fstat(fd).st_uid, os.fstat(fd).st_gid):
                os.fchown(fd, was.st_uid, was.st_gid)
            os.fchmod(fd, was.st_mode & 0o777)
    part.replace(path)


def _tell(d: Any, task_id: str, path: Path) -> None:
    """SMD's one page of this process for the file. Not ``watch.alert``, which keeps what it said in the file."""
    from document_deliverables.seat.wire.broker_client import BrokerError
    from .proof import watch

    if str(path) in _told or watch.in_proof_run(d):
        return
    detail = "the task's state file on the seat does not read, so the seat leaves the task alone; its reply may not have gone"
    ask = {"action": "delivery_proof_alert", "work_kind": d.WORK_KIND, "task_id": task_id, "attempt": 1}
    try:
        watch._client(d)._request({**ask, "code": "wake_lost", "detail": detail})
    except (BrokerError, OSError, AttributeError, TypeError, ValueError) as exc:
        logger.error("%s task %s: %s; SMD could not be told: %s", d.WORK_KIND, task_id, detail, exc)
        return
    _told.add(str(path))
    logger.error("%s task %s: %s", d.WORK_KIND, task_id, detail)


__all__ = ["NAME", "UNREADABLE", "Unreadable", "merge", "read", "write"]
