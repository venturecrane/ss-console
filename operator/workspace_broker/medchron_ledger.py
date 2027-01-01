"""Broker-owned ledger for chronology-package tasks (routine 11, ss#2614).

One row per task the Operator (or root on the box) submits; the row is the small
durable record the console reads and the monthly allowance is counted from:
states, counts, cents, the delivery folder. Never document content, never a
page of text. The envelope the runner consumes is written beside it as
``queue/<id>.json``; the run's working files live under the root-owned tasks
dir and are wiped after delivery.

WHY this table lives in the audit db file: the broker holds the only RW handle on that file, it sits
on the volume behind the ``/run/smd-audit`` bind, and the month's delivered
document count must survive a restart or a reprovision. The broker's own
``/var/lib/smd-workspace-broker`` is rootfs, recreated every boot; nothing
durable belongs there.

WHY the runner reports through the broker instead of writing here: the runner
daemon is root and cannot append audit rows through the generic verb (gateway
PID gate) nor the agent-uid verbs (uid 0 is never the agent). So every state
transition arrives as ``medchron_task_record`` (root-only) and the broker writes
the ledger row AND the audit row under its own uid, the way the establishment
verbs write ``ACT_PROPOSED``. One writer, one chain.

States and the audit type each transition pins:

    submitted  MEDCHRON_TASK_SUBMITTED
    running    MEDCHRON_TASK_RUNNING
    held       MEDCHRON_TASK_HELD       (also carries a refusal: reason 'refused: …')
    delivered  MEDCHRON_TASK_DELIVERED
    failed     MEDCHRON_TASK_FAILED

Transitions are monotonic except held -> running (a seat pause lifting, or a
hold the firm resolved and resubmitted through a fresh run of the same task, or
an audit-gate or visit-check hold a person resumes through `medchron_task_resume`) and
failed -> running (a resume, ss#2903: the defect was fixed and the stages the
state file already finished are still good). `delivered` remains a dead end.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .audit_ledger import _iso_utc, _ulid
from .cycle_window import Window, cycle_window, resolve_anchor, resolve_effective_from
from . import medchron_credits
from .work_kind_ledger import ReplyOnce, StateRecord
from .medchron_debits import _DEBITS_SQL, _DEBITS_SQL_EXCLUDING
from .medchron_update import ADDED_COLUMNS, client_keys, pages_debit_sets, update_block
from .medchron_redo import headroom
from .medchron_coverage import parse_covered, parse_why, union_coverage, validate_covered
from . import task_intake, task_measures, medchron_addition, medchron_progress, seat_config
from .medchron_take import DEBIT_NOW, DOCUMENT_DELIVERABLES_PREFIX, WorkspaceRelease

# Re-exported: `validate_covered` moved to medchron_coverage at ss#2834 when this
# module crossed the size ceiling, and the runner, the verbs and the tests all
# import it from here. Keeping the name reachable at its old home makes the split
# a refactor rather than a rename every caller has to follow.
__all__ = ["DOCUMENT_DELIVERABLES_PREFIX", "validate_covered"]

STATES = ("submitted", "running", "held", "delivered", "failed")
TERMINAL = frozenset({"delivered", "failed"})
# A transition INTO one of these states, with no reason of its own, clears the
# reason an earlier state (a hold, a failure) left on the row. `held` and
# `failed` always arrive with their own reason; these two never inherit one.
REASON_CLEARING = frozenset({"running", "delivered"})
AUDIT_TYPE = {
    "submitted": "MEDCHRON_TASK_SUBMITTED",
    "running": "MEDCHRON_TASK_RUNNING",
    "held": "MEDCHRON_TASK_HELD",
    "delivered": "MEDCHRON_TASK_DELIVERED",
    "failed": "MEDCHRON_TASK_FAILED",
}
_ALLOWED_NEXT = {
    "submitted": {"running", "held", "failed"},
    "running": {"held", "delivered", "failed"},
    "held": {"running", "failed"},
    "delivered": set(),
    # The resume edge (ss#2903). NOT a loosening into "anything may be retried":
    # a resume is requested by a person through `medchron_task_resume`, which
    # refuses without a reason, and the daemon re-queues the task so the driver
    # skips the stages already `done` in state.json. What it replaces is a fresh
    # task that re-pays every completed stage: one matter paid $62.01 and
    # then $62.80 to die at `merge` twice, while the same rescue done by hand on
    # a later matter cost $4 against $104.
    #
    # `delivered` keeps its empty set: a delivered package that needs redoing is
    # new work, not a rewind of the row that says it shipped.
    "failed": {"running"},
}

SKILL_NAME = "medical-chronology-maintainer"
# 2026-09-09: the allowance is metered in PAGES, not documents. A document is
# not a unit of work -- the delivered packages ranged from a one-page bill to a
# 700-page hospital chart -- and the cost of a package tracks its pages. The
# old key is deliberately NOT read as a fallback: a seat still carrying only
# the document key reads as unauthored and submits nothing, which is the
# fail-closed answer, and the refusal names the key the firm has to author.
ALLOWANCE_KEY = "chronology_package_page_allowance_per_month"
#: What a chronology does past the cycle's page allowance follows the seat's one limits setting
#: (``task_measures``: top-level ``limits.mode: proceed``): absent, it waits for SMD's approval; set, it
#: goes on and the pages past the allowance are approved by the setting itself and billed as an
#: approval SMD records is (tasks.medchron.allowance ``approve-standing``).
OVERAGE_PROCEED = task_measures.PROCEED
INCIDENT_SOURCES = frozenset({"matter_layout", "intake_document", "administrator_request", "record_citation"})
_DOB_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_UNIT_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS medchron_tasks ("
    "id TEXT PRIMARY KEY, "
    "created_at TEXT NOT NULL, "
    "updated_at TEXT NOT NULL, "
    "state TEXT NOT NULL, "
    "matter_id TEXT NOT NULL, "
    "matter_number TEXT NOT NULL, "
    "requester TEXT, "
    "request_ref TEXT, "
    "envelope_digest TEXT NOT NULL, "
    "documents INTEGER NOT NULL DEFAULT 0, "
    "pages INTEGER NOT NULL DEFAULT 0, "
    "cents INTEGER NOT NULL DEFAULT 0, "
    "reason TEXT, "
    "folder_id TEXT, "
    "delivery_json TEXT, "
    "covered_json TEXT, "
    "client_keys TEXT"
    ")"
)
CREATE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_medchron_tasks_created ON medchron_tasks(created_at)"
CREATE_WORK_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_medchron_tasks_work ON medchron_tasks(work_digest)"

# The duplicate lookup, with its placeholders written out rather than composed.
# Composing them from ``TERMINAL`` reads as string-built SQL (ruff S608) even
# though no caller value reaches the text, and a literal is easier to check by
# eye anyway. The guard below is what keeps the literal honest: adding a
# terminal state without widening the SQL would silently start matching
# finished tasks as duplicates, refusing rebuilds the firm is entitled to.
_TERMINAL_ORDERED = tuple(sorted(TERMINAL))
if len(_TERMINAL_ORDERED) != 2:  # pragma: no cover - a wiring error, not a runtime path
    raise RuntimeError(f"_ACTIVE_TWIN_SQL is written for 2 terminal states, TERMINAL has {len(_TERMINAL_ORDERED)}")
#
# A HELD row stops blocking in two cases (2026-10-13, an A&P matter): when a later
# delivery on the same matter exists (the held work was delivered or replaced,
# so a resubmission is a new ask, not a twin), and when the hold is older than
# the runner's held-task retention window (its workdir and queue file are wiped,
# so it can never resume and nothing is waiting behind it). Before this, a
# 3-week-old upload hold whose package had been delivered twice since refused
# a Named Administrator's fresh request as a "duplicate", and the request left
# the chronology kind entirely.
_ACTIVE_TWIN_SQL = (
    "SELECT j.id, j.state FROM medchron_tasks j "
    "WHERE j.work_digest = ? AND j.work_digest IS NOT NULL AND j.state NOT IN (?, ?) "
    "AND NOT (j.state = 'held' AND (j.updated_at < ? OR EXISTS ("
    "SELECT 1 FROM medchron_tasks d WHERE d.matter_id = j.matter_id "
    "AND d.state = 'delivered' AND d.created_at > j.created_at))) "
    "ORDER BY j.created_at DESC LIMIT 1"
)

#: The runner wipes a held task's workdir AND its queue file after this long
#: (`tasks/retention.py` DEFAULT_HELD_WIPE_HOURS, one working week). A hold
#: past it cannot resume, so it is not work a resubmission would duplicate.
HELD_STALE_AFTER = timedelta(hours=24 * 7)

# The ONE debit rule and its history: ``medchron_debits`` (``_DEBITS_SQL``, ``_DEBITS_SQL_EXCLUDING``).

# The console projection (the ``medchron_tasks`` runtime-read kind and the
# agent's status verb both read this): counts and states, never the envelope.
PROJECTION = (
    "id",
    "created_at",
    "updated_at",
    "state",
    "matter_number",
    "documents",
    "pages",
    "cents",
    "reason",
    "folder_id",
    # 2026-09-16: the console groups attempts of one piece of work the way the
    # seat's debit does, so it needs the key. Byte-pinned to the overlay's
    # `_MEDCHRON_TASKS_COLUMNS`; bumped together (OVERLAY_REF).
    "work_digest",
    # 2026-09-17: the covered/uncovered document id sets (routine 11's UPDATE
    # reads its delta from them). Ids and counts only, never a document and
    # never a page of text, so the ADR 0052 management-surface line holds. The
    # overlay's own console read filters to its narrower column tuple, so this
    # key reaches the SKILL through the broker socket and does not widen the
    # console seam.
    "covered_json",
    # 2026-11-19 (``medchron_progress``): run or update, and the stage the
    # runner last reported. The expected finish is stored and NOT projected:
    # no reader shows it until its wording is decided.
    "kind",
    "stage",
    # 2026-12-02 (``medchron_redo``): the delivered task a redo rebuilds, an
    # id only. The console leaves a redo's pages out of the cycle's use the
    # way ``_DEBITS_SQL`` does; byte-pinned to the overlay's
    # `_MEDCHRON_TASKS_COLUMNS`.
    "redo_of",
    # 2026-12-07: a delivery recorded to debit its pages at any cents (0 or 1).
    # The console debits as ``_DEBITS_SQL`` does; byte-pinned to the overlay's
    # `_MEDCHRON_TASKS_COLUMNS`.
    "pages_debit",
)


class EnvelopeError(ValueError):
    """The submission is missing something the run needs. Never filled in."""


def digest(obj: Any) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


#: The envelope fields that describe the WORK, as opposed to who asked for it.
#: ``digest()`` over the whole envelope cannot answer "is this the same task?",
#: because ``requested_by`` and ``request_ref`` are composed by the agent from
#: the asking message: an administrator who asks twice in one thread produces
#: two different envelope digests for one piece of work, and the second one is a
#: second bill. The work digest excludes provenance so the duplicate is visible,
#: and excludes ``cap_usd`` so lowering the cap on a retry still reads as the
#: same task rather than a new one. ``redo_of`` (2026-12-02, ``medchron_redo``):
#: a redo is its own work (its pages never debited, ``_DEBITS_SQL``) and never
#: reads as a twin of the delivered task it rebuilds; absent, digests are unchanged.
_WORK_KEYS = ("matter", "units", "incident", "injuries", "selection", "update", "redo_of")


def work_digest(envelope: dict[str, Any]) -> str:
    """The same work, whatever order the units were listed in. A joint matter
    re-asked with the clients named in a different order is one chronology,
    not two; sorting the units by their canonical JSON before hashing keeps
    the digest the same. Rows written before 2026-09-16 keep the digest they
    carry (a multi-unit matter's earlier rows may differ from a new ask's)."""
    work = {k: envelope[k] for k in _WORK_KEYS if k in envelope}
    units = work.get("units")
    if isinstance(units, list):
        work["units"] = sorted(units, key=lambda u: json.dumps(u, sort_keys=True, separators=(",", ":")))
    return digest(work)


def _other_dates(incident: dict[str, Any]) -> dict[str, Any]:
    """The claim's other incident dates (``job.incident.dates``): a visit near one
    of them is the claim's too, never pre-incident history. {} when none."""
    others = incident.get("dates") or []
    if not isinstance(others, list) or not all(_DATE_RE.match(str(d)) for d in others):
        raise EnvelopeError("incident.dates must be a list of YYYY-MM-DD dates")
    return {"dates": sorted({str(d) for d in others})[:20]} if others else {}


def validate_envelope(req: dict[str, Any]) -> dict[str, Any]:
    """The fields the broker owns, checked the way ``tasks.medchron.job.parse`` will
    check them again on the other side. Returns the envelope to queue (only
    known keys, in a fixed shape)."""
    matter = req.get("matter")
    if (
        not isinstance(matter, dict)
        or not str(matter.get("id") or "").strip()
        or not str(matter.get("number") or "").strip()
    ):
        raise EnvelopeError("matter.id and matter.number are required")
    units = req.get("units")
    if not isinstance(units, list) or not units:
        raise EnvelopeError("at least one unit (client_name, surname, dob) is required")
    out_units = []
    seen: set[str] = set()
    for u in units:
        if not isinstance(u, dict):
            raise EnvelopeError("each unit is an object")
        name = str(u.get("client_name") or "").strip()
        surname = str(u.get("surname") or "").strip()
        dob = str(u.get("dob") or "").strip()
        if not name or not surname:
            raise EnvelopeError("unit.client_name and unit.surname are required")
        if not _DOB_RE.match(dob):
            raise EnvelopeError("unit.dob must be MM/DD/YYYY")
        unit = str(u.get("unit") or surname.lower().replace(" ", "-"))
        if not _UNIT_RE.match(unit) or unit in seen:
            raise EnvelopeError(f"unit slug {unit!r} is invalid or repeated")
        seen.add(unit)
        row = {
            "unit": unit,
            "client_name": name,
            "name_token": str(u.get("name_token") or surname),
            "surname": surname,
            "dob": dob,
        }
        if u.get("folder_prefix"):
            row["folder_prefix"] = str(u["folder_prefix"])
        out_units.append(row)
    if len(out_units) > 1 and any("folder_prefix" not in u for u in out_units):
        raise EnvelopeError("a joint matter needs folder_prefix on every unit")
    incident = req.get("incident")
    if not isinstance(incident, dict) or not _DATE_RE.match(str(incident.get("date") or "")):
        raise EnvelopeError("incident.date (YYYY-MM-DD) is required")
    if str(incident.get("source") or "") not in INCIDENT_SOURCES:
        raise EnvelopeError(f"incident.source must be one of {sorted(INCIDENT_SOURCES)}")
    env: dict[str, Any] = {
        "matter": {
            "id": str(matter["id"]).strip(),
            "number": str(matter["number"]).strip(),
            "title": str(matter.get("title") or ""),
        },
        "units": out_units,
        "incident": {"date": str(incident["date"]), "source": str(incident["source"])},
    }
    env["incident"].update(_other_dates(incident))
    if req.get("injuries"):
        env["injuries"] = str(req["injuries"])[:2000]
    if isinstance(req.get("selection"), dict):
        # Known keys only, string lists only (ss#2616: include_file_ids is the
        # append grain; the folder-grain overrides remain for SMD-side use).
        sel = {}
        for key in ("include_prefixes", "exclude_substrings", "include_file_ids"):
            value = req["selection"].get(key)
            if isinstance(value, list) and value:
                sel[key] = [str(v)[:200] for v in value[:500]]
        if sel:
            env["selection"] = sel
    cap = req.get("cap_usd")
    if cap is not None:
        if not isinstance(cap, (int, float)) or isinstance(cap, bool) or cap <= 0:
            raise EnvelopeError("cap_usd must be a positive number when present")
        env["cap_usd"] = float(cap)
    for key in ("requested_by", "request_ref"):
        if req.get(key):
            env[key] = str(req[key])[:200]
    env.update(update_block(req, env))
    return env


def skill_settings(path: str | Path, name: str) -> dict[str, Any] | None:
    """The authored settings of the skill called ``name``, or None unless the
    seat LISTS it and does not disable it. Omission is refusal (ADR 0035)."""
    try:
        doc = seat_config.load(Path(path), encoding="utf-8", on_missing="raise") or {}
    except Exception:  # noqa: BLE001 - an unreadable seat config is "nothing authored"
        return None
    for persona in doc.get("personas") or []:
        for skill in (persona or {}).get("skills") or []:
            if not isinstance(skill, dict) or skill.get("name") != name:
                continue
            if skill.get("enabled") is False:
                return None
            settings = skill.get("settings")
            return settings if isinstance(settings, dict) else {}
    return None


def admins_from_customer_yaml(path: str | Path) -> tuple[str, ...] | None:
    """The firm's Named Administrators (``scope.admins``), lowercased.

    ``None`` means the list could not be read at all, which is NOT the same as
    an empty list: an unreadable seat config must refuse rather than admit
    everybody, and an empty authored list is the firm saying no administrator
    exists yet. Both refuse; they are kept distinct so the refusal can say which
    it is, because "your config did not load" and "nobody is authorized yet" are
    different problems for the firm to fix.
    """
    try:
        doc = seat_config.load(Path(path), encoding="utf-8", on_missing="raise") or {}
    except Exception:  # noqa: BLE001 - an unreadable seat config is "cannot evaluate", never "permitted"
        return None
    scope = doc.get("scope")
    if not isinstance(scope, dict) or "admins" not in scope:
        return None
    admins = scope.get("admins")
    if not isinstance(admins, list):
        return None
    return tuple(sorted({str(a).strip().lower() for a in admins if str(a or "").strip()}))


def cycle_from_customer_yaml(path: str | Path) -> tuple[int | None, str | None]:
    """The firm's authored billing-cycle anchor and its effective-from date.

    Raises ``AnchorInvalid`` when either key is present but unreadable. Absent
    is NOT an error -- it means no cycle is authored and the window is the
    calendar month, which is what every seat used before 2026-09-11. Invalid is
    an error, because an authored control the seat cannot honour would
    otherwise silently meter the firm on a different window than it believes.
    """
    settings = skill_settings(path, SKILL_NAME)
    if settings is None:
        return (None, None)
    return (resolve_anchor(settings), resolve_effective_from(settings))


def overage_from_customer_yaml(path: str | Path) -> str | None:
    """``proceed`` when the seat's customer.yaml lifts its limits (``limits.mode: proceed``), else None."""
    return task_measures.overage(path)


def allowance_from_customer_yaml(path: str | Path) -> int | None:
    """The firm's authored monthly document allowance, or None when the skill
    is absent, disabled, or carries no such key (fail closed: no allowance, no
    submission)."""
    try:
        doc = seat_config.load(Path(path), encoding="utf-8", on_missing="raise") or {}
    except Exception:  # noqa: BLE001 - an unreadable seat config is "no allowance"
        return None
    for persona in doc.get("personas") or []:
        for skill in (persona or {}).get("skills") or []:
            if not isinstance(skill, dict) or skill.get("name") != SKILL_NAME:
                continue
            if skill.get("enabled") is False:
                return None
            value = (skill.get("settings") or {}).get(ALLOWANCE_KEY)
            return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
    return None


class MedchronLedger(WorkspaceRelease, StateRecord, ReplyOnce, medchron_credits.CreditLedger):
    """The chronology kind on the shared ledger (``work_kind_ledger``): its table,
    its DDL, its page credits and its UPDATE. Kept as they were: a record takes
    no write lock first (``BEGIN = None``) and its row after carries no
    ``prev_state``; there is no spend table (the window's debits are its
    cents). The reply-once mark (``ReplyOnce``, 2026-11-13) is taken by the
    broker's bound reply at its first POST, as on every other kind of work: before it,
    a chronology's once-only rested on the bound-reply claim alone."""

    TASKS = "medchron_tasks"
    BEGIN = None

    def _create(self, conn: sqlite3.Connection) -> None:
        conn.execute(CREATE_SQL)
        conn.execute(CREATE_INDEX_SQL)
        # CREATE TABLE IF NOT EXISTS does nothing to a table that already
        # exists, so a seat whose ledger predates the duplicate guard needs
        # the column added rather than declared. Adding it nullable is
        # deliberate: rows written before this release have no work digest
        # and must not be guessed at, and `active_duplicate` treats NULL as
        # "not a match" so an old row can never masquerade as a duplicate.
        #
        # Same reason, 2026-09-17, for ``covered_json``: the covered/uncovered
        # document id sets an UPDATE reads its delta from. Nullable on purpose
        # — a task delivered before this release covered documents nobody
        # recorded, and a guess would silently drop records from the next
        # update (which is the whole defect this column exists to close). The
        # skill treats NULL as "unknown", says so, and submits nothing.
        #
        # Same reason, 2026-10-17, for ``client_keys``: the clients a task is
        # for (medchron_update.client_keys), so a joint matter's delivery
        # refuses a RUN for its own clients only. NULL on an older row reads
        # as every client.
        #
        # Same reason, 2026-11-13, for ``reply_sent_at`` / ``reply_key``: the
        # reply-once mark. NULL on an older row reads "not yet replied".
        have = {r["name"] for r in conn.execute("PRAGMA table_info(medchron_tasks)")}
        for column, alter in ADDED_COLUMNS:
            if column not in have:
                conn.execute(alter)
        # After the column exists (the debit groups on it).
        conn.execute(CREATE_WORK_INDEX_SQL)
        # 2026-10-29: SMD's page credits (`medchron_credits`), created
        # beside the tasks table so an existing seat's ledger gains it.
        medchron_credits.ensure_schema(conn)

    # -- the window's debits -----------------------------------------------
    # ONE rule for pages, documents and cents: a task DEBITS THE WINDOW when it
    # recorded cents, whatever state it ended in, and one piece of WORK debits
    # once however many tasks it took. Counting delivered tasks only (the rule
    # before 2026-09-09) let a run that read 3,000 pages and spent real money
    # against the vendor leave no mark, because it held or failed after the
    # money moved. Counting every launch (the rule before 2026-09-16) charged
    # one chronology three times. Held-at-zero tasks are not debits: nothing was
    # read and nothing was spent.
    def debits(self, window: Window, exclude_task_id: str | None = None) -> dict[str, int]:
        """The window's debited pages, documents and cents, in one read so the
        three can never disagree about which rows they counted. Rows group by
        `work_digest` (a NULL digest is its own group); pages and documents are
        the group's MAX, cents its SUM. The window is half-open on a task's
        CREATED time, and the console computes it from the same fixture-pinned
        algorithm (`cycle_window.py`) and groups on the same projected digest,
        so the two surfaces cannot disagree about a period's figure. The
        laptop pipeline (the private engagements repo) meters its own runs
        from one calibration row per delivered unit and already skips the
        running slug, so it has never counted a relaunch twice; it is not a
        contract surface. `exclude_job_id` leaves out that task's whole work
        group."""
        conn = self._connect()
        try:
            if exclude_task_id:
                row = conn.execute(_DEBITS_SQL_EXCLUDING, (window.start, window.end, exclude_task_id)).fetchone()
            else:
                row = conn.execute(_DEBITS_SQL, (window.start, window.end)).fetchone()
            return {"pages": int(row["pages"]), "documents": int(row["documents"]), "cents": int(row["cents"])}
        finally:
            conn.close()

    def allowance(
        self,
        allowance: int | None,
        now: str | None = None,
        exclude_task_id: str | None = None,
        anchor_day: int | None = None,
        effective_from: str | None = None,
    ) -> dict[str, Any]:
        """The cycle's allowance state, in PAGES.

        `used`/`remaining` are the allowance's own unit and `unit` says which
        it is, so a caller can never read a page count as a document count.
        The document and cents figures ride alongside for the console and the
        runner's cost limits. `exclude_job_id` leaves out that task's whole work group,
        which is what a resume needs so it is not metered against itself.

        `anchor_day` is the firm's billing-cycle day; without one the window is
        the calendar month, which is what an unauthored seat has always used.
        The anchor arrives as an argument rather than being read here for the
        same reason the allowance does: `MedchronLedger` has no path to
        `customer.yaml` (`medchron_verbs` owns that read).

        `month` keeps its key -- the overlay's pinned tool whitelists it by name
        -- but carries PROSE for a human ("the cycle ending Oct 14"). The machine
        range rides `cycle_start`/`cycle_end`; never parse `month`.
        """
        window = cycle_window(now or _iso_utc(), anchor_day, effective_from)
        # SMD's page credits (2026-10-29): `credit_figures` nets them out of
        # the window's debit; `own_credit` is the excluded task's headroom.
        # One read of the window's debits (pages, documents and cents can then
        # never disagree about which rows they counted).
        deb = self.debits(window, exclude_task_id)
        pages, own_credit, credit_keys = self.credit_figures(window, deb["pages"], exclude_task_id)
        extra: dict[str, Any] = {
            "unit": "pages",
            "pages_used": pages,
            **credit_keys,
            "documents_used": deb["documents"],
            "cents_used": deb["cents"],
            "cycle_start": window.start,
            "cycle_end": window.end,
            "cycle_anchored": window.anchored,
        }
        if allowance is None:
            return {
                "month": window.label,
                "allowance": None,
                "used": pages,
                "remaining": 0,
                "authored": False,
                "pages_remaining": 0,
                **extra,
            }
        # A redo's pages are not debited (``_DEBITS_SQL``); while it runs it may
        # read up to the delivered task's pages however spent the cycle is
        # (``medchron_redo.headroom``).
        if exclude_task_id:
            own_credit = max(own_credit, headroom(self, exclude_task_id))
        remaining = max(0, allowance - pages) + own_credit
        return {
            "month": window.label,
            "allowance": allowance,
            "used": pages,
            "remaining": remaining,
            "authored": True,
            "pages_remaining": remaining,
            **extra,
        }

    # -- intake ------------------------------------------------------------
    def submit(self, envelope: dict[str, Any], *, remaining: int) -> str:
        """Row + queue file, in that order, so an envelope on disk always has
        its row (the daemon quarantines the other way round)."""
        # Every check passed: a firm's request goes to the workspace here, with the matter id its envelope check took.
        task_intake.at_create(None, {"matter_id": (envelope.get("matter") or {}).get("id")})
        task_id = _ulid()
        now = _iso_utc()
        queued = dict(envelope)
        queued["task_id"] = task_id
        # Both keys, the same integer, for ONE release. The allowance is in
        # pages now; `allowance_remaining_documents` stays because the overlay's
        # pinned tool relays that key by name and an old broker restarting
        # during the rollout window still reads it. It goes when the pin moves
        # (ADR 0087 amendment, first item of the next overlay bump).
        queued["allowance_remaining_pages"] = int(remaining)
        queued["allowance_remaining_documents"] = int(remaining)
        queued["submitted_at"] = now
        conn = self._connect()
        try:
            conn.execute(
                "INSERT INTO medchron_tasks (id, created_at, updated_at, state, matter_id, matter_number, requester, "
                "request_ref, envelope_digest, work_digest, client_keys, kind, redo_of) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    task_id,
                    now,
                    now,
                    "submitted",
                    envelope["matter"]["id"],
                    envelope["matter"]["number"],
                    envelope.get("requested_by"),
                    envelope.get("request_ref"),
                    digest(envelope),
                    work_digest(envelope),
                    json.dumps(client_keys(envelope)),
                    medchron_progress.kind_of(envelope),
                    envelope.get("redo_of"),
                ),
            )
            conn.commit()
        finally:
            conn.close()
        self._write_queue(task_id, queued)
        return task_id

    def backfill_delivered(
        self,
        *,
        matter_id: str,
        matter_number: str,
        covered: dict[str, Any],
        delivered_at: str,
        source: str,
    ) -> dict[str, Any]:
        """Record a chronology that was delivered before this ledger held a
        coverage record. Returns the row.

        **This deliberately does not go through `submit()`.** `submit()` writes a
        queue envelope, and the runner daemon globs that directory and CLAIMS
        what it finds (`daemon.py` `claim_next`), so submitting synthetic tasks to
        register history would launch that many real, paid chronology runs. There
        is a test asserting this method leaves the queue directory empty, and it
        is there to stop exactly that regression.

        It inserts straight at `delivered` rather than walking
        `submitted -> running -> delivered`, because `_ALLOWED_NEXT` forbids the
        direct step and walking it would write three audit rows describing a run
        that never happened on this machine.

        This stays inside the append-only rule for live state
        (`docs/runbooks/operator/hold-ledger-remediation.md`): it ADDS a row for a
        delivery that really happened and never edits or deletes one. The failed
        and held rows already on a seat are left exactly as they are;
        `delivered_coverage` ignores them by state.

        `pages`, `cents` and `documents` are all zero, so the row is invisible to
        the meter twice over: `_DEBITS_SQL` counts only rows with `cents > 0`
        or `pages_debit`, and `created_at` is the REAL delivery date, which puts these rows outside the
        current billing cycle's window entirely. The firm is not billed for
        history being written down.
        """
        payload = validate_covered(covered)
        task_id = _ulid()
        now = _iso_utc()
        # No envelope exists for a delivery that predates this record, and the
        # column is NOT NULL, so the descriptor of the backfill itself is hashed
        # instead. It identifies the historical delivery the same way an
        # envelope digest identifies a request, and it is what makes the
        # idempotency key derivable rather than matched on prose.
        descriptor = digest({"backfill": source, "matter_id": str(matter_id), "delivered_at": delivered_at})
        conn = self._connect()
        try:
            existing = conn.execute(
                "SELECT id FROM medchron_tasks WHERE envelope_digest=? AND state='delivered' LIMIT 1",
                (descriptor,),
            ).fetchone()
            if existing is not None:
                # Idempotent: a re-run corrects the record instead of adding a
                # second history row for the same delivery, so a partial run is
                # safe to repeat.
                task_id = str(existing["id"])
                conn.execute(
                    "UPDATE medchron_tasks SET updated_at=?, created_at=?, matter_number=?, covered_json=? WHERE id=?",
                    (now, delivered_at, str(matter_number), payload, task_id),
                )
            else:
                conn.execute(
                    "INSERT INTO medchron_tasks (id, created_at, updated_at, state, matter_id, matter_number, "
                    "requester, envelope_digest, documents, pages, cents, reason, covered_json) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        task_id,
                        delivered_at,
                        now,
                        "delivered",
                        str(matter_id),
                        str(matter_number),
                        "smd-backfill",
                        descriptor,
                        0,
                        0,
                        0,
                        source,
                        payload,
                    ),
                )
            conn.commit()
            row = conn.execute("SELECT * FROM medchron_tasks WHERE id=?", (task_id,)).fetchone()
        finally:
            conn.close()
        return dict(row)

    def active_duplicate(self, envelope: dict[str, Any]) -> tuple[str, str] | None:
        """``(job_id, state)`` of a task already doing THIS work and not yet
        finished, or None.

        Terminal tasks are deliberately not matched: a delivered package the firm
        wants rebuilt, or a failed one worth retrying, is a legitimate second
        submission. A HELD task is matched, because a resubmission of held work
        would hold again at the same gate and the useful answer is to name the
        task waiting on a decision rather than to queue a twin behind it -- unless
        the hold is SUPERSEDED (a later delivery on the matter) or STALE (past the
        runner's held-task retention, so it cannot resume). Either kind is not work
        in flight, and refusing a fresh request against it strands the request
        (an A&P matter, 2026-10-13; see `_ACTIVE_TWIN_SQL`).

        The state rides along so the refusal can say what is true of THIS task.
        "Already running" reads as reassurance, and saying it about a task that
        stopped hours ago for a spend decision would be the kind of confident
        wrong sentence a person then relays to a client.
        """
        want = work_digest(envelope)
        stale_before = _stale_before()
        conn = self._connect()
        try:
            row = conn.execute(_ACTIVE_TWIN_SQL, (want, *_TERMINAL_ORDERED, stale_before)).fetchone()
        finally:
            conn.close()
        if row is not None:
            return (str(row["id"]), str(row["state"]))
        # 2026-11-19: the same person (surname and date of birth) and kind on
        # this matter is the same request, whatever files it names.
        return medchron_progress.same_person(self, envelope, stale_before)

    def person_cover(self, envelope: dict[str, Any]) -> list[dict[str, Any]]:
        """Per client, the active task already for that person (``medchron_progress``)."""
        return medchron_progress.person_cover(self, envelope, _stale_before())

    def work_twin(self, task_id: str) -> dict[str, Any] | None:
        """Another task carrying THIS task's work that is delivered or still live.

        The refusal a resume needs and `active_duplicate` does not give it
        (ss#2903). That one exempts terminal rows -- deliberately, so a firm may
        resubmit a failed matter -- and is only consulted on submit. But once a
        later task has re-run and DELIVERED the same work, resuming the older
        failed row would upload the package onto a matter that already has it.
        The standing example on the first client seat: two failed rows whose
        third task finished.

        A row with no `work_digest` cannot be compared, so it never matches;
        that fails toward allowing the resume, which is the recoverable side.
        """
        row = self.read(task_id)
        if row is None or not row.get("work_digest"):
            return None
        conn = self._connect()
        try:
            r = conn.execute(
                "SELECT id, state FROM medchron_tasks "
                "WHERE work_digest = ? AND id != ? AND state != 'failed' "
                "ORDER BY created_at DESC LIMIT 1",
                (row["work_digest"], task_id),
            ).fetchone()
            return {"id": str(r["id"]), "state": str(r["state"])} if r is not None else None
        finally:
            conn.close()

    # -- read --------------------------------------------------------------
    def list_recent(self, limit: int = 20) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM medchron_tasks ORDER BY created_at DESC LIMIT ?", (max(1, min(int(limit), 200)),)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def delivered_coverage(self, matter_id: str) -> dict[str, Any] | None:
        """What EVERY delivered chronology on this matter has covered, or None
        when the matter has no delivered row carrying a record.

        Cumulative, not latest, and that is the whole point. A delivery's own
        record covers only the units of that one task (`covered.py` merges across
        a task's units and nothing merges across tasks), so reading the newest row
        alone would tell the second update that the FIRST chronology's documents
        were never covered -- and it would re-read the entire matter, thousands
        of pages against a cycle allowance, on every matter, forever.

        Per document id, the NEWEST delivered row that names it decides covered
        or uncovered (`union_coverage`, which orders rows by `created_at` itself):
        an update replaces the delivered document, so what the newest chronology
        holds is what the firm holds. An id only older rows name keeps its status
        from the newest of them. Within one task `merge_covered` still lets
        `uncovered` win across units, which are parts of one delivery.

        Only `delivered` rows are considered. That is what makes a `failed` or
        `held` row harmless without touching it -- those rows cannot transition
        out of their state (`_ALLOWED_NEXT`), so filtering is the only cleanup
        available, and it is also the correct one: a task that failed covered
        nothing.
        """
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM medchron_tasks WHERE matter_id=? AND state='delivered' ORDER BY created_at ASC",
                (str(matter_id),),
            ).fetchall()
        finally:
            conn.close()
        return union_coverage([dict(r) for r in rows])

    @staticmethod
    def project(row: dict[str, Any]) -> dict[str, Any]:
        """The row as its readers see it, with the covered sets parsed.

        `covered_document_ids` / `uncovered_document_ids` are None (not empty)
        when the row carries no record at all, because "nothing was covered" and
        "nobody wrote down what was covered" lead an update to opposite actions.
        `uncovered_reasons` is the record's `{uncovered id: reason token}`, or
        None for a record written before reasons existed: the Operator words
        why a file went unread from it, and never guesses.
        """
        out = {k: row.get(k) for k in PROJECTION}
        covered, uncovered = parse_covered(row.get("covered_json"))
        out["covered_document_ids"] = covered
        out["uncovered_document_ids"] = uncovered
        out["uncovered_reasons"] = parse_why(row.get("covered_json"))
        return out

    # -- the runner's report ----------------------------------------------
    def _apply(
        self, conn: sqlite3.Connection, task_id: str, cur: sqlite3.Row, state: str, fields: dict[str, Any], now: str
    ) -> None:
        sets = ["state=?", "updated_at=?"]
        vals: list[Any] = [state, now]
        for col in ("documents", "pages", "cents"):
            if col in fields:
                v = fields[col]
                if not isinstance(v, int) or isinstance(v, bool) or v < 0:
                    raise ValueError(f"{col} must be a non-negative int")
                sets.append(f"{col}=?")
                vals.append(v)
        if "reason" in fields:
            sets.append("reason=?")
            vals.append(str(fields["reason"] or "")[:500] or None)
        elif state != cur["state"] and state in REASON_CLEARING:
            # 2026-10-07: a task held at the audit gate was resumed and
            # delivered, and its row still carried the hold's reason. The
            # DELIVER turn read it and told the requester two entries
            # needed attorney review; the delivered document had none.
            # A reason describes the state that wrote it, so moving on
            # without a new one leaves the row with none. The history
            # stays where it belongs: on the earlier state's audit row.
            sets.append("reason=?")
            vals.append(None)
        for col in ("stage", "expected_finish"):
            if col in fields:
                sets.append(f"{col}=?")
                vals.append(medchron_progress.check_note(col, fields[col]))
        sets += pages_debit_sets(fields, state)
        if "folder_id" in fields:
            sets.append("folder_id=?")
            vals.append(str(fields["folder_id"] or "") or None)
        if "covered" in fields:
            sets.append("covered_json=?")
            vals.append(validate_covered(fields["covered"]))
        if "delivery" in fields and isinstance(fields["delivery"], dict):
            sets.append("delivery_json=?")
            vals.append(json.dumps(fields["delivery"], sort_keys=True))
        elif medchron_addition.FIELD in fields:
            # Files SMD added by hand to a delivered chronology: the original record kept whole, the files
            # added under ``additions`` (medchron_addition.py).
            if state != "delivered" or cur["state"] != "delivered":
                raise ValueError("an addition is recorded only on a delivered chronology")
            sets.append("delivery_json=?")
            vals.append(medchron_addition.added(cur["delivery_json"], fields[medchron_addition.FIELD])[0])
        if fields.get(DEBIT_NOW) is True:
            # A workspace task's spend (and, at delivery, its pages) debit the
            # cycle it is recorded in (``medchron_take.debit_now``).
            sets.append("created_at=?")
            vals.append(now)
        vals.append(task_id)
        conn.execute(f"UPDATE medchron_tasks SET {', '.join(sets)} WHERE id=?", vals)  # noqa: S608 - sets holds only the literal 'col=?' fragments built above; values are bound

    def _early(self, task_id: str, state: str, fields: dict[str, Any]) -> dict[str, Any] | None:
        """A stage note, answered without a transition: it never writes
        ``state``, only one UPDATE conditioned on ``state='running'``. The
        heartbeat sends notes while the child runs, and one in flight as the
        task ends (the beat thread is joined with a timeout) would otherwise
        commit after the held or failed record and move the row back to
        running; this ledger takes no write lock before reading the row."""
        if not medchron_progress.is_stage_note(state, fields):
            return None
        return medchron_progress.apply_note(self, task_id, fields)

    def _result(self, row: dict[str, Any], cur: sqlite3.Row, state: str, extra: Any) -> dict[str, Any]:
        """The row after, as it is: this kind's record never carried ``prev_state``."""
        return row


def _stale_before() -> str:
    """The cutoff before which a hold no longer counts as active (``HELD_STALE_AFTER``)."""
    cutoff = datetime.now(UTC) - HELD_STALE_AFTER
    return cutoff.strftime("%Y-%m-%dT%H:%M:%S.") + f"{cutoff.microsecond // 1000:03d}Z"


def now_utc() -> datetime:
    return datetime.now(UTC)
