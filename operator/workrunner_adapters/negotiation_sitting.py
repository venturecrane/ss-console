"""The negotiation watch's pieces of a lane sitting (lane_sitting.py ``LaneJob``, row in sitting_lanes.py).

One slot is one runner job of the kind ``negotiation_offers`` (packs/law_ca/negotiation/job.py):

- ``before_take``: the job's cap, the lower of the kind's and the envelope's own (the firm's per-job cap);
- ``lay_out``, once: the seat's plan read (seat_negotiation ``negotiation_plan``) and kept in the job's home
  (``negotiation-plan.json``, so a later sitting of the same slot never re-plans), and each planned
  document split into its messages and numbered by the seat's own code (jobs/negotiation/messages.py, the
  one place this lane imports the jobs runner), as the seat will number them when it decides: the
  doorway's ``documents`` read. A document the seat could not read (``unreadable``) is not laid out: it
  goes back to the writer as failed, with its code;
- the doorway answers ``model_route`` (each read one direct model call where the workspace can make one,
  lane_sitting ``LaneJob.direct``) and keeps the kind's one effect, the staged record (``negotiation-staged.json``): per document
  its file id, the sha256 read and the three reads' namings. Nothing is decided here;
- ``deliver``: the staged record sent to the seat writer (``negotiation_enter``: dry run, then both its
  digests confirmed) with the plan's ``seen``, the slot's cost and every planned document the seat could
  not read as failed; the writer fetches each document again, checks its sha256, decides by
  jobs/negotiation/decide.py and enters and emails from the confirmed plan. Always sent, an empty slot
  included: the seat moves its cursor past what the slot read only on a delivery;
- ``done``: the laid-out inputs, the plan and the staged record removed.

A stop the kind declares ends the seat row failed (``stops_end_failed``): a scheduled slot, the next one
reads the same documents again.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from workrunner.ports.errors import ReceiverError
from workrunner_adapters import sitting
from workrunner_adapters.lane_sitting import LaneSitting
from workrunner_adapters.seat_home import write_whole
from workrunner_adapters.sitting_end import read_ending

KIND = "negotiation_offers"
ENVELOPE = "negotiation-envelope.json"
PLAN = "negotiation-plan.json"
STAGED = "negotiation-staged.json"
DOCUMENTS = Path("inputs") / "documents"
#: The kind's one effect (packs/law_ca/negotiation/job.py ``STAGE``).
STAGE = "stage_record"


def kind_of(env: dict[str, Any]) -> str:
    return KIND


def before_take(s: LaneSitting, cap_micros: int) -> str | None:
    """The job's cap: the lower of the kind's (as the driver set it) and the firm's own per-job cap."""
    own = s.env.get("per_job_cap_usd")
    if isinstance(own, (int, float)) and not isinstance(own, bool) and own > 0:
        s.cap_micros = min(s.cap_micros, int(own * 1_000_000))
    return None


def plaintiffs_of(plan: dict[str, Any]) -> dict[str, list[str]]:
    """Each matter's plaintiffs' names as the readers are shown them, for a matter with more than one
    plaintiff tab only: there each read names whose an event is, and the seat enters it only when that name
    matches exactly one plaintiff's tab (else it surfaces it); a matter with one tab needs no answer."""
    out: dict[str, list[str]] = {}
    for m in plan.get("matters") or []:
        tabs = [t for t in m.get("tabs") or [] if isinstance(t, dict)]
        if len(tabs) > 1:
            out[str(m.get("matter_id"))] = [str(t.get("name") or "") for t in tabs]
    return out


def split(document: dict[str, Any], plaintiffs: list[str] | None = None) -> dict[str, Any]:
    """One planned document as the readers get it: its messages split and numbered by the seat's code, and
    its matter's plaintiffs when it has more than one."""
    from jobs.negotiation import messages  # pyright: ignore[reportMissingImports] - the jobs runner

    ms = messages.split(str(document.get("text") or ""), str(document.get("ext") or ""))
    return {
        "file_id": str(document["file_id"]),
        "name": str(document.get("name") or ""),
        "matter": str(document.get("matter_id") or ""),
        "sha256": str(document.get("sha256") or ""),
        "messages": len(ms),
        "plaintiffs": plaintiffs or [],
        "text": messages.render(ms),
    }


def about_of(plan: dict[str, Any]) -> dict[str, Any]:
    """What the seat knows of the firm and of each matter in the plan, for the readers to judge by: who the
    firm is, and, for each matter with a document in the run, its clients (its plaintiffs' tabs), other
    parties, claim numbers, dates of loss and the same client's other matters."""
    read = {str(d.get("matter_id")) for d in plan.get("documents") or [] if not d.get("unreadable")}
    matters = {
        str(m.get("matter_id")): {
            "number": m.get("number") or "",
            "title": m.get("title") or "",
            "clients": [str(t["name"]) for t in m.get("tabs") or [] if isinstance(t, dict) and t.get("name")],
            **(m.get("known") or {}),
        }
        for m in plan.get("matters") or []
        if str(m.get("matter_id")) in read
    }
    return {"firm": plan.get("firm") or {}, "matters": matters}


def laid_out(plan: dict[str, Any]) -> dict[str, Any]:
    """The readers' documents from the seat's plan and, when the seat names the instructions it decides on
    (``asks``), those and what it knows of each matter (packs/law_ca/negotiation/job.py ``documents_step``)."""
    joint = plaintiffs_of(plan)
    documents = [
        split(d, joint.get(str(d.get("matter_id")))) for d in plan.get("documents") or [] if not d.get("unreadable")
    ]
    judged = {"asks": str(plan["asks"]), "about": about_of(plan)} if plan.get("asks") else {}
    return {**judged, "documents": documents}


def lay_out(s: LaneSitting) -> str | None:
    """The plan read once and kept, and the readers' documents written from it."""
    kept = s.home / PLAN
    if not kept.is_file():
        got = s.seat("negotiation_plan", {"job": s.job_id})
        if not got.get("ok"):
            return read_ending("plan", got.get("error") or "refused")
        write_whole(kept, json.dumps(got))
    plan = json.loads(kept.read_text(encoding="utf-8"))
    folder = s.home / DOCUMENTS
    folder.mkdir(parents=True, exist_ok=True)
    write_whole(folder / "documents.json", json.dumps(laid_out(plan)))
    return None


def inputs_of(s: LaneSitting) -> dict[str, Any]:
    return {"job": s.job_id}


class NegotiationDoorway:
    """The slot's documents for the kind, and its one effect kept: the staged record. Nothing reaches the
    seat from here; the lane's delivery sends the record."""

    def __init__(self, s: LaneSitting) -> None:
        self.home, self.job_id = s.home, s.job_id
        #: ``model_route``: whether the reads are direct model calls here (lane_sitting ``LaneJob.direct``).
        self.route = dict(s.route)

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "model_route":
            return dict(self.route)  # about this workspace, not the job
        if target != "documents" or query.get("job") != self.job_id:
            raise KeyError(f"no read {target!r} for this job")
        return {"path": str(self.home / DOCUMENTS)}

    def _held(self) -> dict[str, Any] | None:
        path = self.home / STAGED
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def perform(self, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
        if verb != STAGE or payload.get("job") != self.job_id:
            raise ReceiverError(f"the negotiation watch stages only its own record ({verb})")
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


def doorway(s: LaneSitting) -> NegotiationDoorway:
    return NegotiationDoorway(s)


def deliver(s: LaneSitting) -> str:
    """The staged record sent to the seat writer once: dry run, then the digest confirmed; a lost answer is
    asked again with the same digest, which the seat finds already entered."""
    held = NegotiationDoorway(s)._held()
    if held is None:
        return "nothing_staged"
    plan = json.loads((s.home / PLAN).read_text(encoding="utf-8"))
    failed = [
        {"file_id": str(d["file_id"]), "failed": str(d["unreadable"])}
        for d in plan.get("documents") or []
        if d.get("unreadable")
    ]
    record = {**held["record"], "seen": plan.get("seen"), "cents": s.cents()}
    record["documents"] = [*held["record"]["documents"], *failed]
    ask = {"job": s.job_id, "record": record}
    dry = s.seat("negotiation_enter", {**ask, "confirm": None})
    if dry.get("error") == "already_delivered":
        return "delivered"
    if dry.get("error") == "tab_changed":
        return _changed(s)
    if not dry.get("ok") or not dry.get("digest"):
        return f"deliver_{dry.get('error') or 'no_digest'}"
    confirm = {**ask, "confirm": dry["digest"], "plan": dry.get("plan")}
    live = s.seat("negotiation_enter", confirm)
    if not live.get("ok") and live.get("error") != "tab_changed":
        live = s.seat("negotiation_enter", confirm)
    if live.get("error") == "tab_changed":
        return _changed(s)
    return "delivered" if live.get("ok") else f"deliver_{live.get('error')}"


def _changed(s: LaneSitting) -> str:
    """A document or a tab moved since the plan was read, before anything was written: the slot ends failed
    with its code (the cost recorded) and the next slot plans again from the matter as it is then."""
    return sitting.after(s, "could_not_tab_changed")


def done(s: LaneSitting) -> None:
    """What the slot laid out leaves the workspace: the documents' text, the plan and the staged record."""
    shutil.rmtree(s.home / "inputs", ignore_errors=True)
    (s.home / PLAN).unlink(missing_ok=True)
    (s.home / STAGED).unlink(missing_ok=True)


__all__ = [
    "DOCUMENTS",
    "ENVELOPE",
    "KIND",
    "PLAN",
    "STAGE",
    "STAGED",
    "NegotiationDoorway",
    "before_take",
    "deliver",
    "done",
    "doorway",
    "about_of",
    "inputs_of",
    "kind_of",
    "laid_out",
    "lay_out",
    "plaintiffs_of",
    "split",
]
