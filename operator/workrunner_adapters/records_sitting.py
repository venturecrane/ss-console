"""A records request's pieces of a lane sitting (lane_sitting.py ``LaneJob``; its row in sitting_lanes.py).

One waiting records request (the seat's records lane, ``matter-records``: a colleague asked for documents
from one matter's file) is one runner job of the law pack's kind ``matter_documents``
(packs/law_ca/matter_documents/job.py): one run splits the request into its items, two independent runs (a
third only where they differ) name each item's files, and code settles every item. The seat writes and sends
the reply (jobs/records/send_by_workspace.py); nothing here writes a word of it.

- ``before_take``, before anything is taken: the seat's plan read once and kept in the job's home
  (seat_records ``records_plan``: the request's words, its one matter with number and client, the listing,
  the firm's internal-paper marks, the caps). The job's cap is the lower of the kind's and THE FIRM'S OWN
  ``per_job_cap_usd``, within what the month's ``monthly_budget_usd`` has left; a month already spent stops
  the sitting ``cost_limit:monthly_budget``, nothing taken;
- ``lay_out``, once: the plan's listing kept as the kind's ``listing`` read;
- the doorway: the listing; the files a run may open, fetched by the seat's own pull (``pull_files``) and laid
  under their folder and name; their sha256 and pages (``file_facts``), read from the same fetched bytes; the
  kind's one effect, the staged record (ids, hashes and outcome tokens only), kept in the job's home;
- ``deliver``: the staged record sent to the seat writer (``records_send``: dry run, then both its digests
  confirmed), which reads the matter and every file again, reads the pages from the request's own words and
  sends the reply once, to the asker only. A file that changed since the workspace read it (``changed``) is
  held for SMD, nothing sent;
- ``done``: the matter's files, the plan and the staged record leave the workspace.

A request whose words name no open matter (the plan's ``whole``: no matter, one not open) runs no kind: the
take, then the whole-request answer sent by the same writer (``run_records``).

The firm is asked nothing here: a stop the kind declares is held for SMD with the take kept
(``stops_end_failed`` false), as every lane's request; there is no question to the firm in this kind.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner.ports.errors import ReceiverError, WorkDeferred
from workrunner.ports.worker import Worker
from workrunner_adapters.lane_sitting import LaneJob, LaneSitting, run_lane_job
from workrunner_adapters.records_rehearsal import page_count
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_home import write_whole
from workrunner_adapters.seat_records import MARKER_MOST
from workrunner_adapters.sitting_end import read_ending

KIND = "matter_documents"
ENVELOPE = "records-envelope.json"
PLAN = "records-plan.json"
STAGED = "records-staged.json"
INPUTS = Path("inputs")
#: The kind's one effect (packs/law_ca/matter_documents/job.py ``STAGE``).
STAGE = "stage_record"
#: Why a records sitting held for SMD when a file changed between the workspace's read and the seat's send.
CHANGED = "needs_smd:seat_changed"


def kind_of(env: dict[str, Any]) -> str:
    return KIND


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def plan_of(home: Path) -> dict[str, Any]:
    return json.loads((home / PLAN).read_text(encoding="utf-8"))


def read_plan(seat: SeatCall, home: Path, job_id: str) -> str | None:
    """The seat's plan, read once and kept in the job's home (a later sitting never plans again); None when
    kept, else why not (nothing taken)."""
    if (home / PLAN).is_file():
        return None
    got = seat("records_plan", {"job": job_id})
    if not got.get("ok"):
        return read_ending("plan", str(got.get("error") or "refused").removeprefix("plan_"))
    write_whole(home / PLAN, json.dumps(got))
    return None


def before_take(s: LaneSitting, cap_micros: int) -> str | None:
    """The plan kept, and the job's cap: the kind's, the firm's own per-job cap, within the month's budget."""
    why = read_plan(s.seat, s.home, s.job_id)
    if why:
        return why
    plan = plan_of(s.home)
    own = _number(plan.get("per_job_cap_usd"))
    if own is not None and own > 0:
        s.cap_micros = min(s.cap_micros, int(own * 1_000_000))
    budget = _number(plan.get("monthly_budget_usd"))
    if budget is not None:
        used = _number(plan.get("month_cents_used")) or 0.0
        left = int(budget * 1_000_000) - int(used) * 10_000
        if left <= 0:
            return "cost_limit:monthly_budget"  # the month is spent: held and mailed, nothing taken
        s.cap_micros = min(s.cap_micros, left)
    return None


def lay_out(s: LaneSitting) -> str | None:
    """The plan's listing kept as the kind's listing read."""
    plan = plan_of(s.home)
    matter = plan.get("matter") or {}
    if not matter.get("id") or not matter.get("number") or not isinstance(plan.get("index"), list):
        return "plan_no_matter"
    (s.home / INPUTS).mkdir(parents=True, exist_ok=True)
    write_whole(s.home / INPUTS / "listing.json", json.dumps(plan["index"]))
    return None


def inputs_of(s: LaneSitting) -> dict[str, Any]:
    """The request's own words as the seat reads them (its subject and body), its matter and the firm's marks."""
    plan = plan_of(s.home)
    out: dict[str, Any] = {"matter": str(plan["matter"]["number"]), "ask": str(s.env.get("request_text") or "")}
    if s.env.get("subject"):
        out["subject"] = str(s.env["subject"])
    out["internal_words"] = [str(w) for w in plan.get("internal_words") or []]
    out["internal_folders"] = [str(f) for f in plan.get("internal_folders") or []]
    return out


class RecordsDoorway:
    """The matter for the kind, through the seat: its listing, the files a run opens, their facts, and the one
    effect kept (the staged record). Nothing reaches the seat from here but its own read of files."""

    def __init__(self, s: LaneSitting) -> None:
        self.seat, self.home, self.job_id = s.seat, s.home, s.job_id
        plan = plan_of(s.home)
        self.matter, self.matter_id = str(plan["matter"]["number"]), str(plan["matter"]["id"])
        self.rows = {str(r["id"]): dict(r) for r in plan.get("index") or [] if isinstance(r, dict) and r.get("id")}
        self.files = s.home / INPUTS / "files"

    def _ids(self, query: dict[str, Any]) -> list[str]:
        if query.get("matter") != self.matter:
            raise KeyError(f"no matter {query.get('matter')!r} for this job")
        ids = [str(f) for f in query.get("files") or []]
        if any(f not in self.rows for f in ids):
            raise KeyError("a file the matter's listing does not hold")
        return ids

    def _path(self, file_id: str) -> Path:
        kind = str(self.rows[file_id].get("type") or "").strip(".") or "bin"
        return self.files / f"{file_id}.{kind}"

    def _fetched(self, ids: list[str]) -> dict[str, Path]:
        """Each file fetched once by the seat's own pull, kept under its id (the bytes its facts are read from)."""
        need = [f for f in ids if not self._path(f).is_file()]
        if need:
            dest = self.home / INPUTS / "fetch"
            shutil.rmtree(dest, ignore_errors=True)
            dest.mkdir(parents=True)
            names = {f: self._path(f).name for f in need}
            got = self.seat("pull_files", {"matter_id": self.matter_id, "files": names, "dest": str(dest)})
            if got.get("error") == "delivered_file_missing":
                raise KeyError("a listed file is not on the matter now")
            if not got.get("ok"):
                raise WorkDeferred(
                    f"pull_files_{got.get('error') or 'failed'}"
                )  # could not fetch now: not a step's fault
            self.files.mkdir(parents=True, exist_ok=True)
            for name in names.values():
                (dest / name).replace(self.files / name)
            shutil.rmtree(dest, ignore_errors=True)
        return {f: self._path(f) for f in ids}

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "listing" and query.get("matter") == self.matter:
            return {"path": str(self.home / INPUTS / "listing.json")}
        if target == "matter_files":
            ids = self._ids(query)
            folder = self.home / INPUTS / "opened" / hashlib.sha256(json.dumps(ids).encode()).hexdigest()[:12]
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(parents=True)
            for file_id, path in self._fetched(ids).items():
                row = self.rows[file_id]
                placed = folder / str(row.get("folder") or "") / Path(str(row.get("name") or file_id)).name
                if placed.exists():  # two files of one name in one folder: each kept, told apart by id
                    placed = placed.with_name(f"{placed.stem} ({file_id}){placed.suffix}")
                placed.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, placed)
            return {"path": str(folder)}
        if target == "file_facts":
            facts = {}
            for file_id, path in self._fetched(self._ids(query)).items():
                sha = hashlib.sha256(path.read_bytes()).hexdigest()
                facts[file_id] = {"sha256": sha, "page_count": page_count(path)}
            return {"facts": facts}
        raise KeyError(f"no read {target!r} for this job")

    def _held(self) -> dict[str, Any] | None:
        path = self.home / STAGED
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def perform(self, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
        if verb != STAGE or str(payload.get("matter") or "") != self.matter:
            raise ReceiverError(f"a records request stages only its own matter's record ({verb})")
        write_whole(self.home / STAGED, json.dumps({"idem_key": idem_key, "record": payload}))
        return {"staged": STAGED}

    def lookup(self, idem_key: str) -> dict[str, Any] | None:
        held = self._held()
        return {"staged": STAGED} if held is not None and held.get("idem_key") == idem_key else None

    def read_back(self, idem_key: str, receipt: dict[str, Any]) -> dict[str, Any]:
        held = self._held()
        if held is None or held.get("idem_key") != idem_key:
            raise ReceiverError("the staged record is not held")
        return dict(held["record"])


def doorway(s: LaneSitting) -> RecordsDoorway:
    return RecordsDoorway(s)


def send(s: LaneSitting, record: dict[str, Any]) -> str:
    """The record sent to the seat writer once: dry run, then both its digests confirmed; a lost answer is asked
    again with the same digests, which the seat finds already sent."""
    ask = {"job": s.job_id, "record": {**record, "job": s.job_id, "cents": s.cents()}}
    dry = s.seat("records_send", {**ask, "confirm": None})
    if dry.get("error") == "already_delivered":
        return _delivered(s)
    if dry.get("error") == "changed":
        return CHANGED
    if not dry.get("ok") or not dry.get("digest"):
        return f"deliver_{dry.get('error') or 'no_digest'}"
    confirm = {**ask, "confirm": dry["digest"], "plan": dry.get("plan")}
    live = s.seat("records_send", confirm)
    if not live.get("ok") and live.get("error") != "changed":
        live = s.seat("records_send", confirm)
    if live.get("error") == "changed":
        return CHANGED
    return _delivered(s) if live.get("ok") else f"deliver_{live.get('error')}"


def deliver(s: LaneSitting) -> str:
    """The staged record sent by the seat writer."""
    held = RecordsDoorway(s)._held()
    return send(s, dict(held["record"])) if held is not None else "nothing_staged"


def _delivered(s: LaneSitting) -> str:
    write_whole(s.home / "delivered.json", json.dumps({"job": s.job_id, "at": time.time()}))
    return "delivered"


def done(s: LaneSitting) -> None:
    """The matter's files, the plan and the staged record leave the workspace."""
    shutil.rmtree(s.home / INPUTS, ignore_errors=True)
    (s.home / PLAN).unlink(missing_ok=True)
    (s.home / STAGED).unlink(missing_ok=True)


#: The records request's pieces of the shared driver; ``run_records`` is its row's driver.
PIECES = LaneJob(
    lane="records",
    envelope_op="records_envelope",
    envelope_file=ENVELOPE,
    kind_of=kind_of,
    marker_most=MARKER_MOST,
    before_take=before_take,
    lay_out=lay_out,
    inputs_of=inputs_of,
    doorway=doorway,
    deliver=deliver,
    done=done,
)


def run_records(
    job_id: str,
    *,
    home: Path,
    seat: SeatCall,
    make_worker: Callable[[], Worker],
    cap_usd: float,
    envelope: dict[str, Any] | None = None,
) -> str:
    """One sitting of one records request: a request whose words name no open matter is answered whole by the
    seat writer, no kind run; every other one runs the shared driver with the pieces above."""
    home.mkdir(parents=True, exist_ok=True)
    if envelope is not None and not PIECES.kept(home):
        write_whole(home / ENVELOPE, json.dumps(envelope))
    why = read_plan(seat, home, job_id)
    if why:
        return why
    plan = plan_of(home)
    if not plan.get("whole"):
        return run_lane_job(PIECES, job_id, home=home, seat=seat, make_worker=make_worker, cap_usd=cap_usd)
    env = json.loads((home / ENVELOPE).read_text(encoding="utf-8"))
    s = LaneSitting(PIECES, job_id, home, seat, env, {})
    taken = seat("records_take", {"job": job_id})
    if not taken.get("ok"):
        return f"take_{taken.get('error')}"
    number = (plan.get("matter") or {}).get("number")
    record = {"matter": str(number) if number else None, "whole": str(plan["whole"]), "items": [], "attach": []}
    end = send(s, record)
    if end == "delivered":
        done(s)
    return end


#: The records lane's row (sitting_lanes.py): its own driver over the shared one.
LANE = LaneJob(lane="records", envelope_op="records_envelope", envelope_file=ENVELOPE, driver=run_records)


__all__ = [
    "CHANGED",
    "ENVELOPE",
    "KIND",
    "LANE",
    "PIECES",
    "PLAN",
    "STAGE",
    "STAGED",
    "RecordsDoorway",
    "before_take",
    "deliver",
    "done",
    "doorway",
    "inputs_of",
    "kind_of",
    "lay_out",
    "plan_of",
    "read_plan",
    "run_records",
    "send",
]
