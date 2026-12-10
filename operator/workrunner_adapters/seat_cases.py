"""The read a kept case makes of the firm's seat (mixed into seat_calls ``RealSeat``), from the workspace only.

- ``case_job``: one drafting job's own record, read only, as root, from its job dir on the seat
  (``<JOBS_RUN>/drafting-jobs/<job>``; still queued: ``<JOBS_RUN>/drafting-queue/<job>.json``): its envelope
  (the firm's request text, the matter, the delivered files a revision names), the delivered documents the
  revision read (each ``filed.docx``), the Word files the job made (its ``upload_manifest.json`` rows, as
  made, each with the folder it sits in), the file ids it filed (its ``delivery*.json`` rows), and the
  ``corrections``: every later job of the lane that revises one of those files, with its request text (the
  firm's correction in its own words). No write, no send.

The bytes reach only the case's own folder on the workspace (``workrunner_adapters/case_keep.py``). Ids and
codes in the log.
"""

from __future__ import annotations

import re
from typing import Any

from workrunner_adapters.seat_errors import SeatUnreachable

#: The case ops that only read the seat: asked again on a dropped connection (seat_calls ``READS``).
CASE_READS = frozenset({"case_job"})
#: The lanes a kept case is read for: the document lanes whose job dir this script knows.
CASE_LANES = {"drafting": ("drafting-jobs", "drafting-queue")}
_JOB = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_-]{0,79}$")
#: The most bytes one case's read brings back: a job with more is answered ``too_large``, nothing sent.
MAX_BYTES = 48 * 1024 * 1024

CASE_SCRIPT = """
import base64, glob, json, os, sys
run, jobs, queue, job, cap = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5])
jd = os.path.join(run, jobs, job)
def load(p):
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return None
own = os.path.join(jd, "envelope.json") if os.path.isdir(jd) else os.path.join(run, queue, job + ".json")
env = load(own)
if env is None:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "no_job"}))
    raise SystemExit
real = os.path.realpath(jd)
seen, total, out = set(), 0, {"filed": [], "made": [], "filed_ids": []}
def blob(path):
    global total
    p = os.path.realpath(path)
    if p in seen or not p.startswith(real + os.sep) or not p.lower().endswith(".docx") or not os.path.isfile(p):
        return None
    seen.add(p)
    data = open(p, "rb").read()
    total += len(data)
    where = os.path.relpath(os.path.dirname(p), real)
    return {"name": os.path.basename(p), "data": base64.b64encode(data).decode(), "dir": where}
if os.path.isdir(jd):
    for p in sorted(glob.glob(os.path.join(jd, "**", "filed.docx"), recursive=True)):
        b = blob(p)
        if b:
            out["filed"].append(b)
    for m in sorted(glob.glob(os.path.join(jd, "**", "upload_manifest.json"), recursive=True)):
        for row in load(m) or []:
            b = blob(str((row or {}).get("local_path") or "")) if isinstance(row, dict) else None
            if b:
                b["name"] = str(row.get("name") or b["name"])
                out["made"].append(b)
    for d in sorted(glob.glob(os.path.join(jd, "**", "delivery*.json"), recursive=True)):
        rec = load(d) or {}
        rows = rec.get("files") if isinstance(rec.get("files"), list) else [rec]
        for row in rows:
            if isinstance(row, dict) and row.get("file_id"):
                out["filed_ids"].append({"file_id": str(row["file_id"]), "name": str(row.get("name") or ""),
                                         "sha256": str(row.get("sha256") or "")})
def ids_in(node):
    if isinstance(node, dict):
        mine = {str(node[k]) for k in ("file_id", "id") if isinstance(node.get(k), (str, int))}
        return mine.union(*[ids_in(v) for v in node.values()])
    if isinstance(node, list):
        return set().union(*[ids_in(v) for v in node]) if node else set()
    return set()
ours = {r["file_id"] for r in out["filed_ids"]} | ids_in(env.get("revise"))
out["corrections"] = []
for other in sorted(glob.glob(os.path.join(run, jobs, "*", "envelope.json")) + glob.glob(os.path.join(run, queue, "*.json"))):
    if os.path.realpath(other).startswith(real + os.sep):
        continue
    later = load(other)
    if os.path.getmtime(other) <= os.path.getmtime(own):
        continue  # an earlier job (the one that delivered the prior) is no correction of this one
    if isinstance(later, dict) and later.get("revise") and ours & ids_in(later.get("revise")):
        out["corrections"].append({"request_text": str(later.get("request_text") or ""),
                                   "revise": later.get("revise"), "at": os.path.getmtime(other)})
if total > cap:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "too_large"}))
    raise SystemExit
print("@@SEAT@@" + json.dumps({"ok": True, "envelope": env, **out}))
"""


class CaseOps:
    """Mixed into RealSeat: uses its ``_root``, ``_payload`` and ``layout``."""

    layout: dict[str, str]

    def op_case_job(self, lane: str, job: str) -> dict[str, Any]:
        if lane not in CASE_LANES:
            return {"ok": False, "error": "lane_not_kept"}
        if not _JOB.match(job):
            return {"ok": False, "error": "bad_id"}
        jobs, queue = CASE_LANES[lane]
        argv = ["python3", "-I", "-c", CASE_SCRIPT, self.layout["JOBS_RUN"], jobs, queue, job, str(MAX_BYTES)]
        done = self._root(argv)  # type: ignore[attr-defined]
        got = self._payload(done.stdout)  # type: ignore[attr-defined]
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no answer from the seat")
        return got


__all__ = ["CASE_LANES", "CASE_READS", "CASE_SCRIPT", "CaseOps", "MAX_BYTES"]
