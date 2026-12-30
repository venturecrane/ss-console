"""``handover_correct``: SMD saved a corrected file over one a handed-over request delivered; the delivery says so.

Root only, called by ``tasks.handover_seat correct`` once it has read every file back from its matter at the new
sha256. The delivery's own record (``handover_deliveries.files_json``) is corrected in place: the file's entry takes the
new sha256 and size, and ``corrected`` keeps each earlier sha256 with when it was replaced. So the two readers of a
delivery's files both see the bytes the firm has now: the note that cites the document (``note_filed``) and the
documents the matter's next request starts from (``handover_return._handed_on_matter``).

It takes only a row already delivered and only files that delivery holds; anything else refuses the whole call and
nothing changes. A correction already recorded is answered ``recorded: 0``. With ``look`` it writes nothing and answers
the row's matters and each file's entry, for root to read the files back by. Sends nothing, files nothing. One
``DELIVERY_CORRECTED`` row per correction: ids and hashes only (Law 15), written before the record it describes: that row alone means the correction was attempted, and
the delivery's own record says whether it was made.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from . import handover, handover_settle
from .audit_ledger import _iso_utc
from .broker_context import BrokerContext

VERBS: tuple[str, ...] = ("handover_correct",)
AUDIT_TYPE = "DELIVERY_CORRECTED"


def _delivery(db_path: str, owed_id: Any) -> tuple[Any, list[dict[str, Any]]]:
    """The delivered row and its files. Raises ``Refused``: ``no_such_row``, or ``not_delivered``."""
    from .handover_return import Refused, _connect, _owed_id

    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT o.id, o.envelope_json, o.closed_at, d.files_json FROM smd_owed o "
            "LEFT JOIN handover_deliveries d ON d.owed_id = o.id WHERE o.id = ? AND o.reason != ''",
            (_owed_id(owed_id),),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise Refused("no_such_row", "there is no hand-over row with that id")
    if row["closed_at"] is None or row["files_json"] is None:
        raise Refused("not_delivered", "the row has no delivery to correct")
    return row, json.loads(row["files_json"])


def _named(raw: Any, held: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The corrected files by id, each one the delivery holds. Raises ``Refused``."""
    from .handover_return import Refused

    files = {f["file_id"]: f for f in handover_settle.files(raw)}
    if not files or len(files) != len(raw):
        raise Refused("no_files", "a correction names each corrected file once")
    if set(files) - {f["file_id"] for f in held}:
        raise Refused("not_in_delivery", "a named file is not one this request delivered")
    return files


def look(db_path: str, owed_id: Any, raw: Any) -> dict[str, Any]:
    """The row's matters, as ``tasks.handover_attach.matter_of`` reads them, and the named files' entries."""
    from .handover_return import _envelope, _matter_id, _tasks

    row, held = _delivery(db_path, owed_id)
    files = _named(raw, held)
    env = _envelope(row["envelope_json"])
    kept = {handover.TASKS: []} if handover.TASKS in env else {}
    on = {"envelope": kept, "tasks": _tasks(db_path, env), "matter_id": _matter_id(db_path, env)}
    return {"ok": True, "row": on, "files": [f for f in held if f["file_id"] in files]}


def correct(db_path: str, append: Callable[[dict[str, Any]], Any] | None, owed_id: Any, raw: Any) -> dict[str, Any]:
    """The named files' new sha256 and size on the delivery. Raises ``Refused``."""
    from .handover_return import Refused, _connect

    row, held = _delivery(db_path, owed_id)
    files, now = _named(raw, held), _iso_utc()
    changed, after = [], []
    for f in held:
        new = files.get(f["file_id"])
        if new is not None and new["sha256"] != f["sha256"]:
            changed.append({"file_id": f["file_id"], "was": f["sha256"], "sha256": new["sha256"]})
            was = [*(f.get("corrected") or []), {"sha256": f["sha256"], "at": now}]
            f = {**f, "sha256": new["sha256"], "bytes": new["bytes"], "corrected": was}
        after.append(f)
    if not changed:
        return {"ok": True, "recorded": 0}
    if append is None:
        raise Refused("no_ledger", "no audit log to record the correction in")
    append(
        {
            "action_type": AUDIT_TYPE,
            "actor": "smd",
            "actor_role": "root",
            "metadata": json.dumps({"owed_id": row["id"], "files": changed}, sort_keys=True, separators=(",", ":")),
        }
    )
    conn = _connect(db_path)
    try:
        with conn:
            done = conn.execute(
                "UPDATE handover_deliveries SET files_json = ? WHERE owed_id = ? AND files_json = ?",
                (json.dumps(after, sort_keys=True), row["id"], row["files_json"]),
            ).rowcount
    finally:
        conn.close()
    if done != 1:
        raise Refused("changed_meanwhile", "another correction was recorded at the same moment; run it again")
    return {"ok": True, "recorded": len(changed)}


def recorded_at(entry: dict[str, Any], delivered_at: str) -> str:
    """When a delivery's file took the bytes it records: its last correction, else the delivery. THE ONE ORDER of a
    file's versions across deliveries, for the next request's documents and for what a note may cite."""
    was = entry.get("corrected") or []
    return str(was[-1]["at"]) if was else delivered_at


def verb(broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None) -> dict[str, Any]:
    from .handover_return import _answer, _append, _db

    db, owed, files = _db(broker), request.get("owed_id"), request.get("files")
    if request.get("look") is True:
        return _answer(lambda: look(db, owed, files))
    return _answer(lambda: correct(db, _append(broker), owed, files))


__all__ = ["AUDIT_TYPE", "VERBS", "correct", "look", "recorded_at", "verb"]
