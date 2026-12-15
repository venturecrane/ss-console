"""Where the readiness sweep finds the requests it replays, read only (readiness_sweep.py).

Three sources, each request counted under the one it came from:

* ``workspace_home``: a seat job the work runner sat on this workspace, its home under ``--home`` (or a miss
  case's job copy under ``--cases``): its runner state holds the answers its past run recorded. A home is a
  seat job's when it keeps a lane's envelope or its runner jobs were submitted by the seat driver
  (``routine_id`` ``seat:<kind>``); its id is the home's name, the seat's job id.
* ``runner_only``: a runner job some other way ran on this workspace (a rehearsal, a hand-driven run): its
  runner state names no seat job, so it is replayed through the runner from its own saved inputs
  (readiness_replay ``replay_runner``), never through a seat sitting.
* ``seat_envelope``: a job the seat still keeps (a queued envelope, or the one its job dir keeps), listed by
  the seat's own read (seat_kept ``kept_jobs``), with no workspace home: replayed through the dry sitting on
  the stub with nothing saved, so every code step runs and each step's own checks judge an empty answer.
* ``seat_ledger``: every other job the seat's lanes' ledgers hold (seat_kept ``ledger_jobs``: ids and codes
  only), the one general rule for a kind the seat ran by its own route with no home here and no queue file left
  (``seat_ledger_requests``). Replayed like a seat envelope, through the envelope rebuilt from its row
  (readiness_rebuild.py); a lane whose row cannot be rebuilt ends ``envelope_not_rebuilt:<lane>``. A kind is
  ``never_requested`` only when the ledgers were read and hold no job of it.

A runner job's kind is mapped to the switched-on kind by ``enabled_kind_of`` (seat_job ``KIND_OF``, the one
home of that mapping): ``discovery_responses`` is the class ``discovery_response``, a revision's
``revise_<class>``. Ids and codes only: a runner-only job's id is a digest of where it lives, never its path.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from workrunner_adapters import seat_chron_job, seat_job

#: Endings that are not hand work: delivered, or a sitting still going on its own.
NOT_HAND = ("delivered", "already_delivered", "continue:", "waiting_usage:", "waiting_allowance:", "awaiting_firm:")
#: A runner job's states that say a person had to take it over.
HAND_STATES = ("waiting_help",)
SEAT_ROUTINE = "seat:"


@dataclass
class Saved:
    job_id: str
    kind: str
    source: str
    hand_work: bool
    mtime: float
    home: Path | None = None
    db: Path | None = None
    runner_job: int | None = None
    #: A ledger row's lane (``lane_of_table``): the lane that rebuilds its envelope, else its table's stem.
    lane: str = ""
    #: The seat's own marker for the job, as its ledger row reads (codes only, hashed): a replay snapshot's key
    #: changes with it (readiness_snapshot ``key_of``). Empty: the seat's ledgers hold no row of this id.
    seat_marker: str = ""
    #: Where a workspace home's seat job id was read (``seat_job_id``): ``envelope``, ``submit_key``, ``home_name``.
    id_from: str = ""


@dataclass
class Row:
    id: int
    kind: str
    inputs: dict[str, Any]
    routine_id: str
    submit_key: str
    state: str
    cursor_step: str = ""


def enabled_kind_of(runner_kind: str, inputs: dict[str, Any]) -> str | None:
    """The switched-on kind a runner job of ``runner_kind`` does (seat_job ``KIND_OF`` and its lanes' kinds)."""
    klass = next((c for c, k in seat_job.KIND_OF.items() if k == runner_kind), None)
    if klass is not None:
        return f"revise_{klass}" if inputs.get("revise") else klass
    if runner_kind == seat_job.CHRONOLOGY:
        return f"revise_{runner_kind}" if inputs.get("update") else runner_kind
    if runner_kind in (seat_job.DEMAND, seat_job.RECORDS, seat_job.NEGOTIATION):
        return runner_kind
    return None


def rows_of(db: Path) -> list[Row]:
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    except sqlite3.Error:
        return []
    try:
        got = conn.execute(
            "SELECT id, kind, inputs_json, routine_id, submit_key, state, cursor_step FROM jobs ORDER BY id"
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    out = []
    for i, kind, inputs, routine, key, state, cursor in got:
        try:
            parsed = json.loads(inputs or "{}")
        except ValueError:
            parsed = {}
        out.append(Row(int(i), str(kind), parsed if isinstance(parsed, dict) else {}, str(routine or ""),
                       str(key or ""), str(state or ""), str(cursor or "")))  # fmt: skip
    return out


def lane_kinds() -> dict[str, str]:
    """A lane's kept envelope file (each lane module's own name for it) -> the switched-on kind of its jobs."""
    from workrunner_adapters import demand_sitting, litigation_sitting, negotiation_sitting, records_sitting

    return {
        negotiation_sitting.ENVELOPE: seat_job.NEGOTIATION,
        demand_sitting.ENVELOPE: seat_job.DEMAND,
        records_sitting.ENVELOPE: seat_job.RECORDS,
        litigation_sitting.ENVELOPE: seat_job.LITIGATION,
    }


def seat_job_id(home: Path, rows: list[Row], fallback: str) -> tuple[str, str]:
    """(the seat job id, where it was read) of a seat job's home, from its own saved records: its kept lane
    envelope's ``job_id``; else the submit key of its seat-submitted runner job, which seat_job ``run_runner``
    writes as the envelope's ``job_id``, the broker's id (drafting_ledger ``_ulid``, the ledger's ``id``); the
    folder's name (``fallback``) only when neither says. A folder named otherwise (a hand-driven run kept under
    another name, a case copy) is never looked up on the seat by its folder's name."""
    from workrunner_adapters.sitting_lanes import lane_of_home

    lane = lane_of_home(home)
    if lane is not None:
        try:
            got = json.loads((home / lane.envelope_file).read_text(encoding="utf-8")).get("job_id")
        except (OSError, ValueError, AttributeError):
            got = None
        if got:
            return str(got), "envelope"
    keys = [r.submit_key.split(":")[0] for r in rows if r.routine_id.startswith(SEAT_ROUTINE) and r.submit_key]
    if fallback in keys or not keys:
        return fallback, "home_name"
    return keys[0], "submit_key"


def seat_home_kind(home: Path, rows: list[Row], job: str | None = None) -> str | None:
    """A seat job home's kind: its kept lane envelope, else its seat-submitted runner job's."""
    from workrunner_adapters.sitting_lanes import lane_of_home

    lane = lane_of_home(home)
    if lane is not None:
        if lane.envelope_file == seat_chron_job.ENVELOPE:
            env = json.loads((home / lane.envelope_file).read_text(encoding="utf-8"))
            return f"revise_{seat_job.CHRONOLOGY}" if env.get("update") else seat_job.CHRONOLOGY
        return lane_kinds().get(lane.envelope_file)
    mine = [r for r in rows if r.submit_key.split(":")[0] == (job or home.name)] or rows
    return next((k for r in mine if (k := enabled_kind_of(r.kind, r.inputs))), None)


def home_of(db: Path) -> Path | None:
    """The job home a runner state belongs to: the folder holding its ``state`` folder."""
    for parent in db.parents:
        if parent.name == "state":
            return parent.parent
    return None


def past_endings(logs: Path) -> dict[str, str]:
    """Each job's last sitting's ending (``WORKRUNNER_END <job> <code>``), its newest attempt's log first."""
    out: dict[str, tuple[int, str]] = {}
    for log in logs.glob("workrunner-*-a*.log") if logs.is_dir() else []:
        m = re.fullmatch(r"workrunner-(.+)-a(\d+)\.log", log.name)
        if not m:
            continue
        found = re.findall(rf"^WORKRUNNER_END {re.escape(m.group(1))} (\S+)", log.read_text(errors="replace"), re.M)
        if found and int(m.group(2)) >= out.get(m.group(1), (-1, ""))[0]:
            out[m.group(1)] = (int(m.group(2)), found[-1])
    return {job: code for job, (_n, code) in out.items()}


def needed_hand_work(ending: str | None) -> bool:
    return ending is not None and not ending.startswith(NOT_HAND)


#: Folders never searched for runner state: environments, caches, version control, and a runner state's own
#: working copies (``state/work``, every run's scratch).
PRUNE = frozenset({".venv", "venv", "node_modules", ".cache", "__pycache__", ".git", "site-packages", ".npm"})
#: How deep under a root a runner state is looked for: hand-driven runs keep theirs several folders down.
MAX_DEPTH = 10


def state_files(root: Path, skip: Path | None = None) -> list[Path]:
    """Every runner state (``state.db``) under ``root``, at any depth to ``MAX_DEPTH``, never in a pruned folder,
    a run's working copies or ``skip`` (the sweep's own out folder)."""
    import os

    if not root.is_dir():
        return []
    skipped = skip.resolve() if skip is not None else None
    out = []
    for here, dirs, files in os.walk(root):
        base = Path(here)
        depth = len(base.relative_to(root).parts)
        dirs[:] = sorted(
            d for d in dirs
            if d not in PRUNE and not d.startswith(".venv") and depth < MAX_DEPTH
            and not (base.name == "state" and d == "work")
            and (skipped is None or (base / d).resolve() != skipped)
        )  # fmt: skip
        if "state.db" in files:
            out.append(base / "state.db")
    return out


@dataclass
class Root:
    """A folder the sweep searches: its label in the report, its path, and whether its runs are SMD's own
    rehearsals (never a firm's request)."""

    label: str
    path: Path
    rehearsal: bool = False


def census_of(dbs: list[Path]) -> dict[str, Any]:
    """A root's runner state in counts: its state files and its runner jobs by kind and state."""
    by_kind: Counter[str] = Counter()
    by_state: Counter[str] = Counter()
    for db in dbs:
        for r in rows_of(db):
            by_kind[r.kind] += 1
            by_state[r.state] += 1
    return {"state_files": len(dbs), "runner_jobs_by_kind": dict(by_kind), "runner_jobs_by_state": dict(by_state)}


def saved_requests(
    roots: list[Root] | Path, cases: Path, logs: Path, skip: Path | None = None
) -> tuple[list[Saved], dict[str, Any]]:
    """Every request this workspace saved, from every root (a seat job's home, a runner-only job, an SMD
    rehearsal), and the census of each root searched: its state files, its runner jobs by kind and by state,
    and the runner jobs of kinds no switched-on kind does. ``skip``: the sweep's own out folder."""
    from workrunner_adapters.sitting_lanes import lane_of_home

    if isinstance(roots, Path):
        roots = [Root(str(roots), roots)]
    endings, out, seen = past_endings(logs), [], set()
    misses = {p.parent.name: p.parent for p in cases.glob("*/*/miss.json")} if cases.is_dir() else {}
    found: dict[str, Any] = {"roots": {}, "runner_jobs_of_no_switched_on_kind": Counter()}
    searched = [*roots, *(Root(f"cases:{d.parent.name}/{d.name}", d / "job") for d in misses.values())]
    for root in searched:
        dbs = state_files(root.path, skip)
        if not root.label.startswith("cases:"):
            found["roots"][root.label] = {"rehearsal": root.rehearsal, **census_of(dbs)}
        homes = [p for p in sorted(root.path.iterdir()) if p.is_dir() and lane_of_home(p)] if root.path.is_dir() else []
        dbs += [home / "state" / "state.db" for home in homes]  # a lane's home with no runner state yet
        for db in dbs:
            got = _saved_of(db, root, misses, endings, seen, found["runner_jobs_of_no_switched_on_kind"])
            out += got
    found["runner_jobs_of_no_switched_on_kind"] = dict(found["runner_jobs_of_no_switched_on_kind"])
    return out, found


def _saved_of(
    db: Path, root: Root, misses: dict[str, Path], endings: dict[str, str], seen: set[str], not_swept: Counter[str]
) -> list[Saved]:
    """The requests one runner state holds: its seat job's home once, else each of its runner jobs."""
    from workrunner_adapters.sitting_lanes import lane_of_home

    home, rows = home_of(db), rows_of(db) if db.is_file() else []
    seat = home is not None and (
        lane_of_home(home) is not None or any(r.routine_id.startswith(SEAT_ROUTINE) for r in rows)
    )
    if seat and home is not None and not root.rehearsal:
        named = home.parent.name if home.name == "job" and (home.parent / "miss.json").is_file() else home.name
        job, id_from = seat_job_id(home, rows, named)
        kind = seat_home_kind(home, rows, job)
        if job in seen or kind is None:
            return []
        seen.add(job)
        hand = named in misses or job in misses or needed_hand_work(endings.get(job) or endings.get(named))
        hand = hand or any(r.state in HAND_STATES for r in rows)
        return [Saved(job, kind, "workspace_home", hand, home.stat().st_mtime, home=home, id_from=id_from)]
    out = []
    for r in rows:
        kind = enabled_kind_of(r.kind, r.inputs)
        if kind is None:
            not_swept[r.kind] += 1
            continue
        rid = f"runner-{hashlib.sha256(f'{db}:{r.id}'.encode()).hexdigest()[:12]}"
        if rid in seen:
            continue
        seen.add(rid)
        source = "rehearsal" if root.rehearsal else "runner_only"
        out.append(Saved(rid, kind, source, r.state in HAND_STATES, db.stat().st_mtime, db=db, runner_job=r.id))
    return out


# -- what the seat still keeps ------------------------------------------------------------------------


def _drafting_kind(entry: dict[str, Any]) -> str | None:
    klass = str(entry.get("document_class") or "")
    if klass not in seat_job.KIND_OF:
        return None
    return f"revise_{klass}" if entry.get("revise") else klass


def _chron_kind(entry: dict[str, Any]) -> str:
    return f"revise_{seat_job.CHRONOLOGY}" if entry.get("update") else seat_job.CHRONOLOGY


def kept_specs(layout: dict[str, str]) -> list[tuple[str, str, str, Any]]:
    """(tag, queue folder, job dirs folder, the kind of an entry) of every queue the seat keeps jobs in."""
    from workrunner_adapters.seat_chron import CHRON
    from workrunner_adapters.seat_demand import DEMAND
    from workrunner_adapters.seat_litigation import LITIGATION
    from workrunner_adapters.seat_negotiation import NEGOTIATION
    from workrunner_adapters.seat_records import RECORDS

    def jobs_dir(template: str) -> str:
        return template.split("{job}")[0].format(**layout).rstrip("/")

    drafting = f"{layout['JOBS_RUN']}/drafting-jobs"
    out: list[tuple[str, str, str, Any]] = [("0", layout["DRAFTING_QUEUE"], drafting, _drafting_kind)]
    for n, (lane, kind) in enumerate(
        ((CHRON, None), (DEMAND, seat_job.DEMAND), (RECORDS, seat_job.RECORDS),
         (NEGOTIATION, seat_job.NEGOTIATION), (LITIGATION, seat_job.LITIGATION)), 1,
    ):  # fmt: skip
        of = _chron_kind if kind is None else (lambda _e, k=kind: k)
        out.append((str(n), layout[lane.queue], jobs_dir(lane.job_dir), of))
    return out


def seat_kept_requests(seat: Any, layout: dict[str, str] | None) -> tuple[list[Saved] | None, str]:
    """Every job the seat still keeps, as requests to replay; None and why when the seat could not be read."""
    try:
        specs = kept_specs(layout or {})
    except KeyError:  # a seat whose layout names no queue: nothing can be listed
        return None, "no_layout"
    try:
        got = seat("kept_jobs", {"specs": [[t, q, j] for t, q, j, _ in specs]})
    except Exception as exc:  # noqa: BLE001 - an unreadable seat is the listing's answer, not the sweep's end
        return None, f"unreadable:{type(exc).__name__}"
    if not got.get("ok"):
        return None, f"unreadable:{str(got.get('error') or '')[:40]}"
    kinds = {t: of for t, _q, _j, of in specs}
    out = []
    for entry in got.get("jobs") or []:
        of = kinds.get(str(entry.get("tag")))
        kind = of(entry) if of is not None else None
        if kind:
            # Kept only as its job dir's copy (the queue file gone): classed apart, replayed through that copy.
            source = "kept_without_envelope" if entry.get("from") == "job_dir" else "seat_envelope"
            out.append(Saved(str(entry["job"]), kind, source, False, 0.0))
    return out, "read"


#: A ledger row's states that say a person had to take it over, or it ended without the firm's document.
LEDGER_HAND = ("held", "failed")


def ledger_specs() -> list[tuple[str, str, str, str, Any]]:
    """(a lane's ledger table, its id column, its class column or "", the submitted audit type that marks a
    revision or "", the kind of a row) of every lane the work runner sits: each table named by its broker ledger
    (``JOBS``, ``ID``), never restated here. The table is the row's tag."""
    from workspace_broker.demand_ledger import DemandLedger
    from workspace_broker.drafting_ledger import DraftingLedger
    from workspace_broker.drafting_verbs import AUDIT_TYPES
    from workspace_broker.litigation_ledger import LitigationLedger
    from workspace_broker.medchron_ledger import MedchronLedger
    from workspace_broker.negotiation_ledger import NegotiationLedger
    from workspace_broker.records_store import RecordsLedger

    def one(kind: str) -> Any:
        return lambda _e, k=kind: k

    return [
        (DraftingLedger.JOBS, DraftingLedger.ID, "document_class", AUDIT_TYPES["submitted"], _drafting_kind),
        (MedchronLedger.JOBS, MedchronLedger.ID, "", "", one(seat_job.CHRONOLOGY)),
        (DemandLedger.JOBS, DemandLedger.ID, "", "", one(seat_job.DEMAND)),
        (RecordsLedger.JOBS, RecordsLedger.ID, "", "", one(seat_job.RECORDS)),
        (NegotiationLedger.JOBS, NegotiationLedger.ID, "", "", one(seat_job.NEGOTIATION)),
        (LitigationLedger.JOBS, LitigationLedger.ID, "", "", one(seat_job.LITIGATION)),
    ]


def lane_of_table(table: str) -> str:
    """The rebuild lane of a ledger table (readiness_rebuild ``lanes``), else the table's own stem: the name its
    not-rebuilt code carries."""
    from workrunner_adapters.readiness_rebuild import lanes

    return next((name for name, lane in lanes().items() if lane.table == table), table.removesuffix("_jobs"))


def seat_ledger_requests(seat: Any) -> tuple[list[Saved] | None, str]:
    """Every job the seat's lanes' ledgers hold, as requests to replay (``seat_ledger``); None and why when the
    ledgers could not be read. Ids and codes only: a row's state and class, never its request."""
    specs = ledger_specs()
    try:
        got = seat("ledger_jobs", {"specs": [[t, t, i, c, sub] for t, i, c, sub, _ in specs]})
    except Exception as exc:  # noqa: BLE001 - an unreadable ledger is the listing's answer, not the sweep's end
        return None, f"unreadable:{type(exc).__name__}"
    if not got.get("ok"):
        return None, f"unreadable:{str(got.get('error') or '')[:40]}"
    kinds = {t: of for t, _i, _c, _s, of in specs}
    out = []
    for row in got.get("jobs") or []:
        tag = str(row.get("tag"))
        of = kinds.get(tag)
        kind = of(row) if of is not None else None
        if kind:
            hand = str(row.get("state") or "") in LEDGER_HAND
            out.append(Saved(str(row["job"]), kind, "seat_ledger", hand, 0.0, lane=lane_of_table(tag),
                             seat_marker=row_marker(row)))  # fmt: skip
    return out, "read"


def row_marker(row: dict[str, Any]) -> str:
    """A ledger row's fields (ids and codes) as one short hash: it moves when the seat's record of the job does."""
    import hashlib
    import json

    return hashlib.sha256(json.dumps(row, sort_keys=True, default=str).encode()).hexdigest()[:16]


#: The order a kind's sources are chosen in: saved answers first, the seat's own record last.
SOURCES = ("workspace_home", "runner_only", "seat_envelope", "kept_without_envelope", "seat_ledger", "rehearsal")


def chosen(saved: list[Saved], kind: str, limit: int) -> list[Saved]:
    """A kind's requests to replay, up to ``limit`` from each source: hand work first, then the newest."""
    out: list[Saved] = []
    for source in SOURCES:
        mine = [s for s in saved if s.kind == kind and s.source == source]
        out += sorted(mine, key=lambda s: (not s.hand_work, -s.mtime, s.job_id))[:limit]
    return out


__all__ = ["SOURCES", "Root", "Saved", "chosen", "enabled_kind_of", "lane_of_table", "ledger_specs", "row_marker",
           "saved_requests", "seat_job_id", "seat_kept_requests", "seat_ledger_requests", "state_files"]  # fmt: skip
