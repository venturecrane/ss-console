"""A REDO of a delivered chronology in the current form (2026-12-02).

WHY. A firm's delivered chronology was written in a form we have since changed
(each visit written once). The firm keeps the document it has;
SMD may rebuild it in the new form. Before this a RUN on a matter that already
holds a delivered chronology was refused (``medchron_update.delivered_refusal``,
the runner's ``list_matter`` guard), and a delivered job cannot be resumed, so
there was no way to do it safely.

THE RULES, each held here or at the call sites named:

* Only ROOT sets ``redo_of`` (``python -m jobs.medchron.redo_form``, a person's
  act with ``--by`` and ``--source``). The agent's submit path is refused
  outright (``refusal_for_caller``): a redo is not something a client
  conversation can ask the Operator for.
* ``redo_of`` must name a DELIVERED row, not already superseded, for the same
  matter and the same clients (``target_refusal``).
* The envelope is the delivered job's, rebuilt from the ledger, never from a
  job dir the runner wipes 72 hours after delivery: the matter, requester and
  request thread from the row, the units from ``medchron_job_units``, the rest
  of the work from ``medchron_job_work`` (kept at every submit from this
  release on). For a job submitted before that, root hands the rest from the
  old job's own envelope (or a saved copy) and the matter and clients must
  agree with the row. The request thread is the same, so the delivery reply
  lands in the firm's original thread (``reply_binding``).
* Only the NEWEST live delivered row for those clients, and only a full run
  (never an update or a run on named files).
* NOT charged to the firm's cycle page allowance. While it runs, the metering
  read gives it the delivered job's pages as headroom (``headroom``; nothing
  written). At its delivery one page credit brings its work group's credit up
  to the group's debited pages (``medchron_credits``, the mechanism the console
  already nets out), so a retried or twice-recorded delivery never credits
  twice. The cents stay on the row: SMD's spend budget and the per-job cap
  count them. ``redo_of`` is written in the row's INSERT, before the queue
  file exists.
* On the redo's delivery every live delivered row for the same matter and
  clients is marked ``superseded_by`` the redo, so every reader of what the
  firm holds reads only the new chronology (``medchron_update._live_deliveries``).
* The reply is one fixed sentence with the page counts of both documents
  (``delivered_matter`` ``redo``), measured by code: the old document by
  ``redo_form`` before submit (its bytes checked against the delivered row's
  file hashes here), the new one by the job's render stage.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .medchron_update import client_keys

#: A job id (a ULID), as the runner's ``medchron/job.py`` reads ``redo_of``.
_JOB_ID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
#: The work fields kept at submit for a later redo. Not ``units`` (kept by
#: ``medchron_identity``) and never who asked (the ledger row keeps that).
_WORK = ("incident", "injuries", "selection")

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS medchron_job_work ("
    "job_id TEXT PRIMARY KEY, "
    "matter_id TEXT NOT NULL, "
    "work_json TEXT NOT NULL"
    ")"
)


#: Every redo refusal's reason leads with ``redo_refused:<code>: `` (a code
#: a reader can count; the words after it are for a person).
CODE = "redo_refused"


class RedoRefused(ValueError):
    """The redo cannot be queued; the message leads with its code, then says
    why in words a person reads."""

    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{CODE}:{code}: {why}")


def _ensure(conn: Any) -> None:
    conn.execute(CREATE_SQL)


def remember_work(ledger: Any, job_id: str, envelope: dict[str, Any]) -> None:
    """Keep the queued envelope's work against its job id (every submit)."""
    work = {k: envelope[k] for k in _WORK if k in envelope}
    work["title"] = str((envelope.get("matter") or {}).get("title") or "")
    conn = ledger._connect()
    try:
        _ensure(conn)
        conn.execute(
            "INSERT OR REPLACE INTO medchron_job_work (job_id, matter_id, work_json) VALUES (?,?,?)",
            (str(job_id), str(envelope["matter"]["id"]), json.dumps(work, sort_keys=True)),
        )
        conn.commit()
    finally:
        conn.close()


def _kept(ledger: Any, table: str, job_id: str) -> Any:
    """The JSON kept for ``job_id`` in ``work`` or ``units``, or None."""
    from .medchron_identity import ensure as ensure_units

    sql = {
        "work": "SELECT work_json FROM medchron_job_work WHERE job_id=?",
        "units": "SELECT units_json FROM medchron_job_units WHERE job_id=?",
    }[table]
    conn = ledger._connect()
    try:
        _ensure(conn)
        ensure_units(conn)
        conn.commit()
        row = conn.execute(sql, (str(job_id),)).fetchone()
    finally:
        conn.close()
    return json.loads(row[0]) if row is not None else None


# -- who may ask, and what is asked -------------------------------------------


def refusal_for_caller(request: dict[str, Any], peer_uid: int | None) -> str | None:
    """A redo from anyone but root is refused (the agent never sets one)."""
    given = request.get("envelope")
    env: dict[str, Any] = given if isinstance(given, dict) else {}
    asked = "redo" in request or "redo_of" in env or "redo_pages_before" in env
    if asked and peer_uid != 0:
        return "redo_refused:not_root: a redo of a delivered chronology is SMD's act on the seat, never a submission; nothing was queued"
    return None


def parse(request: dict[str, Any]) -> dict[str, Any] | None:
    """Root's ``redo`` block, checked, or None when the request is not a redo."""
    raw = request.get("redo")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise RedoRefused("bad_request", "redo must be an object")
    of = str(raw.get("of") or "")
    if not _JOB_ID_RE.match(of):
        raise RedoRefused("bad_request", "redo.of must name the delivered job by its id")
    by, why = str(raw.get("by") or "").strip(), str(raw.get("why") or "").strip()
    if not by or not why:
        raise RedoRefused("bad_request", "redo.by (who asked) and redo.why (the reason) are both required")
    before = raw.get("pages_before")
    if not isinstance(before, int) or isinstance(before, bool) or before <= 0:
        raise RedoRefused("bad_request", "redo.pages_before must be the delivered document's page count, measured")
    sha = str(raw.get("old_sha256") or "")
    if not _SHA_RE.match(sha):
        raise RedoRefused(
            "bad_request", "redo.old_sha256 must be the sha256 of the delivered document that was measured"
        )
    return {"of": of, "by": by[:120], "why": why[:500], "pages_before": before, "old_sha256": sha}


def raw_envelope(ledger: Any, redo: dict[str, Any] | None, given: dict[str, Any]) -> dict[str, Any]:
    """The submit's unvalidated envelope: ``given`` for an ordinary submit; for
    a redo, the delivered job's (``envelope``) with root's ``cap_usd``."""
    if redo is None:
        return given
    return {**envelope(ledger, redo, given), "cap_usd": given.get("cap_usd")}


def mark(validated: dict[str, Any], redo: dict[str, Any] | None) -> dict[str, Any]:
    """The validated envelope, carrying ``redo_of`` and the old page count for a redo."""
    if redo is None:
        return validated
    return {**validated, "redo_of": redo["of"], "redo_pages_before": redo["pages_before"]}


def envelope(ledger: Any, redo: dict[str, Any], given: dict[str, Any]) -> dict[str, Any]:
    """The delivered job's envelope, rebuilt from the ledger, as an unvalidated
    request (``validate_envelope`` checks it next). ``given`` is what root read
    off the old job (its envelope.json or a saved copy); it fills only what the
    ledger never kept, and must agree with the row where both speak."""
    row = ledger.read(redo["of"])
    if row is None:
        raise RedoRefused("not_delivered", f"no such job {redo['of']}; nothing was queued")
    matter = dict(given.get("matter") or {}) if isinstance(given.get("matter"), dict) else {}
    if matter.get("id") is not None and str(matter["id"]) != str(row["matter_id"]):
        raise RedoRefused(
            "other_client", "the envelope given names another matter than the delivered job; nothing was queued"
        )
    units = _kept(ledger, "units", redo["of"]) or given.get("units")
    work = _kept(ledger, "work", redo["of"]) or {
        **{k: given[k] for k in _WORK if k in given},
        "title": str(matter.get("title") or ""),
    }
    if not isinstance(units, list) or len(units) != 1:
        raise RedoRefused(
            "other_client", "a redo rebuilds one client's chronology; this job's units are not on record as one"
        )
    if not isinstance(work.get("incident"), dict):
        raise RedoRefused(
            "bad_request",
            "the delivered job's incident date is not on record; pass its envelope (--envelope) to redo it",
        )
    out: dict[str, Any] = {
        "matter": {"id": row["matter_id"], "number": row["matter_number"], "title": work.get("title") or ""},
        "units": units,
        **{k: work[k] for k in _WORK if k in work},
        "requested_by": row.get("requester"),
        "request_ref": row.get("request_ref"),
    }
    keys = json.loads(row["client_keys"]) if row.get("client_keys") else None
    if keys is None or client_keys(out) != sorted(keys):
        raise RedoRefused("other_client", "the clients on record differ from the delivered job's; nothing was queued")
    return out


def _live_rows(ledger: Any, matter_id: str, keys_json: str) -> list[str]:
    """Ids of the matter's live (delivered, not superseded) rows for exactly
    these clients, newest first."""
    conn = ledger._connect()
    try:
        rows = conn.execute(
            "SELECT id FROM medchron_jobs WHERE matter_id=? AND state='delivered' AND superseded_by IS NULL "
            "AND client_keys=? ORDER BY created_at DESC, id DESC",
            (str(matter_id), keys_json),
        ).fetchall()
    finally:
        conn.close()
    return [str(r[0]) for r in rows]


def target_refusal(ledger: Any, redo: dict[str, Any]) -> Any:
    """``delivered_refusal``'s check for a redo: None when ``redo_of`` names
    the NEWEST live delivered row for the same matter and clients, a full run
    (never an update, never a run pinned to named files), whose delivered
    files include the measured document; the refusal otherwise. The newest:
    an older row's document is not what the firm holds now, and the redo
    supersedes every live row for those clients."""

    def check(env: dict[str, Any]) -> str | None:
        row = ledger.read(str(env.get("redo_of") or ""))
        if row is None or row.get("state") != "delivered":
            return "redo_refused:not_delivered: a redo names a delivered chronology, and this job is not one; nothing was queued"
        if row.get("superseded_by"):
            return f"redo_refused:superseded: job {row['id']} was already redone by job {row['superseded_by']}; redo that one instead"
        if str(row["matter_id"]) != str(env["matter"]["id"]):
            return "redo_refused:other_client: the job named for the redo is on another matter; nothing was queued"
        keys = json.loads(row["client_keys"]) if row.get("client_keys") else None
        if keys is None or sorted(keys) != client_keys(env):
            return "redo_refused:other_client: the job named for the redo is for other clients (or none on record); nothing was queued"
        if row.get("kind") == "update" or (env.get("selection") or {}).get("include_file_ids"):
            return (
                "redo_refused:update_row: the job named for the redo was an update or a run on named files, not the whole "
                "chronology; nothing was queued"
            )
        newest = _live_rows(ledger, row["matter_id"], row["client_keys"])
        if newest[:1] != [row["id"]]:
            return f"redo_refused:not_newest: job {newest[0]} is the newest chronology delivered for these clients; redo that one instead"
        try:
            files = (json.loads(row.get("delivery_json") or "{}") or {}).get("files") or []
        except ValueError:
            files = []
        if redo["old_sha256"] not in {str(f.get("sha256")) for f in files if isinstance(f, dict)}:
            return "redo_refused:not_delivered: the document measured is not one the delivered job filed (its bytes differ); nothing was queued"
        return None

    return check


# -- metering, and at delivery ---------------------------------------------------


def headroom(ledger: Any, job_id: str) -> int:
    """The pages a redo may read without touching the firm's allowance while
    it runs: the delivered job's pages (0 for any other job). Nothing is
    written; the credit is written once, at the redo's delivery."""
    row = ledger.read(job_id) or {}
    if not row.get("redo_of"):
        return 0
    return int((ledger.read(str(row["redo_of"])) or {}).get("pages") or 0)


def _group_pages(ledger: Any, job_id: str) -> int:
    """The work group's debited pages (``debits`` takes the group's MAX)."""
    conn = ledger._connect()
    try:
        got = conn.execute(
            "SELECT COALESCE(MAX(g.pages), 0) FROM medchron_jobs g WHERE COALESCE(g.work_digest, g.id) IN "
            "(SELECT COALESCE(j.work_digest, j.id) FROM medchron_jobs j WHERE j.id = ?)",
            (job_id,),
        ).fetchone()
    finally:
        conn.close()
    return int(got[0] or 0)


def on_delivered(ledger: Any, row: dict[str, Any], audit: Any) -> dict[str, Any] | None:
    """At the redo's delivery: every live delivered row for the same matter and
    clients is superseded by it, and its work group's pages are credited so the
    firm's allowance is not charged (audited). The credit is the group's
    debited pages less every page already credited to the group, so a
    delivery recorded twice, or a retried redo of the same work, never credits
    twice. Returns what was done, None for a row that is not a redo."""
    old = row.get("redo_of")
    if not old:
        return None
    conn = ledger._connect()
    try:
        cur = conn.execute(
            "UPDATE medchron_jobs SET superseded_by=? WHERE matter_id=? AND client_keys=? AND state='delivered' "
            "AND superseded_by IS NULL AND id != ?",
            (row["id"], row["matter_id"], row["client_keys"], row["id"]),
        )
        conn.commit()
        superseded = cur.rowcount
    finally:
        conn.close()
    short = _group_pages(ledger, row["id"]) - ledger.job_credited_pages(row["id"])
    if short > 0:
        why = f"redo of delivered chronology {old} in the current form, not charged"
        credit = ledger.add_credit(pages=short, by="smd redo", why=why, job_id=row["id"])
        meta = {"credit_id": credit["id"], "pages": credit["pages"], "by": "smd redo", "job_id": row["id"]}
        audit("MEDCHRON_ALLOWANCE_CREDITED", meta, row["matter_id"])
    return {"redo_of": old, "superseded": superseded}


__all__ = [
    "RedoRefused",
    "envelope",
    "headroom",
    "mark",
    "on_delivered",
    "parse",
    "raw_envelope",
    "refusal_for_caller",
    "remember_work",
    "target_refusal",
]
