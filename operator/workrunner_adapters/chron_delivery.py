"""A medical chronology's delivery: every client's filings and file step recorded once on the seat.

The record (seat_chron ``chron_deliver``, runners/jobs/jobs/medchron/deliver_by_smd.py ``--by workrunner``):
the folder and every file filed and read back (its id, size and sha256), the exhibits among them, the
covered set (a file counts as covered only when the kind's file step says every page of it is settled: read
in a settled batch, or one the seat could not render), the pages read of each covered file (what the cycle
allowance is debited), the covered files none of whose pages was read (``covered_unread``), and the run's
own cost in cents. Dry run first, then the digest confirmed; a lost answer is asked again with the same digest, which
the seat finds already recorded, so nothing is recorded or sent twice.
"""

from __future__ import annotations

import json
import math
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from workrunner_adapters import chron_records, seat_job
from workrunner_adapters.chron_doorway import receipts_of
from workrunner_adapters.seat_home import keep_as_delivered, write_whole

if TYPE_CHECKING:
    from workrunner_adapters.seat_chron_job import Sitting


def results_of(s: Sitting, unit: str) -> dict[str, Any]:
    """The settled step results of one client's runner job, by step (the newest generation's)."""
    st = s.store_of(unit)
    try:
        rows = st.conn.execute(
            "SELECT r.step, r.result_json FROM step_results r JOIN jobs j ON j.id = r.job_id "
            "WHERE j.submit_key = ? ORDER BY r.generation",
            (s.submit_key(unit),),
        ).fetchall()
    finally:
        st.conn.close()
    return {str(step): json.loads(value) for step, value in rows}


def record_of(s: Sitting) -> dict[str, Any] | str:
    """The delivery record from every client's file step and filing receipts; a code when it cannot be made."""
    receipts = receipts_of(s.home)
    files, folder, covered, read, exhibits, bars = [], "", set(), {}, [], []
    counts = {"rows_unconfirmed": 0, "rows_from_images": 0, "files_not_read": 0}
    for unit in (str(u["unit"]) for u in s.units):
        results = results_of(s, unit)
        got = results.get("file") or {}
        held = receipts.get(unit) or {}
        if not got or not held:
            return "nothing_filed"
        for r in held.values():
            # Each file proven by its read-back: its id, its size and its sha256, never by the day it was filed.
            size = r.get("bytes")
            sha = str(r.get("sha256") or "")
            if r.get("in_flight") or not r.get("file_id") or not seat_job.SHA256.fullmatch(sha):
                return "deliver_unproven_filing"
            if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
                return "deliver_unproven_filing"

            files.append({k: r.get(k) for k in ("file_id", "name", "bytes", "sha256")})
            folder = folder or str(r.get("folder_id") or "")
        covered |= {str(c["file_id"]) for c in got.get("covered") or [] if c.get("file_id")}
        for item in got.get("read") or []:
            fid = str(item.get("file_id") or "")
            read.setdefault(fid, set()).update(int(p) for p in item.get("pages") or [])
        made = (results.get("exhibits") or {}).get("exhibits")
        names = {str(x.get("name") if isinstance(x, dict) else x) for x in made} if isinstance(made, list) else set()
        exhibits += [str(r["file_id"]) for r in held.values() if str(r.get("document") or r.get("name")) in names]
        for key, value in note_counts(results).items():
            counts[key] += value
        if isinstance(got.get("bar"), dict):  # the bar this client's chronology met before it was filed
            bars.append(bar_record(got["bar"]))
    records = s.home / "inputs" / "records"
    cov = matter_rows(records, s.facts.get("covered") if s.update else [], covered, read)
    cents = math.ceil(sum(s.spent(str(u["unit"])) for u in s.units) / 10_000)
    record: dict[str, Any] = {
        "folder_id": folder,
        "files": files,
        "covered": {"covered": cov["covered"], "uncovered": cov["uncovered"], "pulled": cov["pulled"]},
        "read": cov["read"],
        "cents": cents,
        # Whether any of the job's agent runs billed the firm's key (the wrapper of an image from before the
        # subscription path): the seat then requires its cost, as it always did.
        "metered": s.ran_metered(),
    }
    if cov["covered_unread"]:
        # Covered with no page read (every page the seat could not render): named, so the seat can tell them
        # from a covered file whose reading went missing, which it refuses.
        record["covered_unread"] = cov["covered_unread"]
    if exhibits:
        record["exhibits"] = exhibits
    if bars:
        record["bar"] = bars
    record |= counts  # the reply states each, pointing to the review notes (deliver_by_smd ``NOTE_COUNTS``)
    if s.update and s.facts.get("chronology_id"):
        # The chronology the update replaced (filed as its new version, in place): the reply says "updated".
        name = next((f["name"] for f in files if f["file_id"] == s.facts["chronology_id"]), "")
        record["replaced"] = {"file_id": s.facts["chronology_id"], "name": name, "deleted": False}
    return record


#: The bar's judged counts the delivery record carries, one set per client's chronology
#: (packs/law_ca/chronology/measure.py): code's rows as the base, never a reader's count.
BAR_COUNTS = ("visits", "pages", "rows", "missing", "sentences", "wrong")


def bar_record(bar: dict[str, Any]) -> dict[str, Any]:
    """What the delivery record says of the bar: MET or a person's check, the basis, how many readings, the
    judged counts and the control."""
    got = bar.get("judged")
    judged: dict[str, Any] = got if isinstance(got, dict) else {}
    out = {"met": bar.get("met") is True, "checked_by_smd": bar.get("checked_by_smd") is True,
           "basis": str(bar.get("basis") or ""), "readings": len(bar.get("readings") or [])}  # fmt: skip
    out |= {k: judged.get(k, 0) for k in BAR_COUNTS}
    out["control"] = str(judged.get("control") or "none")
    return out


def note_counts(results: dict[str, Any]) -> dict[str, int]:
    """The review notes' counts, from the kind's own results: values its ``cite`` step left not confirmed
    against their cited page (each value check and billing line so marked), rows read from a page image, and
    files on the matter not read (its ``pages`` result)."""
    cite = results.get("cite") or {}
    checks = [c for c in cite.get("checks") or [] if isinstance(c, dict) and c.get("outcome") == "unconfirmed"]
    billing = [b for b in cite.get("billing") or [] if isinstance(b, dict) and b.get("unconfirmed")]
    rows = [r for r in cite.get("rows") or [] if isinstance(r, dict) and r.get("from_image")]
    not_read = (results.get("pages") or {}).get("not_read") or []
    return {
        "rows_unconfirmed": len(checks) + len(billing),
        "rows_from_images": len(rows),
        "files_not_read": len(not_read),
    }


def matter_rows(records: Path, prior: Any, covered: set[str], read: dict[str, set[int]]) -> dict[str, Any]:
    """The record's coverage by the MATTER's file ids: ``covered`` (every member covered), ``read`` (the
    debit rows: each covered member with the pages read of it), ``covered_unread`` (covered members none of
    whose pages was read), ``uncovered`` and ``pulled`` (how many members).

    A file of the records laid out from a saved email (``parent_file_id``) is the email's: the email is
    covered only when every file laid out from it is, and its pages are counted after each file's
    ``page_offset``. A file counts as covered when the kind's file step says so: every page of it read in a
    settled batch, or one the seat could not render (which fails every time). Pages read of a file not
    covered are not debited, and it stays for the next update. A member is covered from its files alone,
    whether or not any page of it was read: an email whose readable attachment was read and debited, and
    whose other attachment no page of could be rendered, is covered, so the next update neither reads nor
    debits it again (third review, 2026-12-08).
    """
    manifest = json.loads((records / chron_records.MANIFEST).read_text(encoding="utf-8"))
    before = set(chron_records.expand_covered(records, list(prior or [])))
    members: dict[str, list[dict[str, Any]]] = {}
    for f in manifest["files"]:
        if f.get("file_id") and int(f["page_count"]) and f["file_id"] not in before:
            members.setdefault(str(f.get("parent_file_id") or f["file_id"]), []).append(f)
    rows, unread = [], []
    for mid in sorted(members):
        kids = members[mid]
        if not all(f["file_id"] in covered for f in kids):
            continue
        pages = {int(f.get("page_offset") or 0) + p for f in kids for p in read.get(f["file_id"], set())}
        if pages:
            rows.append({"file_id": mid, "pages": sorted(pages)})
        else:
            unread.append(mid)
    done = {r["file_id"] for r in rows} | set(unread)
    return {
        "covered": sorted(done),
        "read": rows,
        "covered_unread": unread,
        "uncovered": sorted(set(members) - done),
        "pulled": len(members),
    }


def deliver(s: Sitting) -> str:
    """Every client finished: recorded once as the job's delivery (dry run, then the digest confirmed)."""
    record = record_of(s)
    if isinstance(record, str):
        return record
    ask = {"job": s.job_id, "record": record, "update": s.update}
    dry = s.seat("chron_deliver", {**ask, "confirm": None})
    if dry.get("error") == "over_allowance_unapproved":
        # The seat counts more pages than it now allows (a cycle turned): the allowance wait, with its figures.
        from workrunner_adapters.chron_waits import allowance_gate, hold_allowance

        allowance_gate(s)
        return hold_allowance(s, sum(len(r["pages"]) for r in record["read"]))
    if dry.get("error") == "already_delivered":
        return mark_delivered(s)
    if not dry.get("ok") or not dry.get("digest"):
        return f"deliver_{dry.get('error') or 'no_digest'}"
    live = s.seat("chron_deliver", {**ask, "confirm": dry["digest"]})
    if not live.get("ok"):
        # The record may have landed though its answer was lost: the same digest again finds it recorded.
        live = s.seat("chron_deliver", {**ask, "confirm": dry["digest"]})
    return mark_delivered(s) if live.get("ok") else f"deliver_{live.get('error')}"


def mark_delivered(s: Sitting) -> str:
    try:
        shutil.rmtree(s.home / "cuts", ignore_errors=True)  # the pages cut for exhibits: they are on the matter
        keep_as_delivered(s.home)
        write_whole(s.home / "delivered.json", json.dumps({"job": s.job_id, "at": time.time()}))
    except OSError:
        return "delivered:not_marked"
    return "delivered"
