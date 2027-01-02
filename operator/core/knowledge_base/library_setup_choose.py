"""The administrator's choice from a "set up our ..." list, and the hand-off of
the made file to the root writer.

``library_setup_choose`` (gateway or root), in two calls. What the person meant is
read in the gateway (``shared.reply_reader``, from the overlay's
``hermes-smd-tasks/library_setup.py``); this side reads no words. It says what is
open, and checks and records what was read:

1. asked with no ``answers``, it returns ``asked``: one item for each kind listed in
   this mailbox conversation, from its own ledger (``library_setup_wording.asked``),
   the kinds nothing can be set for any more among them, so an answer for one is told
   why; when nothing can be answered at all, it says why at once;
2. asked with ``answers``, it records them, kind by kind. A listed number sets that
   document for that kind only, ``keep`` changes nothing, ``point`` goes back to the
   caller (the document they named is looked for by ``library_setup_submit``), an
   unclear one changes nothing and says so. A kind already chosen is never set
   again from its list: an answer for it is told what stands. A choice whose
   document could not be used (``NOT_MADE``) is no choice. One kind's doubt
   stops no other kind. An answer that could not be read (``unread``) changes
   nothing at all.

Both calls make every check: the seat's switch (off, nothing is queued and the turn
answers as today; one that cannot be read queues a dark task that holds for SMD); the
lists are the delivered ones whose request is in the same conversation as this
reply, which the mailbox says and never the model; the sender is a Named
Administrator and the person who asked; the list is the newest of its kind for that
attorney (or the firm). The second also refuses a kind already chosen, and holds each answer to the list it was asked about, to a number on that list, and
to lines that are in the email it was given.

One ``accept`` task per kind chosen is queued (``mode: accept``, the chosen
document's ids, the bytes' sha256 the hunt read and the contract the list named)
for the drafting kind.

``library_setup_accept_submit`` and ``library_setup_accept_status`` (root only:
the runner daemon). The made file's bytes arrive base64; the task row must be an
``accept`` task that is running, and the bytes must hash to what the child
filed. The run is spooled in the shape of
``establish_intake/library_accept.SUBMISSION_FIELDS`` beside the establishment
runs (broker-written, so the intake's uid check passes), and its result is read
once, as the establishment status read reads every run's.
"""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from records_contract import both_names

from core.knowledge_base import library_setup_wording as wording
from core.recorder.ids import iso_utc as _iso_utc, ulid as _ulid
from core.knowledge_base.library_setup_ledger import TASK_KIND, KINDS, LIBRARY, SetupLedger
from workspace_broker.logic_in_code import LIBRARY_SETUP, load_switch
from workspace_broker.medchron_ledger import admins_from_customer_yaml
from workspace_broker.recipient_policy import normalize_address


def _obj(value: Any) -> dict[str, Any]:
    """``value`` when it is an object, else an empty one."""
    return value if isinstance(value, dict) else {}


#: The contracts a made library file can carry: the kind's marked plan, or a
#: styles base (``runners/tasks/tasks/library_setup/plan.contract_for``). Never
#: ``prototypes``: a demand's reference file is not made here.
CONTRACT = "marked"
CONTRACTS = ("marked", "styles")
SCOPE = "library_accept"
#: The outcomes of a list a reply can answer.
LIST_OUTCOMES = ("candidates", "none_found", "library")
#: The endings of an accept task that made no file: the kind may be chosen again.
NOT_MADE = ("changed", "unusable", "not_a_form")


def _refused(key: str, **values: Any) -> dict[str, Any]:
    return {"ok": True, "accepted": False, "reason": wording.say(key, **values), "reason_key": key}


def _rows(db: SetupLedger, sql: str, args: tuple[Any, ...]) -> list[dict[str, Any]]:
    conn = db._connect()
    try:
        return [dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


def _report(row: dict[str, Any]) -> dict[str, Any]:
    try:
        value = json.loads(row.get("report_json") or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _lists_in_thread(verbs: Any, db: SetupLedger, choice_ref: str) -> list[dict[str, Any]] | str:
    """Every delivered list whose request is in this reply's conversation, oldest
    first, or a refusal key. A list is a one-kind list (``candidates`` or
    ``none_found``) or a document library's (``library``)."""
    thread_of = getattr(verbs, "thread_of", None)
    if thread_of is None:
        return "refused_no_list"
    try:
        conversation = thread_of(choice_ref)
        lists = _rows(
            db, "SELECT * FROM library_setup_tasks WHERE mode='list' AND state='delivered' ORDER BY created_at, id", ()
        )
        found = [r for r in lists if conversation and thread_of(str(r["request_ref"])) == conversation]
    except Exception:  # noqa: BLE001 - a thread the mailbox cannot read is "could not tell", never "no list"
        return "refused_unreadable"
    found = [r for r in found if _report(r).get("setup_outcome") in LIST_OUTCOMES]
    return found or "refused_no_list"


def _kind_entry(row: dict[str, Any], kind: str) -> dict[str, Any] | None:
    """The list's entry for ``kind``, when it lists a document for it."""
    report = _report(row)
    entries = [report] if row["document_class"] == kind else []
    if row["document_class"] == LIBRARY:
        entries = [e for e in report.get("kinds") or [] if isinstance(e, dict) and e.get("kind") == kind]
    return next((e for e in entries if e.get("candidates")), None)


def _replaced(db: SetupLedger, row: dict[str, Any]) -> bool:
    """Whether a later request asked for the same list."""
    sql = (
        "SELECT id FROM library_setup_tasks WHERE mode='list' AND document_class=? "
        "AND COALESCE(lower(attorney_named),'')=? AND created_at > ? AND id != ?"
    )
    attorney = str(row.get("attorney_named") or "").lower()
    return bool(_rows(db, sql, (row["document_class"], attorney, row["created_at"], row["id"])))


def _chosen(db: SetupLedger, row: dict[str, Any], kind: str) -> int | None:
    """The number already chosen for ``kind`` from this list, unless its document could not be used."""
    sql = "SELECT * FROM library_setup_tasks WHERE parent_id=? AND document_class=? AND state != 'failed'"
    found = [r for r in _rows(db, sql, (row["id"], kind)) if _report(r).get("setup_outcome") not in NOT_MADE]
    return int(json.loads(found[0]["choice_json"])["n"]) if found else None


def _insert_accept(
    db: SetupLedger, parent: dict[str, Any], kind: str, choice: dict[str, Any], env: dict[str, Any], live: bool
) -> str:
    report = _report(parent)
    task_id, now = _ulid(), _iso_utc()
    digest = hashlib.sha256(json.dumps({**env, "choice": choice}, sort_keys=True).encode()).hexdigest()
    conn = db._connect()
    try:
        conn.execute(
            "INSERT INTO library_setup_tasks (id, created_at, updated_at, state, document_class, matter_number, "
            "requester, request_ref, envelope_digest, live, attorney_named, mode, parent_id, choice_json, "
            "attorney_name, attorney_key) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (task_id, now, now, "submitted", kind, parent["matter_number"], env["requested_by"],
             env["request_ref"], digest, int(live), parent.get("attorney_named"), "accept", parent["id"],
             json.dumps(choice, sort_keys=True), report.get("attorney_name"), report.get("attorney_key")),
        )  # fmt: skip
        conn.commit()
    finally:
        conn.close()
    record = {
        "kind": TASK_KIND,
        "mode": "accept",
        "task_id": task_id,
        "parent_id": parent["id"],
        "setup_kind": kind,
        "document_class": kind,
        "attorney_named": parent.get("attorney_named"),
        "attorney_name": report.get("attorney_name"),
        "attorney_key": report.get("attorney_key"),
        "choice": choice,
        "requester": env["requested_by"],
        "message_ref": env["request_ref"],
        "library_matter_number": parent["matter_number"],
        "live": live,
    }
    db.queue_dir.mkdir(parents=True, exist_ok=True)
    tmp = db.queue_dir / f".{task_id}.json.tmp"
    tmp.write_text(json.dumps(both_names.stored(record), indent=1, sort_keys=True), encoding="utf-8")
    tmp.chmod(0o640)
    tmp.replace(db.queue_dir / f"{task_id}.json")
    return task_id


# ---- the open lists, and the answers to them ----------------------------------------------


#: Why nothing was set for a kind: the sentence's key, and the number already chosen where it names one.
Why = tuple[str, int | None]


def _lists_by_kind(
    verbs: Any, db: SetupLedger, lists: list[dict[str, Any]], sender: str
) -> tuple[dict[str, dict[str, Any]], dict[str, Why]]:
    """The newest list of each kind, and why ``sender`` may not choose from it for the closed ones."""
    admins = admins_from_customer_yaml(str(verbs.customer_yaml)) or ()
    rows: dict[str, dict[str, Any]] = {}
    closed: dict[str, Why] = {}
    for kind in KINDS:
        row = next((r for r in reversed(lists) if _kind_entry(r, kind)), None)
        if row is None:
            continue
        rows[kind] = row
        if sender not in admins or sender != normalize_address(str(row.get("requester") or "")):
            closed[kind] = ("refused_not_requester", None)
        elif _replaced(db, row):
            closed[kind] = ("refused_superseded", None)
    return rows, closed


def _told(why: dict[str, Why]) -> dict[str, Any]:
    """The sentences for the kinds nothing was set for, one for each reason."""
    said = []
    for reason in dict.fromkeys(why.values()):
        key, n = reason
        said.append(wording.say(key, n=n, many=wording.many([k for k in why if why[k] == reason])))
    return {"reason": " ".join(said), "reason_key": next(iter(why.values()))[0]}


def _asked(db: SetupLedger, rows: dict[str, dict[str, Any]], closed: dict[str, Why]) -> dict[str, Any]:
    if len(closed) == len(rows):
        return {"ok": True, "accepted": False, **(_told(closed) if closed else {})}
    items = [
        {**wording.asked(kind, _kind_entry(row, kind) or {}, _chosen(db, row, kind), kind in closed), "list": row["id"]}
        for kind, row in rows.items()
    ]
    return {"ok": True, "accepted": False, "asked": items}


def _choice(entry: dict[str, Any], n: int) -> dict[str, Any] | None:
    """The listed document ``n`` as the accept task takes it, or None when the list lacks what that needs."""
    c = entry["candidates"][n - 1]
    if not all(c.get(k) for k in ("file_id", "matter_id", "sha256", "saved_on")):
        return None
    keys = ("file_id", "matter_id", "matter_number", "saved_on", "sha256")
    choice = {"n": n, **{k: c.get(k) for k in keys}}
    if c.get("contract") in CONTRACTS:
        choice["contract"] = c["contract"]
    donors = entry.get("chart_donors")
    if isinstance(donors, list) and donors:  # a memo's chart look, by rank (memo_charts): ids only
        choice["chart_donors"] = [
            {k: str(d.get(k) or "") for k in ("file_id", "matter_id", "sha256")} for d in donors if isinstance(d, dict)
        ]
    return choice


def _held_to(given: dict[str, Any], row: dict[str, Any], allowed: list[str], theirs: set[str]) -> str:
    """Why this answer sets nothing for its kind, or ""."""
    if given.get("list") != row["id"]:
        return "refused_superseded"
    said = given.get("said")
    rests = isinstance(said, list) and bool(said) and all(line in theirs for line in said)
    clear = given.get("answer") in allowed and given["answer"] != "unclear"
    return "" if rests and clear else "refused_unclear"


def choose(verbs: Any, db: SetupLedger, request: dict[str, Any], audit: Any) -> dict[str, Any]:
    raw = _obj(request.get("envelope"))
    env = {
        "requested_by": normalize_address(str(raw.get("requested_by") or "")),
        "request_ref": str(raw.get("request_ref") or "").strip(),
    }
    if not (env["requested_by"] and env["request_ref"]):
        return _refused("refused_no_list")
    sw = load_switch(LIBRARY_SETUP, str(verbs.customer_yaml))
    if not sw.enforcing and sw.error is None:
        return {"ok": True, "accepted": False, "live": False}
    lists = _lists_in_thread(verbs, db, env["request_ref"])
    if isinstance(lists, str):
        return _refused(lists)
    rows, closed = _lists_by_kind(verbs, db, lists, env["requested_by"])
    if "answers" not in raw:
        return _asked(db, rows, closed)
    given = {k: _obj(v) for k, v in _obj(raw["answers"]).items() if _obj(v).get("answer") != "not_an_answer"}
    if any(g.get("answer") == "unread" for g in given.values()):
        return _refused("refused_unread")
    theirs = set(str(raw.get("reply_text") or "").splitlines())
    return _record(db, env, given, theirs, rows, closed, sw.error is None, audit)


def _record(
    db: SetupLedger,
    env: dict[str, Any],
    given: dict[str, dict[str, Any]],
    theirs: set[str],
    rows: dict[str, dict[str, Any]],
    closed: dict[str, Why],
    live: bool,
    audit: Any,
) -> dict[str, Any]:
    """Each kind's answer, held to its list and recorded by itself."""
    task_ids: list[str] = []
    parts: list[tuple[str, int | None]] = []
    point: list[dict[str, Any]] = []
    why: dict[str, Why] = {}
    for kind in (k for k in KINDS if k in given):
        row = rows.get(kind)
        if row is None or kind in closed:
            why[kind] = closed.get(kind, ("refused_unclear", None))
            continue
        entry, answer = _kind_entry(row, kind) or {}, given[kind].get("answer")
        key = _held_to(given[kind], row, wording.asked(kind, entry)["allowed"], theirs)
        if not key and answer == "point":  # a new search, never a second choice from this list
            point.append({"kind": kind, "attorney": row.get("attorney_named"), "said": given[kind]["said"]})
        elif key != "refused_superseded" and (chosen := _chosen(db, row, kind)):
            why[kind] = ("already_chosen" if not key and answer == str(chosen) else "refused_chosen", chosen)
        elif key:
            why[kind] = (key, None)
        elif answer == "keep":
            parts.append((kind, None))
        elif (choice := _choice(entry, int(str(answer)))) is None:
            why[kind] = ("refused_stale", None)
        else:
            task_ids.append(_insert_accept(db, row, kind, choice, env, live))
            parts.append((kind, choice["n"]))
            if live:
                audit("LIBRARY_SETUP_CHOSEN", {"task_id": task_ids[-1], "parent_id": row["id"], "n": choice["n"]})
    out: dict[str, Any] = {"ok": True, "accepted": bool(parts), "live": live, "job_ids": task_ids}
    if task_ids:
        out["task_id"] = task_ids[0]
    if not live:
        return out
    if point:
        out["point"] = point
    told = _told(why) if why else {}
    if parts:
        told["say"] = " ".join(filter(None, [_say(parts, rows), told.pop("reason", "")]))
    return {**out, **told}


def _say(parts: list[tuple[str, int | None]], rows: dict[str, dict[str, Any]]) -> str:
    """What was set, said back."""
    kind, n = parts[0]
    row = rows[kind]
    if len(parts) == 1 and n and row["document_class"] != LIBRARY:
        return wording.chosen(kind, n, _report(row).get("attorney_name") or None)
    return wording.chosen_library(parts)


# ---- the made file, to the root writer ---------------------------------------------------


def spool(runs_dir: Path, run_id: str, submission: dict[str, Any], data: bytes) -> None:
    """The run, assembled in a dot-prefixed directory the intake ignores, then renamed."""
    tmp = Path(runs_dir) / f".tmp-{run_id}"
    try:
        tmp.mkdir(parents=True)
        (tmp / "file.docx").write_bytes(data)
        (tmp / "submission.json").write_text(json.dumps(submission, sort_keys=True), "utf-8")
        tmp.rename(Path(runs_dir) / run_id)
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def submission(
    row: dict[str, Any], run_id: str, data: bytes, filed: dict[str, Any], request: dict[str, Any]
) -> dict[str, Any]:
    fixed = request.get("fixed_strings")
    replaces = request.get("replaces")
    chart = request.get("chart_source")
    return {
        "scope": SCOPE,
        "phase": "install",
        "run_id": run_id,
        "created_at": _iso_utc(),
        "acceptance": {
            "kind": row["document_class"],
            "attorney": row.get("attorney_key") or None,
            "file_id": str(filed["file_id"]),
            "version": str(filed["version"]),
            "contract": _contract(request),
            "accepted_by": row["requester"],
            "accepted_at": row["created_at"],
            "sha256": hashlib.sha256(data).hexdigest(),
            "fixed_strings": [str(s) for s in fixed] if isinstance(fixed, list) else [],
            "replaces": replaces if isinstance(replaces, dict) else None,
            # A memo whose tables take another file's look (memo_charts): which, by id.
            "chart_source": chart if isinstance(chart, dict) else None,
        },
    }


def _contract(request: dict[str, Any]) -> str:
    """The made file's contract as the task made it; ``marked`` when a runner from
    before contracts were named sends none. Anything else is refused."""
    value = request.get("contract") or CONTRACT
    if value not in CONTRACTS:
        raise ValueError(f"contract must be one of {list(CONTRACTS)}")
    return str(value)


def accept_submit(store: Any, db: SetupLedger, request: dict[str, Any]) -> dict[str, Any]:
    """Root only: spool the made file's acceptance for the root writer."""
    row = db.read(str(request.get("task_id") or ""))
    if row is None or row.get("mode") != "accept" or row.get("state") != "running":
        raise ValueError("library_setup_accept_submit names no running accept task")
    if store is None:
        raise ValueError("the establishment spool is not configured on this broker")
    filed = _obj(request.get("filed"))
    try:
        data = base64.b64decode(str(request.get("data_b64") or ""), validate=True)
    except ValueError as exc:
        raise ValueError("data_b64 is not base64") from exc
    if not (filed.get("file_id") and filed.get("version")) or hashlib.sha256(data).hexdigest() != filed.get("sha256"):
        raise ValueError("the made file's bytes are not the ones the task filed")
    _contract(request)
    run_id = _ulid().lower()
    spool(store.runs_dir, run_id, submission(row, run_id, data, filed, request), data)
    _set_run(db, row["id"], run_id)
    return {"ok": True, "run_id": run_id}


def _set_run(db: SetupLedger, task_id: str, run_id: str) -> None:
    conn = db._connect()
    try:
        conn.execute("UPDATE library_setup_tasks SET run_id=? WHERE id=?", (run_id, task_id))
        conn.commit()
    finally:
        conn.close()


def accept_status(store: Any, db: SetupLedger, request: dict[str, Any]) -> dict[str, Any]:
    """Root only: the intake's answer for the task's run (one-shot, as every run's)."""
    row = db.read(str(request.get("task_id") or ""))
    if row is None or not row.get("run_id") or store is None:
        raise ValueError("library_setup_accept_status names no spooled accept task")
    try:
        return store.status({"run_id": row["run_id"]})
    except (ValueError, OSError, sqlite3.Error) as exc:
        raise ValueError(f"the run's result could not be read: {exc}") from exc


__all__ = ["accept_status", "accept_submit", "choose", "spool", "submission"]
