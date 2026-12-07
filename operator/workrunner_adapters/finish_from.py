"""FINISH FROM A DRY RUN: file a checked dry sitting's work for real, without doing the work again.

    python -m workrunner_adapters.seat_job <job_id> --finish-from <dry out dir> --seat-app hermes-<slug>
        --repo <checkout> [--home ~/workrunner]

A dry sitting (dry_sitting.py) of a real waiting job does all of a chronology's work and files nothing; it
leaves ``<out>/filed/``, ``<out>/record.json`` and ``<out>/dry-manifest.json``. This does only what a real
sitting does after the work is done, against the real seat, with no model call:

1. Refuses, touching nothing, unless the dry run is this job's and is intact: the manifest names this job (a
   dry run made by matter has none), the seat's envelope for the job is the same matter and request, the
   record and every file in ``filed/`` are the bytes the dry run left (size and sha256), and the matter's
   file listing is the one the dry run pulled (no file added, removed or changed since:
   ``matter_changed_since_dry_run``).
2. Takes the job on the seat (``take``), then checks the record's pages against the cycle's pages left and
   approved (over: the allowance wait, as a real sitting) and its cost against the job's cap and the month's
   budget left (over: ``cost_limit:<setting>``, held for SMD), as the seat reads them now.
3. Files each document once, in the dry run's order, the way the seat driver files (seat_calls ``file`` and
   ``file_version`` with their read-back by sha256): each filing's intent is written to the job's
   ``filed.json`` before it is sent, so a run cut short is never filed twice (a new file cut short is a
   person's to look at, never searched for by name; a new version is checked by its own file id).
4. Records the delivery with the dry run's record, its file ids, folder and exhibits replaced by the real
   ones and its cost and pages as recorded: the recorder's dry run, then ``--confirm`` with its digest, a
   lost answer sent once more with the same digest. The recorder sends the one code-worded reply.

A second run finds the job delivered and does nothing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

from workrunner_adapters.dry_sitting import FINISH
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_doorway import NOTHING_SENT
from workrunner_adapters.seat_home import keep_as_delivered, write_whole

#: The receipts of this job's filings (the claim's restart guard reads that this file exists).
FILED = "filed.json"


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def listing_key(files: list[dict[str, Any]]) -> dict[str, tuple[Any, Any]]:
    """A matter's listing as compared: each file id's size and last change."""
    return {str(f.get("id")): (f.get("size"), f.get("updated")) for f in files}


def check_dry_run(seat: SeatCall, job_id: str, out: Path) -> tuple[dict[str, Any], dict[str, Any]] | str:
    """(the dry run's manifest, the seat's envelope), or the code it is refused with. Writes nothing."""
    if not (out / FINISH).is_file():
        return "finish_no_dry_run"  # no dry run of a waiting job reached its delivery in that folder
    m = json.loads((out / FINISH).read_text(encoding="utf-8"))
    if m.get("job_id") != job_id:
        return "finish_other_job"
    if not (out / "record.json").is_file() or sha256_of(out / "record.json") != m.get("record_sha256"):
        return "finish_record_changed"
    for f in m["filings"]:
        kept = out / "filed" / str(f["kept"])
        if not kept.is_file() or kept.stat().st_size != f["bytes"] or sha256_of(kept) != f["sha256"]:
            return "finish_filed_changed"
    got = seat("chron_envelope", {"job": job_id})
    if not got.get("ok"):
        return f"envelope_{got.get('error')}"
    env = got["job"]
    if str(env["matter"]["id"]) != m["matter_id"] or str(env.get("request_ref") or "") != m["request_ref"]:
        return "finish_other_matter"
    listed = seat("matter_listing", {"matter_id": m["matter_id"]})
    if not listed.get("ok"):
        return f"listing_{listed.get('error')}"
    if listing_key(listed["files"]) != listing_key(m["listing_at_pull"]):
        return "matter_changed_since_dry_run"  # the work read another matter than the one filed to now
    return m, env


def limits_refusal(seat: SeatCall, job_id: str, env: dict[str, Any], record: dict[str, Any]) -> str | None:
    """The allowance and dollar limits as the seat reads them now; None when the record fits them."""
    facts = seat(
        "chron_facts",
        {"job": job_id, "matter_id": str(env["matter"]["id"]), "request_ref": str(env.get("request_ref") or ""),
         "cap_usd": env.get("cap_usd")},
    )  # fmt: skip
    if not facts.get("ok"):
        return f"facts_{facts.get('error')}"
    approved = seat("chron_approved", {"job": job_id})
    if not approved.get("ok"):
        return f"approved_{approved.get('error')}"
    limits, extra = facts["limits"], int(approved["approved_pages"])
    pages = sum(len(r["pages"]) for r in record.get("read") or [])
    left = int(limits["pages_left"])
    if pages > max(left, 0) + extra:
        over = pages - max(left, 0) - extra
        seat("chron_hold_allowance", {"job": job_id, "pages": pages, "left": max(left, 0), "over": over})
        return f"waiting_allowance:{pages}_pages,{left}_left,{extra}_approved"
    cents = int(record.get("cents") or 0)
    if cents > round(float(limits["cap_usd"]) * 100):
        return "cost_limit:per_job_cap"
    if cents > round(float(limits["monthly_budget_usd"]) * 100) - int(limits["month_cents_used"]):
        return "cost_limit:monthly_budget"
    return None


def folder_today(f: dict[str, Any], clients: list[str], names: dict[str, Any]) -> str:
    """The folder a new file goes in, named as the firm names it today (the dry run's name carried its day)."""
    template = str(names.get("folder") or "MEDICAL CHRONOLOGY - {CLIENT} {MM-DD-YY}")
    client = next((c for c in clients if c in str(f.get("folder_name") or "")), "")
    if not client:
        return str(f.get("folder_name") or "")
    return template.replace("{CLIENT}", client).replace("{MM-DD-YY}", time.strftime("%m-%d-%y"))


def file_all(
    seat: SeatCall, home: Path, out: Path, m: dict[str, Any], names: dict[str, Any]
) -> list[dict[str, Any]] | str:
    """Every filing once, intent written before it is sent; the receipts in order, or the ending code."""
    path = home / FILED
    held: dict[str, Any] = json.loads(path.read_text()).get("finish", {}) if path.exists() else {}
    folders: dict[str, str] = {}
    for n, f in enumerate(m["filings"]):
        key, got = str(n), held.get(str(n))
        if got and not got.get("in_flight"):
            folders.setdefault(str(f.get("folder_name")), str(got.get("folder_id") or ""))
            continue
        if got and f["kind"] == "version":
            back = seat("read_sha", {"matter_id": m["matter_id"], "file_id": f["file_id"]})
            if not back.get("ok") or back.get("sha256") != f["sha256"]:
                return "help_filing_cut_short"
            held[key] = {"folder_id": back.get("folder_id"), "file_id": f["file_id"], "name": back.get("name"),
                         "bytes": f["bytes"], "sha256": f["sha256"], "dry_file_id": f["dry_file_id"]}  # fmt: skip
            write_whole(path, json.dumps({"finish": held}, indent=1))
            continue
        if got:
            return "help_filing_cut_short"  # a new file cut short: never searched for by name, a person looks
        held[key] = {"in_flight": True, "name": f["name"], "sha256": f["sha256"], "bytes": f["bytes"]}
        write_whole(path, json.dumps({"finish": held}, indent=1))
        kept = str(out / "filed" / str(f["kept"]))
        if f["kind"] == "version":
            args = {"matter_id": m["matter_id"], "file_id": f["file_id"], "base_sha256": f["base_sha256"]}
            sent = seat("file_version", {**args, "path": kept})
        else:
            folder = folders.get(str(f.get("folder_name")), "")
            args = {
                "matter_id": m["matter_id"],
                "folder_id": folder,
                "folder_name": folder_today(f, m["clients"], names),
            }
            sent = seat("file", {**args, "name": f["name"], "path": kept})
        if not sent.get("ok") and sent.get("error") in NOTHING_SENT:
            del held[key]
            write_whole(path, json.dumps({"finish": held}, indent=1))
            return f"file_{sent.get('error')}"
        if not sent.get("ok") or sent.get("sha256") != f["sha256"]:
            return "help_filing_unproven"  # it may be on the matter and was not read back as sent: a person looks
        held[key] = {k: sent.get(k) for k in ("folder_id", "file_id", "name", "bytes", "sha256")}
        held[key]["dry_file_id"] = f["dry_file_id"]
        write_whole(path, json.dumps({"finish": held}, indent=1))
        folders.setdefault(str(f.get("folder_name")), str(sent.get("folder_id") or ""))
    return [held[str(n)] for n in range(len(m["filings"]))]


def real_record(record: dict[str, Any], receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """The dry run's record with the real file ids, folder and exhibits; its cost, pages and counts as recorded."""
    ids = {r["dry_file_id"]: str(r["file_id"]) for r in receipts}
    out = {**record}
    out["files"] = [{k: r[k] for k in ("file_id", "name", "bytes", "sha256")} for r in receipts]
    out["folder_id"] = str(receipts[0]["folder_id"])
    if record.get("exhibits"):
        out["exhibits"] = [ids.get(x, x) for x in record["exhibits"]]
    return out


def record_delivery(seat: SeatCall, job_id: str, record: dict[str, Any], update: bool) -> str:
    ask = {"job": job_id, "record": record, "update": update}
    dry = seat("chron_deliver", {**ask, "confirm": None})
    if dry.get("error") == "already_delivered":
        return "delivered"
    if not dry.get("ok") or not dry.get("digest"):
        return f"deliver_{dry.get('error') or 'no_digest'}"
    live = seat("chron_deliver", {**ask, "confirm": dry["digest"]})
    if not live.get("ok"):
        live = seat("chron_deliver", {**ask, "confirm": dry["digest"]})  # a lost answer: the same digest again
    return "delivered" if live.get("ok") else f"deliver_{live.get('error')}"


def finish(job_id: str, *, out: Path, home_root: Path, seat: SeatCall) -> str:
    """File a checked dry run of ``job_id`` for real; the ending code (the claim's, as a real sitting's)."""
    home = home_root / job_id
    if (home / "delivered.json").exists():
        return "already_delivered"
    checked = check_dry_run(seat, job_id, out)
    if isinstance(checked, str):
        return checked
    m, env = checked
    taken = seat("chron_take", {"job": job_id})
    if not taken.get("ok"):
        return f"take_{taken.get('error')}"
    record = json.loads((out / "record.json").read_text(encoding="utf-8"))
    refused = limits_refusal(seat, job_id, env, record)
    if refused:
        return refused
    home.mkdir(parents=True, exist_ok=True)
    names = seat("chron_facts", {"job": job_id, "matter_id": m["matter_id"], "request_ref": m["request_ref"],
                                 "cap_usd": env.get("cap_usd")}).get("names") or {}  # fmt: skip
    receipts = file_all(seat, home, out, m, names)
    if isinstance(receipts, str):
        return receipts
    end = record_delivery(seat, job_id, real_record(record, receipts), bool(m["update"]))
    if end != "delivered":
        return end
    try:
        keep_as_delivered(home)
        write_whole(home / "delivered.json", json.dumps({"job": job_id, "at": time.time(), "from": str(out)}))
    except OSError:
        return "delivered:not_marked"
    return end


def main(argv: list[str]) -> int:
    from workrunner_adapters.seat_calls import RealSeat

    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.seat_job <job_id> --finish-from")
    ap.add_argument("job_id")
    ap.add_argument("--finish-from", required=True, help="the dry sitting's out folder")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True, help="this workspace's checkout")
    ap.add_argument("--home", default=str(Path.home() / "workrunner"), help="the work runner's job homes")
    a = ap.parse_args(argv)
    scratch = Path(a.home) / a.job_id / "readback"
    seat = RealSeat(a.seat_app, Path(a.repo), log=lambda line: print(line, file=sys.stderr), scratch=scratch)
    end = finish(a.job_id, out=Path(a.finish_from), home_root=Path(a.home), seat=seat)
    print(f"WORKRUNNER_END {a.job_id} {end}")
    return 0 if end in ("delivered", "delivered:not_marked", "already_delivered") else 1
