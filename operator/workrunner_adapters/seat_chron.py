"""The calls a medical chronology's seat driver makes to the firm's seat (mixed into seat_calls ``RealSeat``).

- ``chron_envelope``: the chronology's queued envelope, root (``cat`` of
  ``<JOBS_QUEUE>/<job>.json``, written by the broker, workspace_broker/
  medchron_ledger.py: the matter, the units with each client's name and birth
  date, the requester and the request's message id, an update's block).
- ``chron_facts``: one read-only program on the seat, root, in the jobs venv,
  with the daemon's broker socket: the firm's per-job cap and month budget
  (``jobs.medchron.config``, the job's own ``cap_usd`` when lower), the month's
  cents spent and the cycle's pages left without this job (the broker's
  ``medchron_allowance``), the files every
  delivered chronology on the matter covers (``medchron_job_status`` by matter),
  the firm's delivery names, and the request's own words from the seat's request
  index. Every figure is read again at every sitting, never carried.
- ``client_names``: each client contact of the matter, its name and the other
  names its card holds (a maiden, married or also-known-as name), read through
  the Smokeball connector on the seat, read only.
- ``matter_listing``: the matter's live files (id, name, ext, size), read only,
  through the jobs runner's ssh seat: the disk floor and finding the delivered
  chronology by the firm's own file name.
- ``chron_take``, ``chron_progress``, ``chron_hold_allowance``, ``chron_release``,
  ``chron_end``, ``chron_approved``: ``python -m jobs.medchron.workspace_job
  <verb> <job> ... --by workrunner`` (runners/jobs/jobs/medchron/workspace_job.py):
  the job taken (the row RUNNING with a ``workrunner`` reason), its stage note
  (the same text as the sitting's ``continue:`` marker), its wait for SMD's
  approval of pages past the allowance (still running; the ops machine sends
  the one email), given back to wait, ended failed with a reason code (a true
  could-not only), and the pages SMD approved (an integer). Each exits 0 done,
  4 already so, 2 refused, or 3 failed partway (sent once more). Every line is
  built in one function (``chron_argv``).
- ``chron_deliver``: ``python -m jobs.medchron.deliver_by_smd <job> <record> --by
  workrunner --notify [--update]``, dry run then ``--confirm <digest>``, root
  (runners/jobs/jobs/medchron/deliver_by_smd.py): the covered set, the pages
  read per file and the run's cost, once; a repeat of the digest records nothing.
"""

from __future__ import annotations

import json
import re
import subprocess
from typing import Any

from workrunner_adapters.seat_errors import SeatUnreachable

#: Run on the seat in the jobs venv (``JOBS_PYTHON``), root, read only. Prints one JSON document after
#: the sentinel. The broker refuses nothing read here to root.
FACTS_SCRIPT = """
import json, sqlite3, sys
from pathlib import Path
job, matter_id, ref, run_dir, socket, requests_db, queue_cap = sys.argv[1:8]
out = {"ok": True}
from jobs.broker_client import BrokerClient
from jobs.medchron import config
cfg = config.load(None)
cap = float(cfg.per_job_cap_usd)
if queue_cap:
    cap = min(cap, float(queue_cap))
b = BrokerClient(socket)
state = b.allowance(exclude_job_id=job)
out["limits"] = {
    "cap_usd": cap,
    "monthly_budget_usd": float(cfg.monthly_budget_usd),
    "month_cents_used": int(state.get("cents_used") or 0),
    "pages_left": int(state.get("remaining") or 0),
    "authored": bool(state.get("authored")),
}
cov = (b._request({"action": "medchron_job_status", "matter_id": matter_id}).get("matter") or {})
out["covered"] = sorted(str(x) for x in cov.get("covered_document_ids") or [])
out["names"] = {
    "folder": str(cfg.get("delivery", "folder_template") or "MEDICAL CHRONOLOGY - {CLIENT} {MM-DD-YY}"),
    "chronology": str(cfg.get("delivery", "chronology_name_template") or "{CLIENT} - Medical Chronology {MM-DD-YY}.docx"),
}
text = ""
if ref:
    try:
        c = sqlite3.connect("file:" + requests_db + "?mode=ro", uri=True, timeout=5.0)
        row = c.execute(
            "SELECT request_text FROM requests WHERE internet_message_id = ? AND internet_message_id != '' "
            "ORDER BY received_at DESC LIMIT 1", (ref,)).fetchone()
        text = str(row[0] or "") if row else ""
    except sqlite3.Error:
        text = ""
out["request_text"] = text
print("@@SEAT@@" + json.dumps(out))
"""

#: The chronology's ops that only read the seat: asked again on a dropped connection (seat_calls ``READS``).
CHRON_READS = frozenset(
    {"chron_envelope", "chron_facts", "matter_listing", "chron_approved", "chron_approval_file", "client_names"}
)
#: The matter's clients' other names, read only through the Smokeball connector on the seat: each client
#: contact's ``person.previousNames`` (the contact card's Other Names, split at , ; / and line ends) and its
#: name at birth (``birthFirstName``/``birthLastName``) where that differs, and its birth date
#: (``person.birthDate``, as connectors/smokeball/smokeball_connector/matter_resolution.py ``_birth_date`` reads it).
CLIENT_NAMES_SCRIPT = r"""
import json, re, sys
from smokeball_connector.client import build_client_from_env
c = build_client_from_env()
m = c.get("/matters/" + sys.argv[1]) or {}
out = []
for cid in [x for x in (m.get("clientIds") or []) if isinstance(x, str) and x]:
    rec = c.get("/contacts/" + cid) or {}
    p = rec.get("person") if isinstance(rec.get("person"), dict) else {}
    name = " ".join(str(x).strip() for x in (p.get("firstName"), p.get("lastName")) if x and str(x).strip())
    others = [x.strip() for x in re.split(r"[;,/\n]+", str(p.get("previousNames") or "")) if x.strip()]
    if p.get("birthLastName"):
        birth = " ".join(str(x).strip() for x in (p.get("birthFirstName") or p.get("firstName"), p.get("birthLastName")) if x)
        if birth and birth.casefold() != name.casefold() and birth not in others:
            others.append(birth)
    born = str(p.get("birthDate") or "")[:10]
    born = born if re.fullmatch(r"\d{4}-\d{2}-\d{2}", born) else ""
    out.append({"name": name, "birth_date": born, "other_names": others})
print("@@SEAT@@" + json.dumps({"ok": True, "clients": out}))
"""


#: The seat's commands for a job the workspace holds (runners/jobs/jobs/medchron/workspace_job.py).
CHRON_VERBS = ("take", "progress", "hold-allowance", "release", "end", "approved")
#: Who every line names (``--by``): the work runner, the same on every command.
BY = "workrunner"
#: Exit codes: 0 done, 4 already so (nothing written), 2 refused (nothing written), 3 failed partway (the same
#: command again finishes it).
DONE, REFUSED, PARTWAY, ALREADY = 0, 2, 3, 4
#: A progress marker as the seat keeps it (workspace_job.py ``MARKER``).
MARKER = re.compile(r"\A[a-z][a-z0-9_]{0,59}\Z")


def chron_argv(layout: dict[str, str], verb: str, job: str, *args: str) -> list[str]:
    """THE ONE PLACE the seat's command lines for a chronology the workspace holds are written, root, in the
    jobs venv: ``take``, ``progress <marker>``, ``hold-allowance <pages> <left> <over>``, ``release``,
    ``end could-not <reason_code>``, and ``approved`` (the pages SMD approved past the allowance, an integer),
    each ``--by workrunner``."""
    if verb not in CHRON_VERBS:
        raise ValueError(f"not a chronology verb: {verb}")
    return [layout["JOBS_PYTHON"], "-m", "jobs.medchron.workspace_job", verb, job, *args, "--by", BY]


def cents_args(cents: int | None) -> list[str]:
    """``--cents N``: the job's recorded cost so far, on a progress note or a could-not (optional)."""
    return [] if cents is None else ["--cents", str(max(int(cents), 0))]


def answer_of(done: subprocess.CompletedProcess[bytes]) -> dict[str, Any]:
    """The one JSON line a command printed, or {}."""
    for line in reversed(done.stdout.decode("utf-8", "replace").splitlines()):
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return {}


class ChronOps:
    """The chronology's seat ops; mixed into RealSeat, which supplies ``_root``, ``_read_file``,
    ``_payload``, ``_placed``, ``_ssh_seat``, ``layout`` and ``slug``."""

    layout: dict[str, str]
    slug: str

    def op_chron_envelope(self, job: str) -> dict[str, Any]:
        data = self._read_file(f"{self.layout['JOBS_QUEUE']}/{job}.json")  # type: ignore[attr-defined]
        if data is None:
            # A job already run keeps its envelope in its job dir until that is wiped (a dry sitting's case).
            data = self._read_file(f"{self.layout['JOBS_RUN']}/jobs/{job}/envelope.json")  # type: ignore[attr-defined]
        if data is None:
            return {"ok": False, "error": "not_queued"}
        return {"ok": True, "job": json.loads(data)}

    def op_chron_facts(
        self, job: str, matter_id: str, request_ref: str = "", cap_usd: float | None = None
    ) -> dict[str, Any]:
        from jobs import daemon  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

        argv = [
            "env", f"{daemon.SOCKET_ENV}={self.layout['BROKER_SOCKET']}", f"{daemon.RUN_DIR_ENV}={self.layout['JOBS_RUN']}",
            self.layout["JOBS_PYTHON"], "-I", "-c", FACTS_SCRIPT, job, matter_id, request_ref,
            self.layout["JOBS_RUN"], self.layout["BROKER_SOCKET"], self.layout["REQUESTS_DB"],
            "" if cap_usd is None else str(float(cap_usd)),
        ]  # fmt: skip
        got = self._payload(self._root(argv).stdout)  # type: ignore[attr-defined]
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no facts from the seat")
        return got

    def op_matter_listing(self, matter_id: str) -> dict[str, Any]:
        rows = [f for f in self._ssh_seat().list_files(matter_id) if not f.get("deleted")]  # type: ignore[attr-defined]
        keep = ("id", "name", "ext", "size", "folderId", "updated")
        return {"ok": True, "files": [{k: r.get(k) for k in keep} for r in rows]}

    def _chron(self, verb: str, job: str, *args: str) -> dict[str, Any]:
        argv = chron_argv(self.layout, verb, job, *args)
        done = self._root(argv)  # type: ignore[attr-defined]
        if done.returncode == PARTWAY:
            done = self._root(argv)  # type: ignore[attr-defined] - the same command finishes a write cut short
        got = answer_of(done)
        if done.returncode in (DONE, ALREADY):
            return {**got, "ok": True}
        why = "refused" if done.returncode == REFUSED else f"exit_{done.returncode}"
        return {"ok": False, "error": f"{verb.replace('-', '_')}_{why}"}

    def op_chron_take(self, job: str) -> dict[str, Any]:
        return self._chron("take", job)

    def op_chron_progress(self, job: str, marker: str, cents: int | None = None) -> dict[str, Any]:
        """The stage note, with the job's recorded cost so far (the month budget sees a running job)."""
        if not MARKER.match(marker):
            return {"ok": False, "error": "progress_not_a_marker"}  # never sent: the seat would refuse it
        return self._chron("progress", job, marker, *cents_args(cents))

    def op_chron_release(self, job: str) -> dict[str, Any]:
        return self._chron("release", job)

    def op_chron_end(self, job: str, code: str, cents: int | None = None) -> dict[str, Any]:
        return self._chron("end", job, "could-not", code, *cents_args(cents))

    def op_chron_hold_allowance(self, job: str, pages: int, left: int, over: int) -> dict[str, Any]:
        return self._chron("hold-allowance", job, str(int(pages)), str(int(left)), str(int(over)))

    def op_client_names(self, matter_id: str) -> dict[str, Any]:
        """Each client of the matter: its name and the other names its contact card holds."""
        got = self._connector(CLIENT_NAMES_SCRIPT, matter_id)  # type: ignore[attr-defined]
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no client names from the seat")
        return got

    def op_chron_approval_file(self, job: str) -> dict[str, Any]:
        """The pages SMD approved for the job, from the approval file itself (``allowance-approval.json`` in
        its job dir, jobs/medchron/allowance.py ``approved_pages``): read only, on a seat of any release.
        A dry sitting's fallback when the seat has no ``workspace_job approved`` yet."""
        data = self._read_file(f"{self.layout['JOBS_RUN']}/jobs/{job}/allowance-approval.json")  # type: ignore[attr-defined]
        try:
            rows = (json.loads(data) or {}).get("approvals") if data else []
        except ValueError:
            rows = []
        pages = [r.get("pages") for r in rows or [] if isinstance(r, dict)]
        return {
            "ok": True,
            "approved_pages": sum(p for p in pages if isinstance(p, int) and not isinstance(p, bool) and p > 0),
        }

    def op_chron_approved(self, job: str) -> dict[str, Any]:
        """The pages SMD approved past the allowance for the job: the one integer the seat prints."""
        done = self._root(chron_argv(self.layout, "approved", job))  # type: ignore[attr-defined]
        lines = done.stdout.decode("utf-8", "replace").strip().splitlines()
        if done.returncode != DONE or not lines or not lines[-1].strip().isdigit():
            raise SeatUnreachable("no approval answer from the seat")
        return {"ok": True, "approved_pages": int(lines[-1].strip())}

    def op_chron_deliver(self, job: str, record: dict[str, Any], update: bool, confirm: str | None) -> dict[str, Any]:
        path = f"/tmp/workrunner-chron-record-{job}.json"
        with self._placed(path, json.dumps(record).encode()) as placed:  # type: ignore[attr-defined]
            if not placed:
                return {"ok": False, "error": "record_not_placed"}
            argv = [self.layout["JOBS_PYTHON"], "-m", "jobs.medchron.deliver_by_smd", job, path]
            argv += ["--by", "workrunner", "--notify", *(["--update"] if update else [])]
            done = self._root(argv + (["--confirm", confirm] if confirm else ["--dry-run"]))  # type: ignore[attr-defined]
        return delivered_answer(done)


def delivered_answer(done: subprocess.CompletedProcess[bytes]) -> dict[str, Any]:
    """The recorder's answer: its digest on a dry run, ``ok`` on a confirm, ``already_delivered`` when the
    record is already the job's (exit 0 with "Nothing was written", or a refusal saying so)."""
    out = done.stdout.decode("utf-8", "replace")
    if done.returncode != 0 and b"over_allowance_unapproved" in done.stdout + done.stderr:
        return {"ok": False, "error": "over_allowance_unapproved"}  # the allowance wait, never a hard failure
    if done.returncode != 0:
        already = b"already delivered" in done.stderr or b"already recorded" in done.stderr
        return {"ok": already, "error": "already_delivered" if already else f"deliver_exit_{done.returncode}"}
    if "Nothing was written: job" in out and "already recorded" in out:
        return {"ok": True, "error": "already_delivered"}
    try:
        plan = json.loads(out.split("\nEMAIL:")[0].split("\nNothing was written")[0])
    except ValueError:
        plan = {}
    return {"ok": True, "digest": plan.get("digest")}
