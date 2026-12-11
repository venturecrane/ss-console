"""A demand's pieces of a lane sitting (lane_sitting.py ``LaneJob``; its row in sitting_lanes.py).

One waiting demand (the seat's demand lane, ``demand-letter-drafter``) is one runner job of the law pack's kind
``demand_letter`` (packs/law_ca/demand/job.py), the gap audit and the draft demand:

- ``before_take``, before anything is taken: the seat's ``demand_inputs`` read (the matter record, the firm's
  demand settings and the files they pin, the roster, the job's limits) and kept in the job's home. The job's
  cap is THE FIRM'S OWN: ``budget.per_job_cap_usd`` in its ``demand-firm.yaml`` plus what SMD approved past it
  for this job, as the seat's own route caps a demand, lowered only to what the month's
  ``monthly_budget_usd`` has left. No figure is written here, and the kind's own default cap
  (``kind.toml``) and the workspace's are not used for a demand: raising the cap is one line of the firm's
  settings. A month already spent stops the sitting ``cost_limit:monthly_budget``, nothing taken;
- ``lay_out``, once: the matter pulled by the lane's own pull (seat_demand ``demand_pull``), and the lane's own
  free decisions written by its own code (jobs/demand/workspace_layout.py ``lay_out``, the one copy both
  routes run: the facts check, the privilege wall, the premise, pre-suit or litigation, who signs, the
  figure); then, for a demand, the firm's base and finished examples of THAT variant's library slot
  (``demand_letter.<variant>``) and its rules. A variant with no base and no example lays out empty slots,
  and the kind holds the demand for SMD before any paid run (``documents.library_empty``): the sitting ends
  ``needs_smd:library_empty`` with the take kept, mailed to SMD once, and the firm is sent nothing (no client
  loops: nothing we cause in an attorney's thread asks anything). SMD's workspace builds that demand by hand
  from the firm's nearest finals and stocks the final into the library, so the next one runs by itself;
- the doorway: the lay-out's folder for code and its ``scan/`` part for the transcribing run; the slot's base
  and examples; each document filed on the job's matter (the envelope's ``file_to`` when it names one) and
  read back by sha256 (seat_doorway.py), under the role code gave it;
- ``deliver``: every filing, read back, recorded by the lane's own recorder (seat_demand ``demand_deliver``,
  dry run then the digest confirmed), which reads each file back again by id and sha256 and has the Operator
  send its own reply in the request thread;
- ``done``: the matter's files, the record and the settings leave the workspace.

A stop the kind declares (the lay-out's stops, a check that holds) is held for SMD with the take kept, as every
lane's request (``stops_end_failed`` false); a true could-not ends the seat row failed, which hands it over
(workspace_broker/handover.py).
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

from workrunner_adapters.lane_sitting import LaneJob, LaneSitting
from workrunner_adapters.seat_demand import MARKER_MOST
from workrunner_adapters.seat_doorway import SeatDoorway
from workrunner_adapters.seat_home import write_whole

KIND = "demand_letter"
#: The demand's library slots are ``demand_letter.<variant>`` (packs/law_ca/demand/job.py ``_slot``).
SLOT = "demand_letter.{variant}"
ENVELOPE = "demand-envelope.json"
INPUTS = "demand-inputs.json"
LAYOUT = "demand_layout"
#: The roles each filing carries (packs/law_ca/demand/job.py ``ROLES``, jobs/demand/deliver_by_smd.py ``ROLES``).
ROLES = ("demand", "gap_audit", "attorney_notes", "coverage_report")
SHA256 = re.compile(r"[0-9a-f]{64}")


def kind_of(env: dict[str, Any]) -> str:
    return KIND


def matter_of(env: dict[str, Any]) -> tuple[str, str]:
    """(the matter number the job reads, the id of the matter it files on: ``file_to`` when named)."""
    read = env.get("matter") or {}
    filed = env.get("file_to") or read
    return str(read.get("number") or ""), str(filed.get("id") or "")


def wants(env: dict[str, Any]) -> list[str]:
    asked = [str(w) for w in env.get("deliverables") or [] if w in ("gap_audit", "demand")]
    return asked or ["gap_audit", "demand"]


def folders(s: LaneSitting) -> dict[str, Path]:
    inputs = s.home / "inputs"
    return {
        LAYOUT: inputs / "layout",
        "firm_base": inputs / "base",
        "examples": inputs / "examples",
        "rules": inputs / "rules.txt",
    }


def before_take(s: LaneSitting, cap_micros: int) -> str | None:
    """The seat's inputs read and kept, and the job's cap: the firm's own, within what the month has left."""
    got = s.seat("demand_inputs", {"job": s.job_id})
    if not got.get("ok"):
        return f"inputs_{str(got.get('error') or 'refused').removeprefix('inputs_')}"  # nothing taken
    limits = got["limits"]
    month_left = int(float(limits["monthly_budget_usd"]) * 1_000_000) - int(limits["month_cents_used"]) * 10_000
    if month_left <= 0:
        return "cost_limit:monthly_budget"  # the month is spent: held and mailed, nothing taken
    s.cap_micros = min(int(float(limits["cap_usd"]) * 1_000_000), month_left)
    s.facts["limits"] = dict(limits)
    write_whole(s.home / INPUTS, json.dumps(got))
    return None


def _settings(s: LaneSitting, got: dict[str, Any]) -> tuple[Path, Path]:
    """The firm's demand settings and its roster written where the lane's own loaders read them."""
    from operator_connector_sdk.library import roster as roster_mod  # pyright: ignore[reportMissingImports]

    firm_dir, roster_dir = s.home / "inputs" / "firm", s.home / "inputs" / "roster"
    shutil.rmtree(firm_dir, ignore_errors=True)
    for rel, data in (got.get("firm") or {}).items():
        path = firm_dir / Path(rel)
        if ".." in Path(rel).parts or Path(rel).is_absolute():
            continue  # never a path outside the folder
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(data))
    if got.get("roster") is not None:
        roster_dir.mkdir(parents=True, exist_ok=True)
        (roster_dir / roster_mod.FILE_NAME).write_text(str(got["roster"]), encoding="utf-8")
    return firm_dir, roster_dir


def lay_out(s: LaneSitting) -> str | None:
    """The matter pulled and laid out by the lane's own code, and the variant's library slot, once."""
    from jobs.demand import firm as firm_mod, workspace_layout  # pyright: ignore[reportMissingImports]
    from operator_connector_sdk.library import roster as roster_mod  # pyright: ignore[reportMissingImports]

    where = folders(s)
    ready = s.home / "inputs" / ".ready"
    if ready.is_file():
        return None
    got = json.loads((s.home / INPUTS).read_text(encoding="utf-8"))
    facts = dict(got.get("facts") or {})
    firm_dir, roster_dir = _settings(s, got)
    data = where[LAYOUT]
    shutil.rmtree(data, ignore_errors=True)
    data.mkdir(parents=True)
    pull = {"matter_id": str(s.env["matter"]["id"]), "firm_dir": str(firm_dir), "dest": str(data)}
    pulled = s.seat("demand_pull", {**pull, "client_emails": sorted(facts.get("client_emails") or [])})
    if not pulled.get("ok"):
        return str(pulled.get("error") or "pull_failed")
    roster = roster_mod.load(roster_dir) if got.get("roster") is not None else roster_mod.Roster(roster_mod.ABSENT)
    now = time.localtime()
    job = {
        "matter_number": matter_of(s.env)[0], "job_id": s.job_id, "pulled_on": time.strftime("%Y-%m-%d", now),
        "today": f"{time.strftime('%B', now)} {now.tm_mday}, {now.tm_year}", "stamp": time.strftime("%m-%d-%y", now),
    }  # fmt: skip
    laid = workspace_layout.lay_out(
        data, firm=firm_mod.load(firm_dir), facts=facts, request=str(s.env.get("request_text") or ""),
        roster=roster, job=job, wants=tuple(wants(s.env)), log=lambda _m: None,
    )  # fmt: skip
    why = library(s, laid)
    if why:
        return why
    ready.write_text("ready\n", encoding="utf-8")
    return None


def library(s: LaneSitting, laid: dict[str, Any]) -> str | None:
    """A demand's variant slot (its base and examples) and the firm's rules; empty for the other paths."""
    where = folders(s)
    for key in ("firm_base", "examples"):
        shutil.rmtree(where[key], ignore_errors=True)
        where[key].mkdir(parents=True)
    drafts = laid.get("variant") and "demand" in wants(s.env) and not laid.get("stop") and not laid.get("coverage_md")
    if not drafts:
        where["rules"].write_text("", encoding="utf-8")
        return None
    slot = SLOT.format(variant=laid["variant"])
    got = s.seat("library", {"kind": slot, "base_dir": str(where["firm_base"]), "examples_dir": str(where["examples"])})
    rules = s.seat("rules", {"kind": KIND, "dest": str(where["rules"])})
    return None if got.get("ok") and rules.get("ok") else "inputs_not_pulled"


def inputs_of(s: LaneSitting) -> dict[str, Any]:
    return {"matter": matter_of(s.env)[0], "ask": str(s.env.get("request_text") or ""), "wants": wants(s.env)}


class DemandDoorway(SeatDoorway):
    """The seat's doorway with the lay-out's folder (its ``scan/`` part for the transcribing run alone) and the
    demand's roles kept on each filing."""

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == LAYOUT and query.get("matter") == self.matter and query.get("part") == "scan":
            return {"path": str(self.folders[LAYOUT] / "scan")}
        return super().read(target, query)

    @staticmethod
    def _said(payload: dict[str, Any]) -> dict[str, Any]:
        role = str(payload.get("role") or "")
        return {"role": role if role in ROLES else "", "echo": {k: payload[k] for k in ("role",) if k in payload}}


def doorway(s: LaneSitting) -> DemandDoorway:
    number, filed_on = matter_of(s.env)
    laid = json.loads((folders(s)[LAYOUT] / "laid_out.json").read_text(encoding="utf-8"))
    return DemandDoorway(
        seat=s.seat, matter=number, matter_id=filed_on, folders=folders(s), home=s.home,
        folder=str((laid.get("names") or {}).get("folder") or ""), state_dir=s.state_dir(str(s.units[0]["unit"])),
    )  # fmt: skip


def filed(home: Path) -> list[list[str]] | str:
    """Every filing as ``[file id, role]``, read back; or why the delivery cannot be recorded."""
    held = json.loads((home / "filed.json").read_text()) if (home / "filed.json").is_file() else {}
    out = []
    for r in held.values():
        if r.get("in_flight") or not r.get("file_id") or not SHA256.fullmatch(str(r.get("sha256") or "")):
            return "deliver_unproven_filing"  # it may be on the matter: never recorded unproven, never filed again
        if r.get("role") not in ROLES:
            return "deliver_unknown_role"
        out.append([str(r["file_id"]), str(r["role"])])
    return out or "nothing_filed"


def deliver(s: LaneSitting) -> str:
    """The filings recorded as the demand's delivery by the lane's own recorder, once: dry run, then its
    digest confirmed; a lost answer is asked again with the same digest, which the recorder finds already so."""
    files = filed(s.home)
    if isinstance(files, str):
        return files
    ask = {"job": s.job_id, "filed": files}
    dry = s.seat("demand_deliver", {**ask, "confirm": None})
    if dry.get("error") == "already_delivered":
        return _delivered(s)
    if not dry.get("ok") or not dry.get("digest"):
        return f"deliver_{dry.get('error') or 'no_digest'}"
    live = s.seat("demand_deliver", {**ask, "confirm": dry["digest"]})
    if not live.get("ok"):
        live = s.seat("demand_deliver", {**ask, "confirm": dry["digest"]})
    return _delivered(s) if live.get("ok") else f"deliver_{live.get('error')}"


def _delivered(s: LaneSitting) -> str:
    write_whole(s.home / "delivered.json", json.dumps({"job": s.job_id, "at": time.time()}))
    return "delivered"


def done(s: LaneSitting) -> None:
    """The matter's files, its record and the firm's settings leave the workspace; the filings' receipts stay."""
    shutil.rmtree(s.home / "inputs", ignore_errors=True)
    (s.home / INPUTS).unlink(missing_ok=True)


#: The demand's row of sitting_lanes.LANE_JOBS: its pieces of the shared driver.
PIECES = LaneJob(
    lane="demand",
    envelope_op="demand_envelope",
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


__all__ = [
    "ENVELOPE",
    "INPUTS",
    "KIND",
    "LAYOUT",
    "PIECES",
    "ROLES",
    "SLOT",
    "DemandDoorway",
    "before_take",
    "deliver",
    "done",
    "doorway",
    "filed",
    "folders",
    "inputs_of",
    "kind_of",
    "lay_out",
    "library",
    "matter_of",
    "wants",
]
