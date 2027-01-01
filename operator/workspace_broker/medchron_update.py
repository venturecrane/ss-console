"""The update block of a chronology envelope (2026-10-13), split out of
``medchron_ledger`` so that module stays under the size ceiling.

An update INTO the delivered chronology: the named documents go into the
delivered chronology, which comes back as one complete document
(``operator/runners/tasks/tasks/medchron/update/``). The runner's
``tasks.medchron.job.parse_update`` checks the same shape again on the other side.
"""

from __future__ import annotations

import json
import re
from typing import Any

#: The one update kind (tasks/medchron/task.py UPDATE_INTO): the named documents go
#: INTO the delivered chronology, which comes back as one complete document.
UPDATE_INTO = "delivered_chronology"
_FILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")

#: The ``medchron_tasks`` columns added after the table first shipped, each with
#: its own literal statement (no SQL is composed), run by
#: ``MedchronLedger.ensure_schema`` when the column is missing. Here rather than
#: in ``medchron_ledger`` so that module stays under the size ceiling.
ADDED_COLUMNS = (
    ("work_digest", "ALTER TABLE medchron_tasks ADD COLUMN work_digest TEXT"),
    ("covered_json", "ALTER TABLE medchron_tasks ADD COLUMN covered_json TEXT"),
    ("client_keys", "ALTER TABLE medchron_tasks ADD COLUMN client_keys TEXT"),
    # 2026-11-13: the reply-once mark (``work_kind_ledger.ReplyOnce``). Without it a
    # chronology's reply rested on the bound-reply claim alone, and a reply
    # could go out twice. NULL on an older row reads "not yet replied".
    ("reply_sent_at", "ALTER TABLE medchron_tasks ADD COLUMN reply_sent_at TEXT"),
    ("reply_key", "ALTER TABLE medchron_tasks ADD COLUMN reply_key TEXT"),
    # 2026-11-19 (``medchron_progress``): the task's kind (run or update), kept
    # at submit, and the stage the runner last reported with the finish time
    # it expects. NULL on an older row: no kind (the person duplicate rule
    # then leaves it to the work-digest rule), no stage reported yet.
    ("kind", "ALTER TABLE medchron_tasks ADD COLUMN kind TEXT"),
    ("stage", "ALTER TABLE medchron_tasks ADD COLUMN stage TEXT"),
    ("expected_finish", "ALTER TABLE medchron_tasks ADD COLUMN expected_finish TEXT"),
    # 2026-12-02 (``medchron_redo``): the delivered task a redo rebuilds in the
    # current form, kept at submit from root's request only; and, on that
    # delivered row, the redo that replaced it. A superseded row is skipped by
    # every reader of what the firm holds (``_live_deliveries``).
    ("redo_of", "ALTER TABLE medchron_tasks ADD COLUMN redo_of TEXT"),
    ("superseded_by", "ALTER TABLE medchron_tasks ADD COLUMN superseded_by TEXT"),
    # 2026-12-07: a delivery whose pages debit the cycle at any cents, set by the delivery record step on
    # each delivery from then on (``medchron_ledger.PAGES_DEBIT``). 0 on every row recorded before: those
    # count exactly as they did.
    ("pages_debit", "ALTER TABLE medchron_tasks ADD COLUMN pages_debit INTEGER NOT NULL DEFAULT 0"),
)


#: The delivery record's field (and the row's column) saying this delivery's pages debit the cycle at
#: any cents (``medchron_ledger._DEBITS_SQL``). Set on each delivery recorded from 2026-12-07; 0 on every
#: earlier row.
PAGES_DEBIT = "pages_debit"


def pages_debit_sets(fields: dict[str, Any], state: str) -> list[str]:
    """The row's ``SET`` fragment for the flag, when the record carries it. Only the delivery record step sets it,
    and only on the delivered row: a hold or a failure never debits pages without cents."""
    if fields.get(PAGES_DEBIT) is None:
        return []
    if fields[PAGES_DEBIT] is not True or state != "delivered":
        raise ValueError(f"{PAGES_DEBIT} is true, and only on a delivered row")
    return [f"{PAGES_DEBIT}=1"]


def update_block(req: dict[str, Any], env: dict[str, Any]) -> dict[str, Any]:
    """``{"update": {...}}`` for an update into the delivered chronology, ``{}``
    when the request is not one. Checked the way ``tasks.medchron.job.parse_update``
    checks it again: ONE client (a delivered chronology is one client's), the
    documents to read named by id (``selection.include_file_ids``), and the
    delivered document's id when the skill read it off the matter (absent,
    the runner finds the newest one by the firm's own file name)."""
    raw = req.get("update")
    if raw is None:
        return {}
    if not isinstance(raw, dict) or raw.get("into") != UPDATE_INTO:
        raise _error(f"update.into must be {UPDATE_INTO!r}")
    if len(env["units"]) != 1:
        raise _error("an update into a delivered chronology names exactly one client")
    if not (env.get("selection") or {}).get("include_file_ids"):
        raise _error("an update names the documents to read in selection.include_file_ids")
    out: dict[str, Any] = {"into": UPDATE_INTO}
    fid = raw.get("chronology_file_id")
    if fid is not None:
        if not isinstance(fid, str) or not _FILE_ID_RE.match(fid):
            raise _error("update.chronology_file_id must be a document id")
        out["chronology_file_id"] = fid
    return {"update": out}


def _error(msg: str) -> Exception:
    from .medchron_ledger import EnvelopeError

    return EnvelopeError(msg)


#: The shape the agent submits instead, in the words a refusal relays. Shared by
#: the broker's refusal below and the runner's own guard (``stages/listing.py``
#: carries the same sentence), so the agent reads one instruction either way.
UPDATE_SHAPE = (
    'resubmit as an UPDATE: update: {"into": "delivered_chronology", "chronology_file_id": '
    '"<the delivered chronology document id, when read off the matter>"}, with '
    "selection.include_file_ids naming only the documents the delivery did not cover "
    "(medchron_task_status with this matter_id lists covered_document_ids)"
)


def client_keys(env: dict[str, Any]) -> list[str]:
    """The clients an envelope is for, as the runner tells them apart: by
    ``client_name``, which names each client's chronology file
    (``update/locate.name_pattern``, matched case-insensitively, read by
    ``stages/listing.py`` and the update's locator alike). Sorted, unique."""
    return sorted({" ".join(str(u.get("client_name") or "").split()).lower() for u in env.get("units") or []} - {""})


def delivered_refusal(env: dict[str, Any], delivered_count: Any, redo_target: Any = None) -> str | None:
    """A prose refusal when a RUN or a plain append (named ids, no ``update``
    block) is asked for a client who already holds a delivered chronology on
    the matter; None when the envelope may queue (2026-10-13: a "full
    chronology" ask on a client matter that already held one, queued as a
    full run).

    PER CLIENT, not per matter (2026-10-17). A joint matter holds one
    chronology per client, and the runner's own guard looks for THIS task's
    clients' files only, so client A's delivery must not refuse client B's
    first chronology. A ledger row that records no clients (written before
    the column, or a backfill) counts for every client: unknown is never none.

    Only the ledger's own delivery record is read here; the broker holds no
    practice-management session, so a chronology delivered before the ledger
    existed (and never backfilled) is caught by the runner's ``list_matter``
    guard, before any paid stage, from the matter's own file listing.

    ``delivered_count`` is the ledger's reader. If it raises, this refuses with
    its own reason: whether the matter holds a delivery could not be read, and
    "could not look" must never queue as "none".

    A REDO (``redo_of``, set by root only: ``medchron_redo``) is the one RUN a
    delivered matter takes: ``redo_target`` returns None when ``redo_of`` names
    a delivered, not superseded row for this matter and these clients, and the
    refusal otherwise. With no ``redo_target`` a redo is refused."""
    if "update" in env:
        return None
    if env.get("redo_of"):
        if redo_target is None:
            return "a redo cannot be checked against the delivered record here; nothing was queued"
        return redo_target(env)
    matter_id = env["matter"]["id"]
    try:
        count = int(delivered_count(matter_id, client_keys(env)))
    except Exception as exc:  # noqa: BLE001 - any read failure refuses, named
        return (
            f"whether matter {env['matter']['number']} holds a delivered chronology could not be "
            f"read ({type(exc).__name__}), so nothing was queued: a run on a matter that already has one "
            "re-reads and bills the whole file. Ask again once the record reads; nothing is needed from the firm"
        )
    if count <= 0:
        return None
    kind = "an append of named documents" if (env.get("selection") or {}).get("include_file_ids") else "a full run"
    return (
        f"matter {env['matter']['number']} already holds a delivered chronology, so this request is an "
        f"update into it, not {kind}; nothing was queued and nothing was charged. To bring it current, " + UPDATE_SHAPE
    )


def delivered_count(ledger: Any, matter_id: str, clients: list[str]) -> int:
    """How many chronologies the ledger records as delivered on the matter for
    any of ``clients`` (``client_keys``), record or not (``delivered_coverage``
    needs a coverage record; this asks only whether a delivery happened). A
    row with no recorded clients counts. Here rather than on ``MedchronLedger``
    so that module stays under the size ceiling. A read failure RAISES (a
    corrupt ``client_keys`` included): the caller refuses on it, because
    "could not look" must never read as "none"."""
    conn = ledger._connect()
    try:
        rows = conn.execute(
            "SELECT client_keys FROM medchron_tasks WHERE matter_id=? AND state='delivered'", (str(matter_id),)
        ).fetchall()
    finally:
        conn.close()
    wanted = set(clients)
    return sum(1 for (raw,) in rows if raw is None or wanted & set(json.loads(raw)))


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _live_deliveries(ledger: Any, matter_id: str) -> list[dict[str, Any]]:
    """Each delivered row's ``delivery_json`` on the matter, parsed, oldest
    first, leaving out a row a redo superseded (``superseded_by``, 2026-12-02):
    the firm's chronology is the redo's, and a later update is never matched
    against the document it replaced. Rows whose record is not an object are
    left out. The one row filter every delivered-record reader here shares."""
    conn = ledger._connect()
    try:
        rows = conn.execute(
            "SELECT delivery_json FROM medchron_tasks WHERE matter_id=? AND state='delivered' "
            "AND superseded_by IS NULL ORDER BY created_at ASC",
            (str(matter_id),),
        ).fetchall()
    finally:
        conn.close()
    out: list[dict[str, Any]] = []
    for (raw,) in rows:
        try:
            delivery = json.loads(raw) if raw else None
        except ValueError:
            continue
        if isinstance(delivery, dict):
            out.append(delivery)
    return out


def delivered_cited(ledger: Any, matter_id: str) -> dict[str, dict[str, str]]:
    """``{unit: {file id: sha256}}``: every source file a delivered chronology
    on the matter cites, from each delivered row's ``delivery.cited_sources``
    (``tasks.medchron.covered.delivered_cited``), oldest row first so a newer
    hash for the same id wins. Ids and hashes only, never a document.

    WHY (2026-11-06). An update recognised a cited source the firm already
    holds by reading the delivered task's dir, and retention wipes that dir 72
    hours after delivery: on a client seat an update requested later
    recognised none of the cited files it re-pulled, and would have filed
    them again as new exhibits. The ledger row outlives the dir, so the
    broker hands its record to the update (``cited_block``)."""
    out: dict[str, dict[str, str]] = {}
    for delivery in _live_deliveries(ledger, matter_id):
        cited = delivery.get("cited_sources")
        for unit, files in (cited if isinstance(cited, dict) else {}).items():
            if isinstance(files, dict):
                kept = {str(k): str(v) for k, v in files.items() if _SHA256_RE.match(str(v))}
                out.setdefault(str(unit), {}).update(kept)
    return {u: f for u, f in out.items() if f}


def delivered_files(ledger: Any, matter_id: str) -> dict[str, str]:
    """``{file id: sha256}``: every file a delivered task on the matter filed and
    proved by hash (each delivered row's ``delivery.files``), oldest row first
    so a newer hash for the same id wins. Ids and hashes only.

    WHY (2026-11-17). An update that refreshes the billing worksheet, the
    records review or the review notes retires the delivered copy only when it
    is still the file SMD filed: a copy the firm edited since is left in the
    folder. The delivered task dir that knew those hashes is wiped 72 hours
    after delivery; the ledger row is not."""
    out: dict[str, str] = {}
    for delivery in _live_deliveries(ledger, matter_id):
        files = delivery.get("files")
        for f in files if isinstance(files, list) else []:
            if isinstance(f, dict) and f.get("file_id") and _SHA256_RE.match(str(f.get("sha256") or "")):
                out[str(f["file_id"])] = str(f["sha256"])
    return out


#: The admin-pages forms a delivered chronology can be in (the runner's
#: ``medchron.config.ADMIN_PAGES_FORMS``).
_FORMS = ("include", "omit")


def delivered_forms(ledger: Any, matter_id: str) -> dict[str, str]:
    """``{unit: "include" | "omit"}``: the admin-pages form each delivered
    chronology on the matter was written in (each delivered row's
    ``delivery.admin_pages``), read from the same rows ``delivered_files``
    reads, oldest first so the newest delivered row for a unit wins. A row
    that records no form names none (the unit reads as `include`, the only
    form written before 2026-12-02).

    WHY (2026-12-02). An update writes its new entries in the form of the
    chronology it goes into; read from a sentence in the delivered document,
    a firm's edit of that sentence would flip it. The ledger row is not
    edited by the firm and outlives the task dir. A row a redo superseded is
    not read (``_live_deliveries``): the redo's form is the one the firm holds."""
    out: dict[str, str] = {}
    for delivery in _live_deliveries(ledger, matter_id):
        forms = delivery.get("admin_pages")
        for unit, form in (forms if isinstance(forms, dict) else {}).items():
            if form in _FORMS:
                out[str(unit)] = str(form)
    return out


def cited_block(ledger: Any, env: dict[str, Any]) -> dict[str, Any]:
    """``{"delivered_cited": ..., "delivered_files": ...}`` for an UPDATE
    envelope whose matter has delivered rows recording them, ``{}``
    otherwise. Outside the work digest (``medchron_ledger._WORK_KEYS``): it is
    what the broker knew when it queued the work, not the work asked for."""
    if "update" not in env:
        return {}
    out: dict[str, Any] = {}
    cited = delivered_cited(ledger, env["matter"]["id"])
    if cited:
        out["delivered_cited"] = cited
    files = delivered_files(ledger, env["matter"]["id"])
    if files:
        out["delivered_files"] = files
    forms = delivered_forms(ledger, env["matter"]["id"])
    if forms:
        out["delivered_forms"] = forms
    clients = matter_clients(ledger, env["matter"]["id"])
    if clients:
        out["matter_clients"] = clients
    return out


def matter_clients(ledger: Any, matter_id: str) -> list[dict[str, str]]:
    """Every client a delivered chronology on the matter was for, by name,
    surname and folder prefix, never a date of birth (2026-11-17). An update
    for one client of a joint matter is a one-unit task; without the other
    clients' folder rules its billing refresh read the other client's ledgers
    as this client's (``tasks.stages.billing_update``)."""
    from .medchron_identity import delivered_clients

    out = []
    for c in delivered_clients(ledger, matter_id):
        row = {k: str(c[k]) for k in ("client_name", "surname", "folder_prefix") if c.get(k)}
        if row.get("client_name"):
            out.append(row)
    return out
