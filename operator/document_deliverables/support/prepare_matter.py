"""A matter prepared once for the job runner's agent: every file's text by page, and a summary of each.

WHY (the Captain, 2026-12-15: quality and affordability are both required). The job runner's agent was handed
the raw matter folder and read it again in every session, PDF by PDF and scan by scan, at full price. Code now
reads the matter once, at the batch's half price, and the agent works from what it wrote. No page-bearing bytes
are under the row's home when the worker starts:

    ~/workrunner/<row>/prepared/
        index.json          "timezone" (the firm's clock: the seat's customer.yaml business_hours.timezone, as the
                            seat's matter_record read gives it, or null);
                            every file: {"name", "file_id", "sha256", "pages", "modified", "kind", "read",
                            "no_text", "not_read", "text", "summary", "word"?, "walled"?, "duplicate_of"?},
                            and "pages_read" {sha256: n}
        record.json         the seat's matter record (seat_matter_record.py): its fields, null where not read
        text/<file>.txt     each page read, under the "=== <file> | page <n> ===" head (documents/prepared.py)
        summary/<file>.md   a long file's summary, every line ending "(<file>, page <n>)"
        word/<file>         every Word file on the matter, byte for byte (a revision builds on the live copy)
        READY               empty, written last: only a prepared/ holding it is given to the agent
    ~/workrunner/.matter/<row>/records/   chron_records.lay_out's own layout (manifest.json), outside the row
    ~/workrunner/.matter/<row>/work/      the doorway's usage ledger and the wall's inputs (wall.json)
    ~/workrunner/prepared-cache/<matter>/batch/  the matter's batch claims: a second row resumes them unpaid

ALL EXISTING READERS. The layout is ``chron_records.lay_out`` ($0). A page with no text is read first from
every store that holds it, the seat's and then the workspace's (``order_pages.chained`` with
``seat_order.SeatPageStore``, $0), then by the seat chronology's own page read (``tasks.stages.vision``
``page_item`` and ``SYSTEM`` through ``tasks.llm.Doorway.batch_call``, method ``matter.paid.method(CHRONOLOGY)``),
each answer kept in the workspace's page store under the matter, so no page of the same bytes is paid twice. A
long file's summary is one batched call under document_deliverables/support/prepare-summary-brief.md, kept at
``~/workrunner/prepared-cache/<matter>/summary/<sha256>-<key>.md``; each line's numbers and dates are checked
on the page it cites, at $0, and a line that fails is dropped.

THE PRIVILEGE WALL, every kind. A saved email between the firm and its client, or inside the firm, is held out
by records_contract.wall ``wall_reason`` on its addresses (the demand lane's rule, tasks/demand/pull.py), and a
printed one by ``printed_email_wall``: no text, no summary, no page read, no Word copy, ``"walled": true``. A seat
that answers without the firm's privilege settings, or without the client's contacts, walls every saved email
and every page shaped like a printed email (fail closed). A seat that cannot be reached is no answer at all:
prepare ends ``continue:prepare.unreachable.<what>`` and writes no READY.

SPEND, IN CODE. Started by a lead (row_tools ``prepare``), prepare may spend what its starter reserved before it
began (side_run.py: half of what the conversation has left); called with no reservation, half the row's cap
(``prepare_ceiling``), less what earlier prepares spent.
A page is priced as the chronology route projects one (tasks.budget ``page_usd``). As many unread pages as fit
are read, most useful first (the files the request names, then the newest, then the rest); the remainder is
listed ``no_text`` for the worker's ``read``. A chronology never reads part of its records: pages past the
ceiling, or past the seat's page allowance (chron_facts ``pages_left``), end ``failed`` before anything is paid
(``over_ceiling``, ``waiting_allowance``), and a page that came back unread is asked again next sitting, then
``failed:pages_unread``. The doorway's ``before_batch``/``before_request`` refuse anything past the ceiling,
and first ask whether the row is still the workspace's (still_ours.py: closed meanwhile ends the run with the row's
ending, a person's hold or an unread seat ends it ``continue``, nothing more paid either way);
what was paid is read from the doorway's usage ledger (a refused request is billed there too). Its starter's,
or before the first paid call a new, ``worker-runs/prepare-<n>.given`` holds the ceiling, created exclusively; when prepare
ends, however it ends, ``prepare-<n>.json`` holds ONE line, ``{"total_cost_usd": x}`` (a killed prepare is
counted at its whole ceiling). The worker's reads do the same per page (``read-<n>``, prepare_ondemand.py).

TIME. Every batch is submitted, then waited on once, to the sitting's wall. One not back by then is cancelled,
its unanswered requests charged at their projected price, and its pages listed ``no_text`` (never read directly
at full price); a chronology's ends ``continue`` (``prepare.<pages>.<summaries>``) and the next call resumes
the same batch unpaid.

    python -m document_deliverables.support.prepare_matter purge --matter <id> [--home ~/workrunner]
    python -m document_deliverables.support.prepare_matter probe --matter <id> [--home ~/workrunner]

A lead prepares a row (:func:`again`, row_tools ``prepare``) and reads pages directly (prepare_ondemand
``read_pages``, row_tools ``read``). ``prepared-cache`` is client text (a gone-means-gone layer,
.claude/rules/removal-layers.md): ``purge`` removes a matter's, ``probe`` exits nonzero while any remains.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import shutil
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any


from packs.law_ca.documents import models
from records_contract import first_copy
from document_deliverables.record import page as smd_page
from document_deliverables.support import chron_records as CR
from document_deliverables.support import order_pages
from document_deliverables.support.lead_spend import by_model
from document_deliverables.support.prepare_layout import (
    lay_out,
    read_record,
    summarize,
    wall,
    wall_inputs,
    write_index,
    write_texts,
)
from document_deliverables.support.seat_matter_record import MISSING
from document_deliverables.support.prepare_reads import (
    PAGES_UNREAD,
    UNREAD_SITTINGS,
    WALL,
    Unreachable,
    asked,
    CACHE,
    DIGEST,
    MIN_WINDOW_S,
    NO_KEY,
    OVER,
    Outcome,
    PAGE_STORE,
    PREPARED,
    Purse,
    READY,
    RECORDS,
    Reader,
    VISION,
    WAITING,
    WORK,
    _SAFE,
    _SeatStore,
    _client,
    _has_key,
    _log,
    _outcome,
    matter_side,
    prepare_ceiling,
    reserve,
    settle,
)
from document_deliverables.support import side_run, still_ours

# ---- prepare ---------------------------------------------------------------------------------------------


@contextmanager
def matter_lock(cache: Path) -> Iterator[bool]:
    """The matter's prepared-cache folder held by this row alone (two rows on one matter at once), or False."""
    cache.mkdir(parents=True, exist_ok=True)
    fd = os.open(cache / ".lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        os.close(fd)


def _matter_key(matter: str) -> str:
    return _SAFE.sub("_", matter).replace(" ", "_") or "_"


def prepare(row_home: Path, matter_dir: Path, seat: Any, row: dict[str, Any], cap_usd: float, *,
            client: Any = None, tools: CR.PdfTools | None = None, render: Callable[[Path, int, str], str] | None = None,
            deadline: float | None = None, given: Path | None = None) -> Outcome:  # fmt: skip
    """The row's matter prepared (module doc). ``deadline``: the sitting's pause point (monotonic). ``given``: the
    reservation its starter made (side_run.py), its limit the ceiling; without one it is reserved at the first paid call."""
    row_home = Path(row_home)
    out, matter = row_home / PREPARED, str(row.get("matter_id") or "")
    if not matter:
        out.mkdir(parents=True, exist_ok=True)  # nothing to prepare: an empty index, and the worker starts
        write_index(out, "", [], {"matter": None, "read": False})
        (out / READY).write_text("", encoding="utf-8")
        return _outcome("ready", "no_matter", code="no_matter")
    if (out / READY).exists():
        return _outcome("ready", "prepare.ready")
    client = _client(client)
    if not _has_key(client):
        return _outcome("failed", f"needs_smd:{NO_KEY}", code=NO_KEY)
    with matter_lock(row_home.parent / CACHE / _matter_key(matter)) as held:
        if not held:
            return _outcome("continue", "prepare.0.0")
        ceiling = side_run.limit(given) if given else prepare_ceiling(row_home, cap_usd)
        gate = still_ours.Gate(seat, str(row.get("id") or row_home.name), still_ours.ops_home(row_home))
        purse, held = (
            Purse(ceiling, gate),
            [given] if given else [],
        )  # every paid call asks first whether the row is still ours
        if not given:
            purse.on_paid = lambda: held.append(reserve(row_home, "prepare", ceiling))
        side, cache = matter_side(row_home), row_home.parent / CACHE / _matter_key(matter)
        reader = Reader(side / WORK, matter, client, purse, row_home.parent / PAGE_STORE, render, cache / "batch")
        try:
            Path(matter_dir).mkdir(parents=True, exist_ok=True)  # a matter with no files: an empty index
            ended = _prepare(reader, Path(matter_dir), out, side / RECORDS, seat, row, tools or CR.Poppler(), deadline, cap_usd)  # fmt: skip
        except CR.NoSpace:
            ended = _outcome("failed", "needs_smd:no_space", code="no_space")
        except still_ours.RowClosed as gone:  # delivered another way or back with SMD: nothing more paid
            ended = _outcome("failed", gone.code, code=gone.code)
        except still_ours.RowHeld:  # a person holds it: nothing on the firm's key; offered again, it carries on
            ended = _outcome("continue", "prepare.held")
        except Unreachable as gone:  # an outage is never an answer: no READY, and the next call prepares it
            ended = _outcome("continue", f"prepare.unreachable.{gone.what}")
        finally:  # whatever was paid is on the row, whatever follows the call
            if held:
                settle(held[0], purse.spent, by_model([side / WORK / "usage-ledger.jsonl"]))
        return {**ended, "spent_usd": round(purse.spent, 6)}


def _order(wanted: list[tuple[dict[str, Any], int]], request: str) -> list[tuple[dict[str, Any], int]]:
    """The pages to read, most useful first: the files the request names, then the newest, then the rest."""
    said = " ".join(request.split()).casefold()

    def rank(item: tuple[dict[str, Any], int]) -> tuple[int, float, str, int]:
        e, n = item
        stem = " ".join(Path(str(e["name"])).stem.split()).casefold()
        named = bool(stem) and stem in said
        when = datetime.fromisoformat(e["modified"]).timestamp() if e.get("modified") else 0.0
        return (0 if named else 1, -when, str(e["name"]), n)

    return sorted(wanted, key=rank)


def _request_text(matter_dir: Path) -> str:
    folder = Path(matter_dir).parent / "request"
    files = sorted(folder.glob("*")) if folder.is_dir() else []
    return "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in files if p.is_file())


def _store_pages(entries: list[dict[str, Any]], stores: Any, skip: set[str]) -> list[tuple[dict[str, Any], int]]:
    """Each record page with no text filled from the stores that hold it; the (entry, page)s still unread."""
    from tasks.stages.vision import handwriting_field  # pyright: ignore[reportMissingImports] - the task runner

    wanted = []
    for e in entries:
        if e["not_read"] or e.get("walled") or e.get("duplicate_of") or e["kind"] not in ("pdf", "image"):
            continue
        if e["file_id"] in skip:
            continue
        missing = [n for n in range(1, e["pages"] + 1) if n not in e["_pages"]]
        held = stores.readings(e["sha256"], missing) if missing and stores.on else {}
        e["_pages"] |= {n: handwriting_field(t) for n, t in held.items()}
        wanted += [(e, n) for n in missing if n not in held]
    return wanted


def chronology_gate(seat: Any, row: dict[str, Any], records: Path, entries: list[dict[str, Any]], cap_usd: float) -> tuple[str | None, set[str]]:  # fmt: skip
    """A chronology's pages against the seat's page allowance, read as the chronology reads it (chron_facts):
    (the failing code or None, the file ids a delivery already covers)."""
    args = {"job": str(row.get("id") or ""), "matter_id": str(row["matter_id"]), "request_ref": "", "cap_usd": cap_usd}
    facts = asked(seat, "chron_facts", args, "chron_facts")  # an outage raises Unreachable: nothing is paid
    if not facts.get("ok"):
        return WAITING, set()
    covered = set(CR.expand_covered(records, list(facts.get("covered") or [])))
    pages = sum(e["pages"] for e in entries if e["kind"] in ("pdf", "image") and not e.get("walled")
                and not e.get("duplicate_of") and not e["not_read"] and e["file_id"] not in covered)  # fmt: skip
    limits = facts.get("limits") or {}
    if limits.get("overage") != "proceed" and pages > max(int(limits.get("pages_left") or 0), 0):
        return WAITING, covered
    return None, covered


def _prepare(reader: Reader, matter_dir: Path, out: Path, records: Path, seat: Any, row: dict[str, Any],
             tools: CR.PdfTools, deadline: float | None, cap_usd: float) -> Outcome:  # fmt: skip
    chronology = str((row.get("envelope") or {}).get("lane") or "") == "medchron"
    entries = lay_out(matter_dir, records, tools, own_records=not chronology)
    record = read_record(seat, reader.matter, reader.work)
    told = reader.work / PRIVILEGE_TOLD
    if record["_privilege_error"] and not told.exists():  # every saved email is walled for a fault of ours: SMD's
        why = "missing" if record["_privilege_error"] == MISSING else "unread"
        if smd_page(f"monitor {out.parent.name} privilege_settings_{why}"):
            told.touch()
    (reader.work / WALL).write_text(json.dumps(wall_inputs(record)), encoding="utf-8")  # the worker's reads wall too
    wall(entries, record)
    covered: set[str] = set()
    if chronology:
        code, covered = chronology_gate(seat, row, records, entries, cap_usd)
        if code:
            return _outcome("failed", f"needs_smd:{code}", code=code)
    root = reader.store.root if reader.store is not None else None
    wanted = _store_pages(
        entries, order_pages.chained(_SeatStore(seat) if seat is not None else None, root=root), covered
    )
    wall(entries, record)  # a printed email's text may have come from a store
    wanted = _order([(e, n) for e, n in wanted if not e.get("walled")], _request_text(matter_dir))
    if chronology and wanted and not reader.purse.fits(reader.page_cost(len(wanted), batch=True)):
        return _outcome("failed", f"needs_smd:{OVER}", code=OVER)  # never part of a chronology's records
    wanted = wanted[: reader.affordable(batch=True)]  # as many as fit, most useful first; the rest no_text
    if wanted:  # read group by group, the real spend checked before each (the doorway's before_batch)
        window = reader.window(VISION, deadline)
        if window < MIN_WINDOW_S and not reader.claimed(VISION):
            return _paused(out, reader.matter, entries, record)
        got, waiting = reader.pages(wanted, window, batched=True)
        for e, n in wanted:
            if (e["sha256"], n) in got:
                e["_pages"][n] = got[(e["sha256"], n)]
        if waiting and chronology:
            return _paused(out, reader.matter, entries, record)
        if chronology and any((e["sha256"], n) not in got for e, n in wanted):
            return _unread(reader.work, out, reader.matter, entries, record)
        if waiting:
            reader.give_up(VISION)  # not back by the wall: the rest no_text, never read at full price
        wall(entries, record)
    (reader.work / UNREAD_SITTINGS).unlink(missing_ok=True)
    write_texts(out, entries)
    window = reader.window(DIGEST, deadline)
    if window < MIN_WINDOW_S and not reader.claimed(DIGEST):
        return _paused(out, reader.matter, entries, record)
    model = models.of("prepare:summary:medchron" if chronology else "prepare:summary")
    if summarize(reader, out, out.parent.parent / CACHE / _matter_key(reader.matter), entries, model, window):
        if chronology:
            return _paused(out, reader.matter, entries, record)
        reader.give_up(DIGEST)
    write_index(out, reader.matter, entries, record)
    _laid_over(out.parent, row, entries)
    (out / READY).write_text("", encoding="utf-8")
    return _outcome("ready", "prepare.ready")


def _laid_over(home: Path, row: dict[str, Any], entries: list[dict[str, Any]]) -> None:
    """From READY on, a Word file read here stands in place of the copy laid out with the request (result_check
    ``_live``): where the firm changed it between the two, the copy the work may have been begun from is on record."""
    from document_deliverables.support import result_check

    before = result_check.laid(home, row)
    for e in entries:
        was = before.get(str(e["file_id"])) if e.get("word") else None
        if was and was != e["sha256"]:
            first_copy.laid_over(home, str(e["file_id"]), was)


def _unread(work: Path, out: Path, matter: str, entries: list[dict[str, Any]], record: dict[str, Any]) -> Outcome:
    """A chronology with pages that came back unread (refused, failed): asked again next sitting, and after
    a second such sitting ``failed:pages_unread``. Never READY with part of its records."""
    path = work / UNREAD_SITTINGS
    n = (int(path.read_text(encoding="utf-8") or 0) if path.is_file() else 0) + 1
    if n >= 2:
        path.unlink(missing_ok=True)
        return _outcome("failed", f"needs_smd:{PAGES_UNREAD}", code=PAGES_UNREAD)
    path.write_text(str(n), encoding="utf-8")
    return _paused(out, matter, entries, record)


def _paused(out: Path, matter: str, entries: list[dict[str, Any]], record: dict[str, Any]) -> Outcome:
    write_texts(out, entries)
    write_index(out, matter, entries, record)
    pages = sum(len(e["read"]) for e in entries if not e.get("duplicate_of"))
    summaries = sum(1 for e in entries if e.get("summary") and not e.get("duplicate_of"))
    return _outcome("continue", f"prepare.{pages}.{summaries}")


# ---- purge and probe (gone means gone) -------------------------------------------------------------------


def purge(home: Path, matter: str) -> int:
    """The matter's prepared-cache folder removed; how many files went."""
    folder = home / CACHE / _matter_key(matter)
    n = sum(1 for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else 0
    shutil.rmtree(folder, ignore_errors=True)
    return n


def probe(home: Path, matter: str) -> list[str]:
    folder = home / CACHE / _matter_key(matter)
    return sorted(str(p) for p in folder.rglob("*") if p.is_file() and p.name != ".lock") if folder.is_dir() else []


#: Kept once SMD is told, for this request, that the firm's privilege settings are missing or did not load.
PRIVILEGE_TOLD = "privilege.told"
#: How long one ``prepare`` call from bin/ops-monitor may wait on its batches before it ends ``continue``.
SITTING_S = 3000.0


def again(row_home: Path, seat_app: str, repo: Path, given: Path | None = None) -> str:
    """The row prepared again from the seat's own row (``handover_row``), as one line: ``ready``,
    ``continue:<marker>`` or ``failed:<code>``; ``given``: its starter's reservation (:func:`prepare`)."""
    from document_deliverables.support.seat_calls import RealSeat

    seat = RealSeat(seat_app, repo, log=_log, scratch=matter_side(row_home) / "scratch")
    try:
        got = asked(seat, "handover_row", {"owed_id": row_home.name}, "handover_row")
    except Unreachable:  # the row is prepared on the next call
        return "continue:prepare.unreachable.handover_row"
    if not got.get("ok"):  # a closed row in the spelling every closed code reaches ops-monitor in
        return f"failed:{still_ours.refused(str(got.get('error') or ''))}"
    try:
        cap = float((row_home / "cap_usd").read_text().strip())
    except (OSError, ValueError):
        return "failed:no_cap"
    try:
        end = prepare(row_home, row_home / "inputs" / "matter", seat, got["row"], cap,
                      deadline=time.monotonic() + SITTING_S, given=given)  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - one line, always: ops-monitor reads only the last
        _log(f"prepare: {type(exc).__name__}")
        return "failed:prepare_error"
    if end["state"] == "failed":
        return f"failed:{end['code']}"
    return "ready" if end["state"] == "ready" else f"continue:{end['marker']}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m document_deliverables.support.prepare_matter")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("purge", "probe"):
        sub.add_parser(name).add_argument("--matter", required=True)
    for p in sub.choices.values():
        p.add_argument("--home", default=str(Path.home() / "workrunner"))
    args = ap.parse_args(argv)
    home = Path(args.home)
    if args.cmd == "purge":
        print(f"PURGED {purge(home, args.matter)}")
        return 0
    left = probe(home, args.matter)
    print(f"PROBE {len(left)}")
    return 1 if left else 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "Outcome",
    "again",
    "chronology_gate",
    "main",
    "matter_side",
    "prepare",
    "probe",
    "purge",
    "records_dir",
]
