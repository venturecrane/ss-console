"""The calls a records job's seat driver makes to the firm's seat (mixed into seat_calls ``RealSeat``).

- ``records_envelope``: the job's waiting envelope, root (``<RECORDS_QUEUE>/<job>.json``, written by the
  broker, workspace_broker/records_ledger.py: the requester, the request's message id and its own words,
  the matter as staff named it); the job dir's copy once the job has run.
- ``records_take``, ``records_progress``, ``records_release``, ``records_end``: ``python -m
  jobs.records.workspace_job <verb> <job> ... --by workrunner`` (every lane's take, seat_take.py); a stage
  note keeps 40 characters.
- ``records_listing``: one read-only program on the seat, root, in the jobs venv with the daemon's own
  environment: the envelope's matter resolved exactly as the send resolves it
  (``jobs.records.send_by_workspace.resolve_matter``), its listing as the send reads it (``send_check.Seat``:
  every file's id, name, folder, size and extension; no page count, which the seat holds only by a file's
  sha256), and the firm's internal-paper marks (``records-firm.yaml``).
- ``records_pull``: the listed files asked for, fetched over https into the workspace, each laid out as
  ``<file id><its extension>``, with its sha256 and size as fetched; a file not fetched is answered by id
  and reason.
- ``records_send_dry`` and ``records_send``: ``python -m jobs.records.send_by_workspace <job> <record>
  --by workrunner``, ``--dry-run`` (a read: it fetches and cuts in a folder it removes) then ``--confirm
  <digest>``. The seat names, cuts and words everything sent; the record is values only. Exit 0 done or
  printed (``"already": true`` once sent), 2 refused, 3 partway (the same confirm sent once more), 5 a
  selected file changed since the workspace read it (``changed``: select again).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

from workrunner_adapters.seat_errors import SeatUnreachable, shown_name, why_not_read
from workrunner_adapters.seat_take import BY, DONE, PARTWAY, REFUSED, TAKE_VERBS, Lane, TakeOps, answer_of

#: A stage note as the records lane keeps it (records_ledger: 40 characters).
MARKER = re.compile(r"\A[a-z][a-z0-9_]{0,39}\Z")
RECORDS = Lane(
    module="jobs.records.workspace_job",
    verbs=TAKE_VERBS,
    marker=MARKER,
    queue="RECORDS_QUEUE",
    job_dir="{JOBS_RUN}/records-jobs/{job}/envelope.json",
)
#: The send's exit for a selected file that changed on the matter since the workspace read it.
CHANGED = 5
SEND_MODULE = "jobs.records.send_by_workspace"
#: The ops that only read the seat (seat_calls ``READS``: asked again when the connection fails).
RECORDS_READS = frozenset({"records_envelope", "records_listing", "records_limits", "records_pull", "records_send_dry"})

#: Run on the seat in the jobs venv (``JOBS_PYTHON``), root, read only: the send's own resolution of the
#: envelope's matter, its own listing, and the firm's internal marks. Prints one JSON document after the
#: sentinel.
LISTING_SCRIPT = r"""
import json, os, sys
from pathlib import Path
from jobs import hand_delivery
from jobs.records import send_by_workspace as sbw
for k, v in hand_delivery.daemon_env([n for n in sbw.ENV if not os.environ.get(n)]).items():
    os.environ[k] = v
from smokeball_connector import matter_files as mf
from smokeball_connector.client import build_client_from_env
from jobs.records.firm import RecordsConfigError, load
client = build_client_from_env()
try:
    mid = sbw.resolve_matter({"matter_id": sys.argv[1]}, client)
except hand_delivery.Refused as exc:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "matter_unresolved", "why": str(exc)[:300]}))
    raise SystemExit(0)
try:
    marks = load(Path(sys.argv[2])).internal_marks()
except RecordsConfigError as exc:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "records_inputs_unusable", "why": str(exc)[:300]}))
    raise SystemExit(0)
rows, whole = mf._all_files(client, mid)
folders = mf._folder_paths(client, mid)
files = []
for r in rows:
    v = mf._row_view(r, folders)
    size = v.get("sizeBytes")
    files.append({"file_id": str(v.get("fileId") or "").lower(), "name": str(v.get("name") or ""),
                  "folder": str(v.get("folder") or ""), "size": size if isinstance(size, int) else None,
                  "ext": str(v.get("fileExtension") or "").lower().lstrip(".")})
out = {"ok": True, "matter_id": mid, "whole": bool(whole), "files": files,
       "marks": {"words": list(marks.words), "folders": list(marks.folders)}}
print("@@SEAT@@" + json.dumps(out))
"""


#: Run on the seat in the jobs venv, root, read only, with the daemon's own environment: what one records job
#: may spend, read again at every sitting. The firm's per-job cap (records-firm.yaml) and its month's budget
#: left without this job (the broker's ``records_job_status``, root's view, as the records lane meters it).
LIMITS_SCRIPT = r"""
import json, os, sys
from pathlib import Path
from jobs import daemon as daemon_mod, hand_delivery
from jobs.records import send_by_workspace as sbw
for k, v in hand_delivery.daemon_env([n for n in sbw.ENV if not os.environ.get(n)]).items():
    os.environ[k] = v
from jobs.broker_client import BrokerClient
from jobs.records.firm import RecordsConfigError, load
try:
    firm = load(Path(sys.argv[1]))
except RecordsConfigError as exc:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "records_inputs_unusable", "why": str(exc)[:300]}))
    raise SystemExit(0)
b = BrokerClient(os.environ[daemon_mod.SOCKET_ENV])
used = b._request({"action": "records_job_status", "exclude_job_id": sys.argv[2]}).get("month_cents")
if not isinstance(used, int) or isinstance(used, bool) or used < 0:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "month_not_metered"}))
    raise SystemExit(0)
out = {"ok": True, "cap_micros": int(firm.per_job_cap_usd * 1_000_000),
       "month_left_micros": max(int(firm.monthly_budget_usd * 1_000_000) - used * 10_000, 0)}
print("@@SEAT@@" + json.dumps(out))
"""


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def send_answer(done: Any) -> dict[str, Any]:
    """The send's answer: what it printed with ``ok``, or why not (``changed``: select again)."""
    got = answer_of(done)
    if done.returncode == DONE:
        return {**got, "ok": True}
    if done.returncode == CHANGED:
        return {"ok": False, "error": "changed", "why": str(got.get("reason") or "")[:300]}
    if done.returncode == REFUSED:
        return {"ok": False, "error": "send_refused", "why": str(got.get("refused") or "")[:300]}
    if done.returncode == PARTWAY:
        return {"ok": False, "error": "send_retry"}  # a blip twice: the same send next sitting, never a new select
    return {"ok": False, "error": f"send_exit_{done.returncode}"}


class RecordsOps(TakeOps):
    """The records lane's seat ops; mixed into RealSeat, which supplies ``_root``, ``_read_file``,
    ``_payload``, ``_placed``, ``_pull`` and ``layout``."""

    def op_records_envelope(self, job: str) -> dict[str, Any]:
        return self.lane_envelope(RECORDS, job)

    def op_records_take(self, job: str) -> dict[str, Any]:
        return self.lane_take(RECORDS, job)

    def op_records_progress(self, job: str, marker: str, cents: int | None = None) -> dict[str, Any]:
        return self.lane_progress(RECORDS, job, marker, cents)

    def op_records_release(self, job: str) -> dict[str, Any]:
        return self.lane_release(RECORDS, job)

    def op_records_end(self, job: str, code: str, cents: int | None = None) -> dict[str, Any]:
        return self.lane_end(RECORDS, job, code, cents)

    def op_records_listing(self, matter: str) -> dict[str, Any]:
        argv = [self.layout["JOBS_PYTHON"], "-I", "-c", LISTING_SCRIPT, matter, self.layout["RECORDS_INPUTS"]]
        got = self._payload(self._root(argv).stdout)  # type: ignore[attr-defined]
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no listing from the seat")
        return got

    def op_records_limits(self, job: str) -> dict[str, Any]:
        """What the job may spend: the firm's per-job cap, and its month's budget left without this job."""
        argv = [self.layout["JOBS_PYTHON"], "-I", "-c", LIMITS_SCRIPT, self.layout["RECORDS_INPUTS"], job]
        got = self._payload(self._root(argv).stdout)  # type: ignore[attr-defined]
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no limits from the seat")
        return got

    def op_records_pull(self, matter_id: str, ids: list[str], dest: str) -> dict[str, Any]:
        """The files ``ids`` of the matter in ``dest``, each ``<file id><its extension>``, with its sha256, size
        and name in the folder as fetched now. A file not fetched is answered by id and reason; a full disk
        ends ``no_space``."""
        folder = Path(dest)
        folder.mkdir(parents=True, exist_ok=True)
        work = folder.parent / ".pull-delivered"
        shutil.rmtree(work, ignore_errors=True)
        rows = self._pull(matter_id, dest, frozenset(ids))  # type: ignore[attr-defined]
        files, not_read = {}, []
        for row in rows:
            fid = str(row.get("id") or "").lower()
            if row.get("ok") and row.get("path"):
                path = folder / (fid + (Path(shown_name(row)).suffix.lower()[:10] or ".bin"))
                shutil.move(str(row["path"]), path)
                files[fid] = {"sha256": _sha256(path), "size": path.stat().st_size, "path": path.name}
            else:
                not_read.append({"file_id": fid, "name": shown_name(row), "why": why_not_read(row)})
        shutil.rmtree(work, ignore_errors=True)
        if any(f["why"] == "no_space" for f in not_read):
            return {"ok": False, "error": "no_space"}
        return {"ok": True, "files": files, "not_read": not_read}

    def _send(self, job: str, record: dict[str, Any], confirm: str | None, plan: str = "") -> dict[str, Any]:
        path = f"/tmp/workrunner-records-record-{job}.json"
        with self._placed(path, json.dumps(record).encode()) as placed:  # type: ignore[attr-defined]
            if not placed:
                return {"ok": False, "error": "record_not_placed"}
            argv = [self.layout["JOBS_PYTHON"], "-m", SEND_MODULE, job, path, "--by", BY]
            argv += ["--confirm", confirm, "--plan", plan] if confirm else ["--dry-run"]
            done = self._root(argv)  # type: ignore[attr-defined]
            if done.returncode == PARTWAY:
                # A write cut short, or a read that failed for now: the same command, once more.
                done = self._root(argv)  # type: ignore[attr-defined]
        return send_answer(done)

    def op_records_send_dry(self, job: str, record: dict[str, Any]) -> dict[str, Any]:
        """What the seat would send for the record, and its digest: nothing written on the seat."""
        return self._send(job, record, None)

    def op_records_send(self, job: str, record: dict[str, Any], confirm: str, plan: str) -> dict[str, Any]:
        """The send, confirmed with both of the dry run's digests: the record's and the plan's (the cuts, each
        item's outcome, the verdict and the reply's words); a plan that moved since is ``changed``."""
        return self._send(job, record, confirm, plan)
