"""Every job the seat still keeps, per queue: ids and codes only, read only (mixed into seat_calls ``RealSeat``).

``kept_jobs`` lists, for each queue it is given (``specs``: a tag, the queue folder, the folder of job dirs),
every waiting envelope (``<queue>/<job>.json``) and every envelope a job dir still keeps
(``<jobs>/<job>/envelope.json``, until the seat wipes it), the queued copy first. Of each envelope it returns
the job id, where it was read, and the three fields that say its kind (``document_class``, whether it is a
revision, whether it updates a delivered chronology): never the matter, the request or a name. One root
python on the seat, reading files, writing nothing.

The readiness sweep (readiness_sweep.py) builds the specs from the seat's layout and reads each kind from the
answer, so the sweep finds the replayable requests itself.
"""

from __future__ import annotations

import json
import re
from typing import Any

from workrunner_adapters.seat_errors import SeatUnreachable

KEPT_READS = frozenset({"kept_jobs"})
#: A job id as the seat names one (a ULID): anything else in a queue folder is not a job.
JOB_ID = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_-]{0,79}$")

KEPT_SCRIPT = r"""
import json, os, sys
out = []
for tag, queue, jobs in json.loads(sys.argv[1]):
    seen = set()
    for where, base in (("queue", queue), ("job_dir", jobs)):
        try:
            entries = sorted(os.listdir(base))
        except OSError:
            continue
        for e in entries:
            if where == "queue":
                if not e.endswith(".json"):
                    continue
                job, path = e[:-5], os.path.join(base, e)
            else:
                job, path = e, os.path.join(base, e, "envelope.json")
            if job in seen or not os.path.isfile(path):
                continue
            try:
                with open(path, encoding="utf-8") as fh:
                    env = json.load(fh)
            except (OSError, ValueError):
                continue
            if not isinstance(env, dict):
                continue
            seen.add(job)
            out.append({"tag": tag, "job": job, "from": where, "document_class": str(env.get("document_class") or ""),
                        "revise": bool(env.get("revise")), "update": bool(env.get("update"))})
print("@@SEAT@@" + json.dumps({"ok": True, "jobs": out}))
"""


#: A drafting job's request record (the broker's ``drafting_jobs`` row in the audit db): the fields an envelope
#: names, never the request's words (those are the workspace's own saved request). By job id; else by the
#: request's reference and class; else the newest of the matter's number and class.
RECORD_SCRIPT = r"""
import json, sqlite3, sys
paths, job, ref, number, klass = json.loads(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
cols = "id, matter_id, matter_number, file_to_matter_id, document_class, requester, request_ref, state"
for path in paths:
    try:
        conn = sqlite3.connect("file:" + path + "?mode=ro", uri=True)
        if job:
            row = conn.execute("SELECT " + cols + " FROM drafting_jobs WHERE id = ?", (job,)).fetchone()
        elif ref:
            row = conn.execute("SELECT " + cols + " FROM drafting_jobs WHERE request_ref = ? AND document_class = ? "
                               "ORDER BY created_at DESC", (ref, klass)).fetchone()
        else:
            row = conn.execute("SELECT " + cols + " FROM drafting_jobs WHERE matter_number = ? AND document_class = ? "
                               "ORDER BY created_at DESC", (number, klass)).fetchone()
    except sqlite3.Error:
        continue
    if row:
        keys = ["job_id", "matter_id", "matter_number", "file_to_matter_id", "document_class", "requester",
                "request_ref", "state"]
        print("@@SEAT@@" + json.dumps({"ok": True, **dict(zip(keys, row))}))
        break
else:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "no_record"}))
"""
RECORD_READS = frozenset({"drafting_record"})


class KeptOps:
    """Mixed into RealSeat: uses its ``_root`` and ``_payload``."""

    def op_kept_jobs(self, specs: list[list[str]]) -> dict[str, Any]:
        got = self._payload(self._root(["python3", "-I", "-c", KEPT_SCRIPT, json.dumps(specs)]).stdout)  # type: ignore[attr-defined]
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no listing from the seat")
        jobs = [j for j in got.get("jobs") or [] if isinstance(j, dict) and JOB_ID.match(str(j.get("job") or ""))]
        return {"ok": bool(got.get("ok")), "jobs": jobs}

    def op_drafting_record(
        self, job: str = "", request_ref: str = "", matter_number: str = "", document_class: str = ""
    ) -> dict[str, Any]:
        """A drafting job's request record from the seat's audit db (read only): see ``RECORD_SCRIPT``."""
        layout: dict[str, str] = self.layout  # type: ignore[attr-defined]
        paths = [layout[k] for k in ("AUDIT_DB", "AUDIT_VOLUME_DB") if layout.get(k)]
        argv = [
            "python3",
            "-I",
            "-c",
            RECORD_SCRIPT,
            json.dumps(paths),
            job,
            request_ref,
            matter_number,
            document_class,
        ]
        got = self._payload(self._root(argv).stdout)  # type: ignore[attr-defined]
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no drafting record from the seat")
        return got


__all__ = ["JOB_ID", "KEPT_READS", "KEPT_SCRIPT", "RECORD_READS", "RECORD_SCRIPT", "KeptOps"]
