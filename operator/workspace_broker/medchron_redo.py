"""A REDO of a delivered chronology in the current form (2026-12-02).

WHY. A firm's delivered chronology was written in a form we have since changed
(each visit written once). The firm keeps the document it has;
SMD may rebuild it in the new form. Before this a RUN on a matter that already
holds a delivered chronology was refused (``medchron_update.delivered_refusal``,
the runner's ``list_matter`` guard), and a delivered task cannot be resumed, so
there was no way to do it safely.

THE RULES, each held here or at the call sites named:

* Only ROOT sets ``redo_of`` (``python -m tasks.medchron.redo_form``, a person's
  act with ``--by`` and ``--source``). The agent's submit path is refused
  outright (``refusal_for_caller``): a redo is not something a client
  conversation can ask the Operator for.
* ``redo_of`` must name a DELIVERED row, not already superseded, for the same
  matter and the same clients (``target_refusal``).
* The envelope is the delivered task's, rebuilt from the ledger, never from a
  task dir the runner wipes 72 hours after delivery: the matter, requester and
  request thread from the row, the units from ``medchron_task_units``, the rest
  of the work from ``medchron_task_work`` (kept at every submit from this
  release on). For a task submitted before that, root hands the rest from the
  old task's own envelope (or a saved copy) and the matter and clients must
  agree with the row. The request thread is the same, so the delivery reply
  lands in the firm's original thread (``reply_binding``).
* Only the NEWEST live delivered row for those clients, and only a full run
  (never an update or a run on named files).
* NOT charged to the firm's cycle page allowance. A row with ``redo_of`` set
  counts no pages and no documents in the allowance's debit from its submit
  on, whatever its ending (``medchron_ledger._DEBITS_SQL``; the console
  reads the same column). While it runs, the metering read gives it the
  delivered task's pages as headroom (``headroom``; nothing written), so a
  spent cycle does not stop it. The cents stay on the row: SMD's spend
  budget and the per-task cap count them. ``redo_of`` is written in the row's
  INSERT, before the queue file exists.
* One redo of a delivered task at a time (``target_refusal``, ``in_flight``).
  Its saved work is staged under a token the redo's own envelope names
  (``redo_staging``), so a second ``redo_form`` never touches a queued
  redo's staging.
* On the redo's delivery every live delivered row for the same matter and
  clients created at or before the row it rebuilds is marked
  ``superseded_by`` the redo, so every reader of what the firm holds reads
  only the new chronology (``medchron_update._live_deliveries``). A row
  delivered after it is never superseded: the runner holds a redo when one
  exists (``newer_delivery``, read at every run start), and this is the
  backstop for one delivered while the redo ran.
* The reply is one fixed sentence with the page counts of both documents
  (``delivered_matter`` ``redo``), measured by code: the old document by
  ``redo_form`` before submit (its bytes checked against the delivered row's
  file hashes here), the new one by the task's render stage.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .medchron_coverage import parse_covered
from . import medchron_redo_handled
from .medchron_update import client_keys

#: A task id (a ULID), as the runner's ``medchron/task.py`` reads ``redo_of``.
_TASK_ID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
#: The staging token ``redo_form`` names the saved work by (the runner's
#: ``redo_seed.staging``): one directory name, never a path.
_TOKEN_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_-]{7,79}$")
#: The work fields kept at submit for a later redo. Not ``units`` (kept by
#: ``medchron_identity``) and never who asked (the ledger row keeps that).
_WORK = ("incident", "injuries", "selection")

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS medchron_task_work ("
    "task_id TEXT PRIMARY KEY, "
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


def remember_work(ledger: Any, task_id: str, envelope: dict[str, Any], redo: dict[str, Any] | None = None) -> None:
    """Keep the queued envelope's work against its task id (every submit), and
    a queued redo's handled marks (``medchron_redo_handled``)."""
    if redo is not None:
        medchron_redo_handled.record(ledger, redo, task_id)
    work = {k: envelope[k] for k in _WORK if k in envelope}
    work["title"] = str((envelope.get("matter") or {}).get("title") or "")
    conn = ledger._connect()
    try:
        _ensure(conn)
        conn.execute(
            "INSERT OR REPLACE INTO medchron_task_work (task_id, matter_id, work_json) VALUES (?,?,?)",
            (str(task_id), str(envelope["matter"]["id"]), json.dumps(work, sort_keys=True)),
        )
        conn.commit()
    finally:
        conn.close()


def _kept(ledger: Any, table: str, task_id: str) -> Any:
    """The JSON kept for ``job_id`` in ``work`` or ``units``, or None."""
    from .medchron_identity import ensure as ensure_units

    sql = {
        "work": "SELECT work_json FROM medchron_task_work WHERE task_id=?",
        "units": "SELECT units_json FROM medchron_task_units WHERE task_id=?",
    }[table]
    conn = ledger._connect()
    try:
        _ensure(conn)
        ensure_units(conn)
        conn.commit()
        row = conn.execute(sql, (str(task_id),)).fetchone()
    finally:
        conn.close()
    return json.loads(row[0]) if row is not None else None


# -- who may ask, and what is asked -------------------------------------------


def refusal_for_caller(request: dict[str, Any], peer_uid: int | None) -> str | None:
    """A redo from anyone but root is refused (the agent never sets one)."""
    given = request.get("envelope")
    env: dict[str, Any] = given if isinstance(given, dict) else {}
    asked = any(k in env for k in ("redo_of", "redo_pages_before", "redo_hold_before_file")) or "redo" in request
    if asked and peer_uid != 0:
        return "redo_refused:not_root: a redo of a delivered chronology is SMD's act on the seat, never a submission; nothing was queued"
    return None


def not_queued(refusal: str | None, envelope: dict[str, Any]) -> dict[str, Any]:
    """The submit's answer when nothing is queued: the refusal, or for a
    redo's check-only submit, ``checked`` with the request email the verb
    table's wrapper resolves (``verbs._medchron``, ``reply_binding``)."""
    if refusal is not None:
        return {"ok": True, "accepted": False, "reason": refusal}
    return {
        "ok": True,
        "accepted": False,
        "checked": True,
        "request_ref": envelope.get("request_ref"),
        "requested_by": envelope.get("requested_by"),
    }


def parse(request: dict[str, Any]) -> dict[str, Any] | None:
    """Root's ``redo`` block, checked, or None when the request is not a redo."""
    raw = request.get("redo")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise RedoRefused("bad_request", "redo must be an object")
    of = str(raw.get("of") or "")
    if not _TASK_ID_RE.match(of):
        raise RedoRefused("bad_request", "redo.of must name the delivered task by its id")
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
    staging = str(raw.get("staging") or "")
    if not _TOKEN_RE.match(staging):
        raise RedoRefused("bad_request", "redo.staging must name the staged saved work (a token, not a path)")
    handled = raw.get("handled", [])
    if not isinstance(handled, list) or not all(isinstance(h, str) and _TASK_ID_RE.match(h) for h in handled):
        raise RedoRefused("bad_request", "redo.handled must list failed redo tasks by their ids")
    check_only = raw.get("check_only", False)
    if not isinstance(check_only, bool):
        raise RedoRefused("bad_request", "redo.check_only must be true or false")
    hold = raw.get("hold_before_file", False)
    if not isinstance(hold, bool):
        raise RedoRefused("bad_request", "redo.hold_before_file must be true or false")
    dates = raw.get("incident_dates", [])
    if not isinstance(dates, list) or not all(isinstance(d, str) and _DATE_RE.match(d) for d in dates):
        raise RedoRefused("bad_request", "redo.incident_dates must list YYYY-MM-DD dates")
    return {
        "of": of,
        "by": by[:120],
        "why": why[:500],
        "pages_before": before,
        "old_sha256": sha,
        "staging": staging,
        "handled": list(dict.fromkeys(handled)),
        "check_only": check_only,
        "incident_dates": sorted(set(dates)),
        "hold_before_file": hold,
    }


def raw_envelope(ledger: Any, redo: dict[str, Any] | None, given: dict[str, Any]) -> dict[str, Any]:
    """The submit's unvalidated envelope: ``given`` for an ordinary submit; for
    a redo, the delivered task's (``envelope``) with root's ``cap_usd``."""
    if redo is None:
        return given
    return {**envelope(ledger, redo, given), "cap_usd": given.get("cap_usd")}


def mark(validated: dict[str, Any], redo: dict[str, Any] | None) -> dict[str, Any]:
    """The validated envelope, carrying ``redo_of`` and the old page count for a redo."""
    if redo is None:
        return validated
    return {
        **validated,
        "redo_of": redo["of"],
        "redo_pages_before": redo["pages_before"],
        "redo_staging": redo["staging"],
        "redo_by": redo["by"],
        "redo_why": redo["why"],
        # SMD adds to the rendered, reviewed redo before it files (``redo_release``).
        **({"redo_hold_before_file": True} if redo.get("hold_before_file") else {}),
    }


def audit_meta(envelope: dict[str, Any]) -> dict[str, Any]:
    """A redo's SUBMITTED audit fields: SMD asked, by name and reason, never
    the attorney whose thread the reply lands in. {} for any other task."""
    if not envelope.get("redo_of"):
        return {}
    return {
        "redo_of": envelope["redo_of"],
        "requested_by": f"SMD ({envelope.get('redo_by')})",
        "redo_by": envelope.get("redo_by"),
        "redo_why": envelope.get("redo_why"),
    }


def envelope(ledger: Any, redo: dict[str, Any], given: dict[str, Any]) -> dict[str, Any]:
    """The delivered task's envelope, rebuilt from the ledger, as an unvalidated
    request (``validate_envelope`` checks it next). ``given`` is what root read
    off the old task (its envelope.json or a saved copy); it fills only what the
    ledger never kept, and must agree with the row where both speak."""
    row = ledger.read(redo["of"])
    if row is None:
        raise RedoRefused("not_delivered", f"no such task {redo['of']}; nothing was queued")
    matter = dict(given.get("matter") or {}) if isinstance(given.get("matter"), dict) else {}
    if matter.get("id") is not None and str(matter["id"]) != str(row["matter_id"]):
        raise RedoRefused(
            "other_client", "the envelope given names another matter than the delivered task; nothing was queued"
        )
    units = _kept(ledger, "units", redo["of"]) or given.get("units")
    work = _kept(ledger, "work", redo["of"]) or {
        **{k: given[k] for k in _WORK if k in given},
        "title": str(matter.get("title") or ""),
    }
    if not isinstance(units, list) or len(units) != 1:
        raise RedoRefused(
            "other_client", "a redo rebuilds one client's chronology; this task's units are not on record as one"
        )
    if not isinstance(work.get("incident"), dict):
        raise RedoRefused(
            "bad_request",
            "the delivered task's incident date is not on record; pass its envelope (--envelope) to redo it",
        )
    if redo.get("incident_dates"):
        # Root's other incident dates (``redo_form --incident-date``) join the
        # delivered task's own: a redo corrects the claim, never narrows it.
        inc = dict(work["incident"])
        inc["dates"] = sorted({*(str(d) for d in inc.get("dates") or []), *redo["incident_dates"]})
        work = {**work, "incident": inc}
    out: dict[str, Any] = {
        "matter": {"id": row["matter_id"], "number": row["matter_number"], "title": work.get("title") or ""},
        "units": units,
        **{k: work[k] for k in _WORK if k in work},
        "requested_by": row.get("requester"),
        "request_ref": row.get("request_ref"),
    }
    keys = json.loads(row["client_keys"]) if row.get("client_keys") else None
    if keys is None or client_keys(out) != sorted(keys):
        raise RedoRefused("other_client", "the clients on record differ from the delivered task's; nothing was queued")
    return out


def _live_rows(ledger: Any, matter_id: str, keys_json: str) -> list[str]:
    """Ids of the matter's live (delivered, not superseded) rows for exactly
    these clients, newest first."""
    conn = ledger._connect()
    try:
        rows = conn.execute(
            "SELECT id FROM medchron_tasks WHERE matter_id=? AND state='delivered' AND superseded_by IS NULL "
            "AND client_keys=? ORDER BY created_at DESC, id DESC",
            (str(matter_id), keys_json),
        ).fetchall()
    finally:
        conn.close()
    return [str(r[0]) for r in rows]


#: The newest unfinished (submitted, running or held) update, or redo, on a matter.
_ACTIVE_SQL = {
    "update": "SELECT id FROM medchron_tasks WHERE matter_id=? AND state IN ('submitted', 'running', 'held') "
    "AND kind='update' ORDER BY created_at DESC LIMIT 1",
    "redo": "SELECT id FROM medchron_tasks WHERE matter_id=? AND state IN ('submitted', 'running', 'held') "
    "AND redo_of IS NOT NULL ORDER BY created_at DESC LIMIT 1",
}


def _active(ledger: Any, matter_id: str, which: str) -> str | None:
    """The newest unfinished ``which`` ("update" or "redo") on the matter, or None."""
    conn = ledger._connect()
    try:
        got = conn.execute(_ACTIVE_SQL[which], (str(matter_id),)).fetchone()
    finally:
        conn.close()
    return str(got[0]) if got is not None else None


def update_refusal(ledger: Any, env: dict[str, Any]) -> str | None:
    """For an UPDATE submit: one live chronology per client, so an update
    waits while a redo of the matter is unfinished; and a chronology it names
    by id must be one a live (not superseded) delivered row filed, when the
    matter has any on record (``medchron_update.delivered_files``)."""
    if "update" not in env:
        return None
    from .medchron_update import delivered_files

    busy = _active(ledger, env["matter"]["id"], "redo")
    if busy is not None:
        return (
            f"task {busy} is redoing the chronology on this matter and is not finished; an update waits for it, "
            "so nothing was queued"
        )
    fid = (env.get("update") or {}).get("chronology_file_id")
    files = delivered_files(ledger, env["matter"]["id"])
    if fid and files and str(fid) not in files:
        return (
            f"the chronology named for the update ({fid}) is not the one the firm holds now (it was replaced or "
            "never filed by a delivered task); nothing was queued"
        )
    return None


def mark_hand(state: str, fields: dict[str, Any], run: dict[str, Any] | None) -> None:
    """A delivery SMD filed by hand (``deliver_by_smd``) says so on its record,
    so a later redo proves its saved work against what it cited (``base``)."""
    if (
        state == "delivered"
        and (run or {}).get("event") == "hand_delivery"
        and isinstance(fields.get("delivery"), dict)
    ):
        fields["delivery"]["hand_delivered"] = True


def in_flight(ledger: Any, old: str, excused: list[str] | None = None) -> str | None:
    """The id of a redo of ``old`` that blocks another (queued, running, held
    or delivered; or failed and not marked handled by SMD, nor named in
    ``excused``, ``medchron_redo_handled``), or None."""
    conn = ledger._connect()
    try:
        done = medchron_redo_handled.handled_ids(conn) | set(excused or [])
        conn.commit()
        rows = conn.execute(
            "SELECT id, state FROM medchron_tasks WHERE redo_of=? ORDER BY created_at DESC, id DESC", (str(old),)
        ).fetchall()
    finally:
        conn.close()
    live = [str(r[0]) for r in rows if not (r[1] == "failed" and str(r[0]) in done)]
    return live[0] if live else None


def newer_delivery(ledger: Any, task_id: str) -> str | None:
    """For a redo: a live delivered row for the same matter and clients created
    after the row it rebuilds (other than the redo itself), newest first, or
    None. The firm holds that one now, so the redo must not file (the runner
    holds it, ``redo_refused:not_newest``)."""
    row = ledger.read(task_id) or {}
    old = ledger.read(str(row.get("redo_of") or "")) if row.get("redo_of") else None
    if old is None:
        return None
    conn = ledger._connect()
    try:
        got = conn.execute(
            "SELECT id FROM medchron_tasks WHERE matter_id=? AND client_keys=? AND state='delivered' "
            "AND superseded_by IS NULL AND id NOT IN (?, ?) AND (created_at > ? OR (created_at = ? AND id > ?)) "
            "ORDER BY created_at DESC, id DESC LIMIT 1",
            (old["matter_id"], old["client_keys"], old["id"], task_id, old["created_at"], old["created_at"], old["id"]),
        ).fetchone()
    finally:
        conn.close()
    return str(got[0]) if got is not None else None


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
            return "redo_refused:not_delivered: a redo names a delivered chronology, and this task is not one; nothing was queued"
        if row.get("superseded_by"):
            return f"redo_refused:superseded: task {row['id']} was already redone by task {row['superseded_by']}; redo that one instead"
        if str(row["matter_id"]) != str(env["matter"]["id"]):
            return "redo_refused:other_client: the task named for the redo is on another matter; nothing was queued"
        keys = json.loads(row["client_keys"]) if row.get("client_keys") else None
        if keys is None or sorted(keys) != client_keys(env):
            return "redo_refused:other_client: the task named for the redo is for other clients (or none on record); nothing was queued"
        if row.get("kind") == "update" or (env.get("selection") or {}).get("include_file_ids"):
            return (
                "redo_refused:update_row: the task named for the redo was an update or a run on named files, not the whole "
                "chronology; nothing was queued"
            )
        bad = medchron_redo_handled.refusal(ledger, row["id"], redo.get("handled") or [])
        if bad is not None:
            return bad
        running = in_flight(ledger, row["id"], redo.get("handled"))
        if running is not None:
            return f"redo_refused:in_flight: task {running} already redoes task {row['id']}; nothing was queued"
        busy = _active(ledger, row["matter_id"], "update")
        if busy is not None:
            return f"redo_refused:update_active: task {busy}, an update on this matter, is not finished; nothing was queued"
        newest = _live_rows(ledger, row["matter_id"], row["client_keys"])
        if newest[:1] != [row["id"]]:
            return f"redo_refused:not_newest: task {newest[0]} is the newest chronology delivered for these clients; redo that one instead"
        chron = chronology_file(row)
        if chron is None or redo["old_sha256"] != chron.get("sha256"):
            return "redo_refused:not_delivered: the document measured is not the chronology the delivered task filed (its bytes differ); nothing was queued"
        return None

    return check


# -- the delivered chronology, as filed --------------------------------------------

#: What every chronology's file name carries (the firms' ``chronology_name_template``).
CHRONOLOGY_NAME = "Medical Chronology"


def chronology_file(row: dict[str, Any]) -> dict[str, Any] | None:
    """The one chronology the delivered row filed (its ``.docx`` by name, never
    another document filed beside it), or None when it filed none or several."""
    try:
        files = (json.loads(row.get("delivery_json") or "{}") or {}).get("files") or []
    except (ValueError, AttributeError):
        return None
    chron = [
        f
        for f in files
        if isinstance(f, dict) and CHRONOLOGY_NAME in str(f.get("name") or "") and str(f.get("name")).endswith(".docx")
    ]
    return chron[0] if len(chron) == 1 else None


def base(ledger: Any, task_id: str) -> dict[str, Any] | None:
    """What ``redo_form`` (root) needs to prove a redo's base and its saved
    work: the matter, the clients, the documents the delivered task recorded
    reading, and the filed chronology's id and hash (None each when the row
    does not say). None for a row that does not exist."""
    row = ledger.read(task_id)
    if row is None:
        return None
    chron = chronology_file(row) or {}
    covered, uncovered = parse_covered(row.get("covered_json"))
    read = None if covered is None else sorted(set(covered) | set(uncovered or []))
    file_id, sha = chron.get("file_id"), chron.get("sha256")
    try:
        delivery = json.loads(row.get("delivery_json") or "{}") or {}
    except ValueError:
        delivery = {}
    cited = delivery.get("cited_sources") if isinstance(delivery, dict) else None
    return {
        "hand_delivered": bool(isinstance(delivery, dict) and delivery.get("hand_delivered")),
        "cited_sources": cited if isinstance(cited, dict) else None,
        "matter_id": row.get("matter_id"),
        "client_keys": json.loads(row["client_keys"]) if row.get("client_keys") else None,
        "document_ids": read,
        "file_id": str(file_id) if file_id else None,
        "sha256": str(sha) if isinstance(sha, str) and _SHA_RE.match(sha) else None,
        "name": chron.get("name"),
    }


# -- metering, and at delivery ---------------------------------------------------


def headroom(ledger: Any, task_id: str) -> int:
    """The pages a redo may read however spent the firm's cycle is: the
    delivered task's pages (0 for any other task). Nothing is written, and the
    redo's own pages are never debited (``medchron_ledger._DEBITS_SQL``)."""
    row = ledger.read(task_id) or {}
    if not row.get("redo_of"):
        return 0
    return int((ledger.read(str(row["redo_of"])) or {}).get("pages") or 0)


def released_meta(delivery: dict[str, Any]) -> dict[str, Any]:
    """A redo SMD held before filing and then released (``tasks.medchron.redo_release``):
    who released it and why, and when SMD's document replaced the reviewed one,
    both sha256s, for the DELIVERED audit row. {} for any other delivery."""
    redo = delivery.get("redo")
    got = redo.get("released") if isinstance(redo, dict) else None
    if not isinstance(got, dict):
        return {}
    out: dict[str, Any] = {"replaced": got.get("replaced") is True}
    for key, limit in (("by", 120), ("why", 500), ("sha_reviewed", 64), ("sha_filed", 64)):
        if isinstance(got.get(key), str):
            out[key] = got[key][:limit]
    return {"redo_released": out}


def delivered_meta(delivery: dict[str, Any]) -> dict[str, Any]:
    """The DELIVERED audit row's delivery fields: each filed file's name, sha256
    and bytes (at most 50), and a released redo's ``released_meta``."""
    files = [{"name": f.get("name"), "sha256": f.get("sha256"), "bytes": f.get("bytes")}
             for f in (delivery.get("files") or []) if isinstance(f, dict)]  # fmt: skip
    return {"files": files[:50], **released_meta(delivery)}


def on_delivered(ledger: Any, row: dict[str, Any]) -> dict[str, Any] | None:
    """At the redo's delivery: every live delivered row for the same matter and
    clients created at or before the row it rebuilds is superseded by it. A
    row delivered after that one is left as it is and named (``newer``): the
    firm holds it, and the runner holds a redo that knows of one before it
    files. Returns what was done, None for a row that is not a redo."""
    old_id = row.get("redo_of")
    if not old_id:
        return None
    old = ledger.read(str(old_id)) or {}
    at = str(old.get("created_at") or "")
    conn = ledger._connect()
    try:
        cur = conn.execute(
            "UPDATE medchron_tasks SET superseded_by=? WHERE matter_id=? AND client_keys=? AND state='delivered' "
            "AND superseded_by IS NULL AND id != ? AND (created_at < ? OR (created_at = ? AND id <= ?))",
            (row["id"], row["matter_id"], row["client_keys"], row["id"], at, at, str(old_id)),
        )
        conn.commit()
        superseded = cur.rowcount
    finally:
        conn.close()
    out: dict[str, Any] = {"redo_of": old_id, "superseded": superseded}
    newer = newer_delivery(ledger, row["id"])
    if newer is not None:
        out["newer"] = newer
    return out


__all__ = [
    "CHRONOLOGY_NAME",
    "RedoRefused",
    "audit_meta",
    "base",
    "chronology_file",
    "mark_hand",
    "update_refusal",
    "envelope",
    "headroom",
    "in_flight",
    "mark",
    "newer_delivery",
    "not_queued",
    "on_delivered",
    "delivered_meta",
    "released_meta",
    "parse",
    "raw_envelope",
    "refusal_for_caller",
    "remember_work",
    "target_refusal",
]
