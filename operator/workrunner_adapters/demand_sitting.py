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
  (``demand_letter.<variant>``) and its rules. A variant with no base and no example lays out empty slots:
  the kind asks for them before any paid run (``documents.asks_for_library``), and demand_ask.py asks the
  firm in the request's thread, once;
- the doorway: the lay-out's folder for code; its scanned pages as the shared page reader asks for them
  (demand_pages.py), with the workspace's model route and page store as the chronology has them, and each
  page read kept in the store at every sitting's end (``keep_pages``); the slot's base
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

from workrunner.core import kept
from workrunner_adapters import chron_page_store, chron_records, demand_pages, direct_model
from workrunner_adapters.lane_sitting import LaneJob, LaneSitting
from workrunner_adapters.seat_demand import MARKER_MOST
from workrunner_adapters.seat_doorway import SeatDoorway
from workrunner_adapters.seat_home import write_whole
from workrunner_adapters.sitting_end import read_ending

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
        return read_ending("inputs", str(got.get("error") or "refused").removeprefix("inputs_"))  # nothing taken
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
    """The seat's doorway with the lay-out's folder, the scanned pages as the shared page reader asks for them
    (demand_pages.py: what the page store holds, each page's picture), the workspace's model route, and the
    demand's roles kept on each filing."""

    #: ``model_route``: whether the page reader's runs are direct calls here (direct_model.py ``route``).
    route: dict[str, Any] = {"direct": False, "plan": False, "batch": []}
    #: The workspace's store of read pages (chron_page_store.py); None: off.
    page_store: Any = None
    tools: Any = None

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "model_route":
            return dict(self.route)  # about this workspace, not the matter
        if target in demand_pages.TARGETS and query.get("matter") == self.matter:
            tools = self.tools or chron_records.Poppler()
            return demand_pages.serve(target, query, self.folders[LAYOUT], self.home / "cuts", tools, self.page_store)
        return super().read(target, query)

    @staticmethod
    def _said(payload: dict[str, Any]) -> dict[str, Any]:
        role = str(payload.get("role") or "")
        return {"role": role if role in ROLES else "", "echo": {k: payload[k] for k in ("role",) if k in payload}}


def doorway(s: LaneSitting) -> DemandDoorway:
    """The job's doorway, with the workspace's model route and page store as the chronology's has them: one
    direct model call per group of scanned pages where the wrapper can make one (the port is the sitting's
    ``model_port``), and the store every lane's read pages are kept in."""
    number, filed_on = matter_of(s.env)
    laid = json.loads((folders(s)[LAYOUT] / "laid_out.json").read_text(encoding="utf-8"))
    state = s.state_dir(str(s.units[0]["unit"]))
    door = DemandDoorway(
        seat=s.seat, matter=number, matter_id=filed_on, folders=folders(s), home=s.home,
        folder=str((laid.get("names") or {}).get("folder") or ""), state_dir=state,
    )  # fmt: skip
    s.model_port, door.route = direct_model.for_workspace(state, [])
    if s.page_store is None:
        s.page_store = chron_page_store.open_store(lane="demand")
    door.page_store = s.page_store
    return door


def keep_pages(s: LaneSitting, st: Any, job_id: int) -> int:
    """Every scanned page the job read so far, into the workspace's page store (demand_pages.py ``keep``), so no
    later job of any lane pays to read it again. At every sitting's end, whatever it ended in."""
    row = st.conn.execute(
        "SELECT result_json FROM step_results WHERE job_id = ? AND step = 'transcribe' ORDER BY generation DESC LIMIT 1",
        (job_id,),
    ).fetchone()
    result = json.loads(row[0]) if row else None
    if not result or not result.get("texts"):
        return 0
    try:
        texts = dict(json.loads(kept.read_kept(s.state_dir(str(s.units[0]["unit"])), job_id, result["texts"])))
    except (OSError, ValueError, KeyError, kept.KeptFileRefused):
        return 0
    # Under the matter the pages were read from (the envelope's ``matter``), so a purge by matter finds them.
    matter_id = str((s.env.get("matter") or {}).get("id") or "")
    return demand_pages.keep(result, texts, folders(s)[LAYOUT], matter_id, s.page_store)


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


#: The demand's pieces of the shared driver; sitting_lanes.py's row adds demand_ask.py's question path.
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
    after_sit=keep_pages,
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
    "keep_pages",
    "kind_of",
    "lay_out",
    "library",
    "matter_of",
    "wants",
]
