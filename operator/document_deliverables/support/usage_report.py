"""What each request's paid runs cost, read from its files on the workspace and sent to the firm's seat.

    python -m document_deliverables.support.usage_report --seat-app A --repo R [--home ~] [--dry]

The firm's ``eight.report`` in workspaces.json: every look of the Supervisor and every Coordinator starts it as it ends
(operator/document_deliverables/coordinator/ready_made.py ``report``), and neither waits for it. ``--dry`` prints and sends nothing.

The seat keeps the firm's drafting costs and every rule about them (``workspace_broker/drafting_usage.py``); this
program only reads. For every request whose files are still here (``~/workrunner/<row>``) it builds one payload:

    {"request": id, "begun_at": utc, "ended": "" | how, "delivered": bool, "form": str, "change": str,
     "kinds": [the Library's kind of each document made], "counts": {files, duplicates, pages, scanned_pages},
     "runs": [{"run": "recipe-2", "step": str, "usd": x, "basis": reported | limit, "models": {model: usd},
               "at": utc it was started, "resumes": the recipe run whose work it goes on with, itself for a new one | "",
               "of": the request's first recipe run for the same client | "",
               "work_kind": the kind of work a ready-made run does, its entry's in workspaces.json | ""}]}

Ids, figures and code words only: never a name, a file's name or a document's words.

A run's cost is what its result says (``reported``). One that left none, or was settled at its whole limit as a killed
one is, is told at that limit (``limit``), which the seat never bills. One still going is left out. Its step comes from
the record's ``steps``, or is the open one; a request begun before that map was kept has "not recorded".

Every request whose payload is not the one the seat last took goes in one call; what was taken is kept as hashes in
``~/state/monitor/usage-sent.json``. A call that is missed is made up by the next.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import sys
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from document_deliverables.plumbing import firm
from document_deliverables.coordinator import ready_made
from document_deliverables.seat import ops, door as seat
from document_deliverables.coordinator.thread import ROW_ID, read_json, whole
from document_deliverables.coordinator.record import Place, Record
from document_deliverables.support import chron_records, prepare_reads, row_recipe, side_run

NOT_RECORDED = "not recorded"
REPORTED, LIMIT = "reported", "limit"
SENT, LOCK = "usage-sent.json", "usage-sent.lock"
Payload = dict[str, Any]


def _utc(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _models(result: Path, usd: float) -> dict[str, float]:
    """A run's cost by model, in the shares its own result gives them (``modelUsage``), adding up to what it cost."""
    shares: dict[str, float] = {}
    for line in result.read_text(encoding="utf-8", errors="replace").splitlines():
        used = json.loads(line).get("modelUsage") if line.startswith("{") else None
        for model, use in (used or {}).items():
            shares[model] = shares.get(model, 0.0) + float(use["costUSD"])
    total = sum(shares.values())
    if not total:
        return {NOT_RECORDED: usd} if usd else {}
    return {model: round(usd * share / total, 6) for model, share in sorted(shares.items()) if share}


def _first_for(home: Path, run: str) -> str:
    """The request's first recipe run for the client this one is for: two clients of a joint matter are two pieces of
    work, and a client's name is never told. "" when the run's client is not on file."""
    kept = (home / row_recipe.FOLDER).glob(f"*/{row_recipe.UNIT}")
    clients = {p.parent.name: p.read_text(encoding="utf-8").strip() for p in kept}
    same = [name for name, client in clients.items() if client and client == clients.get(run)]
    return min(same, key=lambda name: int(name.rpartition("-")[2]), default="")


def runs_of(home: Path, steps: dict[str, Any], is_open: bool, now: str, does: dict[str, str]) -> list[Payload]:
    """``now``: the step of a run ``steps`` does not name. ``does``: the kind of work of each ready-made run."""
    out = []
    for given in sorted((home / prepare_reads.RUNS).glob("*.given")):
        run, result, limit = given.stem, given.with_suffix(".json"), side_run.limit(given)
        paid = prepare_reads.spent_on_file(result)
        if paid is None and is_open and not result.exists():
            continue  # it goes on
        known = paid is not None and abs(paid - limit) >= 1e-6
        usd = round(paid if paid is not None and known else limit, 6)
        out.append({"run": run, "step": str(steps.get(run) or now or NOT_RECORDED), "usd": usd,
                    "basis": REPORTED if known else LIMIT,
                    "models": _models(result, usd) if known else {NOT_RECORDED: usd}, "at": _utc(given.stat().st_mtime),
                    "resumes": read_json(home / row_recipe.FOLDER / run / row_recipe.RESUME, {}).get("origin", ""),
                    "of": _first_for(home, run), "work_kind": does.get(run.rpartition("-")[0], "")})  # fmt: skip
    return out


def counts_of(home: Path) -> dict[str, int | None]:
    """What of the matter was read: its files, the exact duplicates set aside, the pages, and the pages with no text of
    their own (scans). None for one that is not on record. The prepared index lists no scans, and the manifest that does
    goes with the matter's files when the request is delivered: the seat keeps what it was told before."""
    out: dict[str, int | None] = dict.fromkeys(("files", "duplicates", "pages", "scanned_pages"))
    recipes = (prepare_reads.matter_side(home) / row_recipe.FOLDER).rglob(chron_records.MANIFEST)
    for path in (prepare_reads.records_dir(home) / chron_records.MANIFEST, *sorted(recipes, reverse=True)):
        if manifest := read_json(path, None):
            n = chron_records.counts_of(manifest)
            out.update(files=n["files"], duplicates=n["duplicates"], pages=n["pages"], scanned_pages=n["image_pages"])
            break
    if files := read_json(home / prepare_reads.PREPARED / prepare_reads.INDEX, {}).get("files"):
        own = [f for f in files if not f.get("duplicate_of")]  # what its agents could read, emails and Word files too
        read = [len(f.get("read") or []) for f in own]
        out.update(files=sum(1 for n in read if n), duplicates=len(files) - len(own), pages=sum(read))
    return out


def payload_of(place: Place, row: str) -> Payload | None:
    """One request as the seat keeps it. None for one with no paid run that is still open: the seat takes one it is told
    of as begun, and one that waits for the firm's yes to its cost is not."""
    rec = Record(place, row)  # reads its state, and takes nothing
    state, steps = rec.state, rec.state.get("steps")
    if not state.get("ended") and not any((rec.home / prepare_reads.RUNS).glob("*.given")):
        return None
    recorded, delivered = (rec.dir / "state.json").is_file(), (rec.home / "delivered.json").is_file()
    ended = str(state.get("ended") or "") if recorded else "no record"  # begun before records were kept
    is_open = not ended and not delivered
    entries = ready_made.declared(firm.settings(place.repo, place.seat_app))
    does = {name: str(entry.get("work_kind") or "") for name, entry in entries.items()}
    runs = runs_of(rec.home, steps or {}, is_open, state["step"] if is_open and steps is not None else "", does)
    result = rec.result()
    form = read_json(rec.home / "saves" / "record-sent.json", {}).get("form") or result.get("form")
    return {
        "request": row,
        "begun_at": min([_utc(float(state["opened"])), *(r["at"] for r in runs)]),
        "ended": ended,
        "delivered": delivered,
        "form": str(form or ""),
        "change": str(state.get("change") or ""),
        "kinds": sorted({str(f["kind"])[:60] for f in result.get("files") or [] if f.get("kind")}),
        "counts": counts_of(rec.home),
        "runs": runs,
    }


def payloads(place: Place) -> list[Payload]:
    """Every request to tell the seat of. One that cannot be read is said and left out: it never keeps the others back."""
    out = []
    for row in sorted(p.name for p in (place.home / "workrunner").glob("*") if ROW_ID.fullmatch(p.name)):
        try:
            if one := payload_of(place, row):
                out.append(one)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            print(f"USAGE {row} unread {type(exc).__name__}", file=sys.stderr)
    return out


def send(place: Place, call: Callable[[list[Payload]], dict[str, Any]]) -> str:
    """Every changed request in one ``call``; what came of it. One at a time: two at once could leave the seat with the
    older of two payloads. One the seat does not know is answered: sent again only when it changes."""
    at = place.home / "state" / "monitor"
    at.mkdir(parents=True, exist_ok=True)
    with (at / LOCK).open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return "nothing: another is sending"
        sent = read_json(at / SENT, {})
        found = {hashlib.sha256(json.dumps(p, sort_keys=True).encode()).hexdigest(): p for p in payloads(place)}
        new = {p["request"]: digest for digest, p in found.items() if sent.get(p["request"]) != digest}
        if not new:
            return "nothing: none has changed"
        if not call([found[digest] for digest in new.values()]).get("ok"):
            return "unsent"
        whole(at / SENT, json.dumps(sent | new, sort_keys=True))
        return f"sent {len(new)}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m document_deliverables.support.usage_report")
    ap.add_argument("--dry", action="store_true", help="print the payloads and send nothing")
    ap.add_argument("--seat-app", required=True, help="the firm's seat, hermes-<slug>")
    ap.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[3])
    ap.add_argument("--home", type=Path, default=Path(os.path.expanduser("~")))
    a = ap.parse_args(argv)
    place = Place(a.repo, a.seat_app, "", a.home)
    if a.dry:
        print(json.dumps({"requests": payloads(place)}, indent=1))
        return 0
    said = send(place, lambda found: ops.usage_report(seat.open_seat(a.seat_app, a.repo, a.home), requests=found))
    print(f"USAGE {said}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
