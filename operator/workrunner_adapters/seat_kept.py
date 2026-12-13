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


class KeptOps:
    """Mixed into RealSeat: uses its ``_root`` and ``_payload``."""

    def op_kept_jobs(self, specs: list[list[str]]) -> dict[str, Any]:
        got = self._payload(self._root(["python3", "-I", "-c", KEPT_SCRIPT, json.dumps(specs)]).stdout)  # type: ignore[attr-defined]
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no listing from the seat")
        jobs = [j for j in got.get("jobs") or [] if isinstance(j, dict) and JOB_ID.match(str(j.get("job") or ""))]
        return {"ok": bool(got.get("ok")), "jobs": jobs}


__all__ = ["JOB_ID", "KEPT_READS", "KEPT_SCRIPT", "KeptOps"]
