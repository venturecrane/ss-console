"""The calls a medical chronology's seat driver makes to the firm's seat (mixed into seat_calls ``RealSeat``).

- ``chron_envelope``: the chronology's queued envelope, root (``cat`` of
  ``<TASKS_QUEUE>/<task>.json``, written by the broker, workspace_broker/
  medchron_ledger.py: the matter, the units with each client's name and birth
  date, the requester and the request's message id, an update's block).
- ``chron_facts``: one read-only program on the seat, root, in the tasks venv,
  with the daemon's broker socket: the firm's per-task cap and month budget
  (``tasks.medchron.config``, the task's own ``cap_usd`` when lower) and its
  ``chronology.treatment_gap_days`` (None when unset), its provider alias table and status suffix (the
  exhibits group a provider's names by them, records_contract/providers.py), the month's
  cents spent and the cycle's pages left without this task (the broker's
  ``medchron_allowance``), the files every
  delivered chronology on the matter covers (``medchron_task_status`` by matter),
  the firm's delivery names, and the request's own words from the seat's request
  index. Every figure is read again at every sitting, never carried.
- ``client_names``: each client contact of the matter, its name and the other
  names its card holds (a maiden, married or also-known-as name), read through
  the Smokeball connector on the seat, read only.
- ``matter_listing``: the matter's live files (id, name, ext, size), read only,
  through the task runner's ssh seat: the disk floor and finding the delivered
  chronology by the firm's own file name.
- ``chron_take``, ``chron_progress``, ``chron_hold_allowance``, ``chron_release``,
  ``chron_end``, ``chron_approved``: ``python -m tasks.medchron.workspace_task
  <verb> <task> ... --by workrunner`` (runners/tasks/tasks/medchron/workspace_task.py):
  the task taken (the row RUNNING with a ``workrunner`` reason), its stage note
  (the same text as the sitting's ``continue:`` marker), its wait for SMD's
  approval of pages past the allowance (still running; the ops machine sends
  the one email), given back to wait, ended failed with a reason code (a true
  could-not only), and the pages SMD approved (an integer). Each exits 0 done,
  4 already so, 2 refused, or 3 failed partway (sent once more). Every line is
  built in one function (``chron_argv``).
- ``chron_deliver``: ``python -m tasks.medchron.deliver_by_smd <task> <record> --by
  workrunner --notify [--update]``, dry run then ``--confirm <digest>``, root
  (runners/tasks/tasks/medchron/deliver_by_smd.py): the covered set, the pages
  read per file and the run's cost, once; a repeat of the digest records nothing.
"""

from __future__ import annotations

import json
import re
import subprocess
from typing import Any

from document_deliverables.support.seat_errors import SeatUnreachable
from document_deliverables.support.seat_take import BY as BY
from document_deliverables.support.seat_take import DONE, TAKE_VERBS, WorkKind, TakeOps, confirmed_answer, take_argv
from document_deliverables.support.seat_take import answer_of as answer_of
from document_deliverables.support.seat_take import cents_args as cents_args

#: Run on the seat in the tasks venv (``TASKS_PYTHON``), root, read only. Prints one JSON document after
#: the sentinel. The broker refuses nothing read here to root.
FACTS_SCRIPT = """
import json, sqlite3, sys
from pathlib import Path
task, matter_id, ref, run_dir, socket, requests_db, queue_cap = sys.argv[1:8]
out = {"ok": True}
from tasks.broker_client import BrokerClient
from tasks.medchron import config
cfg = config.load(None)
cap = float(getattr(cfg, "per_task_cap_usd", None) or cfg.per_job_cap_usd)  # today's name, or the release before's
if queue_cap:
    cap = min(cap, float(queue_cap))
b = BrokerClient(socket)
state = b.allowance(task)
out["limits"] = {
    "cap_usd": cap,
    "monthly_budget_usd": float(cfg.monthly_budget_usd),
    "month_cents_used": int(state.get("cents_used") or 0),
    "pages_left": int(state.get("remaining") or 0),
    "authored": bool(state.get("authored")),
    "overage": str(state.get("overage") or ""),
}
out["levers"] = {"batch_stages": [str(s) for s in (cfg.get("levers", "batch_stages") or [])],
                 "chron_route": str(cfg.get("levers", "chron_route") or "direct")}
gap = cfg.get("chronology", "treatment_gap_days")
out["limits"]["treatment_gap_days"] = gap if isinstance(gap, int) and not isinstance(gap, bool) else None
aliases = cfg.get("providers", "aliases") or []
out["providers"] = {
    "aliases": [{"match": str(a["match"]), "label": str(a["label"])} for a in aliases if isinstance(a, dict) and a.get("match") and a.get("label")],
    "status_suffix_regex": str(cfg.get("folders", "status_suffix_regex") or ""),
}
cov = (b._request({"action": "medchron_task_status", "matter_id": matter_id}).get("matter") or {})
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
#: (``person.birthDate``, as connectors/smokeball/smokeball_connector/matter_resolution.py ``_birth_date`` reads it);
#: ``surname`` is the card's own last name (``person.lastName``), a chronology unit's surname as the card gives it.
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
    out.append({"name": name, "surname": str(p.get("lastName") or "").strip(), "birth_date": born, "other_names": others})
print("@@SEAT@@" + json.dumps({"ok": True, "clients": out}))
"""


#: The chronology kind's take (runners/tasks/tasks/medchron/workspace_task.py): every kind's verbs, its wait for
#: SMD's approval of pages past the allowance, the pages approved, and the approval the firm's standing
#: setting writes (``limits.mode: proceed``).
CHRON_VERBS = (*TAKE_VERBS, "hold-allowance", "approved", "approve-standing")
#: A progress marker as the seat keeps it (workspace_task.py ``MARKER``).
MARKER = re.compile(r"\A[a-z][a-z0-9_]{0,59}\Z")
CHRON = WorkKind(
    module="tasks.medchron.workspace_task",
    verbs=CHRON_VERBS,
    marker=MARKER,
    queue="TASKS_QUEUE",
    task_dir="{TASKS_RUN}/tasks/{task}/envelope.json",
)


def chron_argv(layout: dict[str, str], verb: str, task: str, *args: str) -> list[str]:
    """The chronology's command lines (seat_take ``take_argv``): ``take``, ``progress <marker>``,
    ``hold-allowance <pages> <left> <over>``, ``release``, ``end could-not <reason_code>``, and ``approved``
    (the pages SMD approved past the allowance, an integer), each ``--by workrunner``."""
    return take_argv(layout, CHRON, verb, task, *args)


class ChronOps(TakeOps):
    """The chronology's seat ops; mixed into RealSeat, which supplies ``_root``, ``_read_file``,
    ``_payload``, ``_placed``, ``_ssh_seat``, ``layout`` and ``slug``."""

    layout: dict[str, str]
    slug: str

    def op_chron_envelope(self, task: str) -> dict[str, Any]:
        return self.work_kind_envelope(CHRON, task)

    def op_chron_facts(
        self, task: str, matter_id: str, request_ref: str = "", cap_usd: float | None = None
    ) -> dict[str, Any]:
        from tasks.seat_env import RUN_DIR_ENV, SOCKET_ENV  # pyright: ignore[reportMissingImports] - the task runner

        argv = [
            "env", f"{SOCKET_ENV}={self.layout['BROKER_SOCKET']}", f"{RUN_DIR_ENV}={self.layout['TASKS_RUN']}",
            self.layout["TASKS_PYTHON"], "-I", "-c", FACTS_SCRIPT, task, matter_id, request_ref,
            self.layout["TASKS_RUN"], self.layout["BROKER_SOCKET"], self.layout["REQUESTS_DB"],
            "" if cap_usd is None else str(float(cap_usd)),
        ]  # fmt: skip
        got = self._payload(self._root(argv).stdout)  # type: ignore[attr-defined]
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no facts from the seat")
        return got

    def op_chron_take(self, task: str) -> dict[str, Any]:
        return self.work_kind_take(CHRON, task)

    def op_chron_progress(self, task: str, marker: str, cents: int | None = None) -> dict[str, Any]:
        return self.work_kind_progress(CHRON, task, marker, cents)

    def op_chron_release(self, task: str) -> dict[str, Any]:
        return self.work_kind_release(CHRON, task)

    def op_chron_end(self, task: str, code: str, cents: int | None = None) -> dict[str, Any]:
        return self.work_kind_end(CHRON, task, code, cents)

    def op_chron_hold_allowance(self, task: str, pages: int, left: int, over: int) -> dict[str, Any]:
        return self.work_kind_call(CHRON, "hold-allowance", task, str(int(pages)), str(int(left)), str(int(over)))

    def op_chron_approve_standing(self, task: str, need: int, pages: int, left: int) -> dict[str, Any]:
        """The firm's standing setting approves the task's pages past the allowance: refused on a seat
        without it, already so when the approvals on file cover ``need``."""
        return self.work_kind_call(CHRON, "approve-standing", task, str(int(need)), str(int(pages)), str(int(left)))

    def op_client_names(self, matter_id: str) -> dict[str, Any]:
        """Each client of the matter: its name and the other names its contact card holds."""
        got = self._connector(CLIENT_NAMES_SCRIPT, matter_id)  # type: ignore[attr-defined]
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no client names from the seat")
        return got

    def op_chron_approval_file(self, task: str) -> dict[str, Any]:
        """The pages SMD approved for the task, from the approval file itself (``allowance-approval.json`` in
        its task dir, tasks/medchron/allowance.py ``approved_pages``): read only, on a seat of any release.
        A dry sitting's fallback when the seat has no ``workspace_task approved`` yet."""
        data = self._read_task_file(f"{self.layout['TASKS_RUN']}/tasks/{task}/allowance-approval.json")
        try:
            rows = (json.loads(data) or {}).get("approvals") if data else []
        except ValueError:
            rows = []
        pages = [r.get("pages") for r in rows or [] if isinstance(r, dict)]
        return {
            "ok": True,
            "approved_pages": sum(p for p in pages if isinstance(p, int) and not isinstance(p, bool) and p > 0),
        }

    def op_chron_approved(self, task: str) -> dict[str, Any]:
        """The pages SMD approved past the allowance for the task: the one integer the seat prints."""
        done = self._root(chron_argv(self.layout, "approved", task))  # type: ignore[attr-defined]
        lines = done.stdout.decode("utf-8", "replace").strip().splitlines()
        if done.returncode != DONE or not lines or not lines[-1].strip().isdigit():
            raise SeatUnreachable("no approval answer from the seat")
        return {"ok": True, "approved_pages": int(lines[-1].strip())}

    def op_chron_deliver(self, task: str, record: dict[str, Any], update: bool, confirm: str | None) -> dict[str, Any]:
        path = f"/tmp/workrunner-chron-record-{task}.json"
        with self._placed(path, json.dumps(record).encode()) as placed:  # type: ignore[attr-defined]
            if not placed:
                return {"ok": False, "error": "record_not_placed"}
            argv = [self.layout["TASKS_PYTHON"], "-m", "tasks.medchron.deliver_by_smd", task, path]
            argv += ["--by", "workrunner", "--notify", *(["--update"] if update else [])]
            done = self._root(argv + (["--confirm", confirm] if confirm else ["--dry-run"]))  # type: ignore[attr-defined]
        return delivered_answer(done)


def delivered_answer(done: subprocess.CompletedProcess[bytes]) -> dict[str, Any]:
    """The seat's answer to a delivery record: its digest on a dry run, ``ok`` on a confirm, ``already_delivered``
    when the record is already the task's (seat_take ``confirmed_answer``)."""
    if done.returncode != 0 and b"over_allowance_unapproved" in done.stdout + done.stderr:
        return {"ok": False, "error": "over_allowance_unapproved"}  # the allowance wait, never a hard failure
    shared = confirmed_answer(done, ("already delivered", "already recorded"))
    if shared is not None:
        return shared
    out = done.stdout.decode("utf-8", "replace")
    try:
        plan = json.loads(out.split("\nEMAIL:")[0].split("\nNothing was written")[0])
    except ValueError:
        plan = {}
    return {"ok": True, "digest": plan.get("digest")}
