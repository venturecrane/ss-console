"""A matter prepared once for the job runner's agent: every file's text by page, and a summary of each.

WHY (the Captain, 2026-12-15: quality and affordability are both required). The job runner's agent was handed
the raw matter folder and read it again in every session, PDF by PDF and scan by scan, at full price. Code now
reads the matter once, at the batch's half price, and the agent works from what it wrote. No page-bearing bytes
are under the row's home when the worker starts:

    ~/workrunner/<row>/prepared/
        index.json          every file: {"name", "file_id", "sha256", "pages", "modified", "kind", "read",
                            "no_text", "not_read", "text", "summary", "word"?, "walled"?, "duplicate_of"?},
                            and "pages_read" {sha256: n}
        record.json         the seat's matter record (seat_matter_record.py): its fields, null where not read
        text/<file>.txt     each page read, under the "=== <file> | page <n> ===" head (documents/prepared.py)
        summary/<file>.md   a long file's summary, every line ending "(<file>, page <n>)"
        word/<file>         every Word file on the matter, byte for byte (a revision builds on the live copy)
        READY               empty, written last: only a prepared/ holding it is given to the agent
    ~/workrunner/.matter/<row>/records/   chron_records.lay_out's own layout (manifest.json), outside the row
    ~/workrunner/.matter/<row>/work/      the doorway's ledger and batch claims

ALL EXISTING READERS. The layout is ``chron_records.lay_out`` ($0). A page with no text is read first from
every store that holds it, the seat's and then the workspace's (``order_pages.chained`` with
``seat_order.SeatPageStore``, $0), then by the seat chronology's own page read (``jobs.stages.vision``
``page_item`` and ``SYSTEM`` through ``jobs.llm.Doorway.batch_call``, method ``matter.paid.method(CHRONOLOGY)``),
each answer kept in the workspace's page store under the matter, so no page of the same bytes is paid twice. A
long file's summary is one batched call under finisher/prepare-summary-brief.md, kept at
``~/workrunner/prepared-cache/<matter>/summary/<sha256>-<key>.md``; each line's numbers and dates are checked
on the page it cites, at $0, and a line that fails is dropped.

THE PRIVILEGE WALL, every kind. A saved email between the firm and its client, or inside the firm, is held out
by records_contract.wall ``wall_reason`` on its addresses (the demand lane's rule, jobs/demand/pull.py), and a
printed one by ``printed_email_wall``: no text, no summary, no page read, no Word copy, ``"walled": true``. A seat
that does not give the firm's privilege settings walls every saved email (fail closed).

SPEND, IN CODE. Prepare may spend half the row's cap (``prepare_ceiling``), less what earlier prepares spent.
When every unread page's projected price (its most) fits, all are read; otherwise none is paid and each is
listed ``no_text`` for the worker's ``read``. A chronology never reads part of its records: pages past the
ceiling, or past the seat's page allowance (chron_facts ``pages_left``), end ``failed`` before anything is paid
(``over_ceiling``, ``waiting_allowance``). The doorway's ``before_batch``/``before_request`` refuse anything past
the ceiling. What is spent is written as ONE line, ``{"total_cost_usd": x}``, to a new
``worker-runs/prepare-<n>.json`` (``read-<n>.json`` for the worker's reads), created exclusively.

TIME. A batch not back by the sitting's wall is cancelled and its pages listed ``no_text`` (never read directly
at full price); a chronology's ends ``continue`` (``prepare.<pages>.<summaries>``) and the next call resumes
the same batch unpaid.

    python -m workrunner_adapters.prepare_matter prepare <row> --seat-app <app> --repo <repo> [--home ~/workrunner]
    python -m workrunner_adapters.prepare_matter read <row> <file name> <pages e.g. 3-5,9> [--home ~/workrunner]
    python -m workrunner_adapters.prepare_matter purge --matter <id> [--home ~/workrunner]
    python -m workrunner_adapters.prepare_matter probe --matter <id> [--home ~/workrunner]

``prepare`` prepares the row again (bin/ops-monitor): its last line is ``ready``, ``continue:prepare.<a>.<b>``
or ``failed:<code>``. ``read`` reads directly (a call ends inside ten minutes), within the allowance the worker was given
(``~/workrunner/<row>/read_allowance_usd``). ``prepared-cache`` is client text (a gone-means-gone layer,
.claude/rules/removal-layers.md): ``purge`` removes a matter's, ``probe`` exits nonzero while any remains.
"""

from __future__ import annotations

import argparse
import fcntl
import os
import shutil
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any


from packs.law_ca.documents import models
from workrunner_adapters import chron_records as CR
from workrunner_adapters import order_pages
from workrunner_adapters.prepare_layout import lay_out, read_record, summarize, wall, write_index, write_texts
from workrunner_adapters.prepare_reads import (
    CACHE,
    DIGEST,
    INDEX,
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
    parse_pages,
    prepare_ceiling,
    read_pages,
    record_spend,
)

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
            deadline: float | None = None) -> Outcome:  # fmt: skip
    """The row's matter prepared (module doc). ``deadline``: the sitting's pause point (monotonic)."""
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
        purse = Purse(prepare_ceiling(row_home, cap_usd))
        side = matter_side(row_home)
        reader = Reader(side / WORK, matter, client, purse, row_home.parent / PAGE_STORE, render)
        try:
            Path(matter_dir).mkdir(parents=True, exist_ok=True)  # a matter with no files: an empty index
            ended = _prepare(reader, Path(matter_dir), out, side / RECORDS, seat, row, tools or CR.Poppler(), deadline, cap_usd)  # fmt: skip
        except CR.NoSpace:
            ended = _outcome("failed", "needs_smd:no_space", code="no_space")
        if purse.paid:
            record_spend(row_home, purse.spent)
        return {**ended, "spent_usd": round(purse.spent, 6)}


def _store_pages(entries: list[dict[str, Any]], stores: Any, skip: set[str]) -> list[tuple[dict[str, Any], int]]:
    """Each record page with no text filled from the stores that hold it; the (entry, page)s still unread."""
    from jobs.stages.vision import handwriting_field  # pyright: ignore[reportMissingImports] - the jobs runner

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
    try:
        facts = seat("chron_facts", {"job": str(row.get("id") or ""), "matter_id": str(row["matter_id"]),
                                     "request_ref": "", "cap_usd": cap_usd})  # fmt: skip
    except Exception:  # noqa: BLE001 - the allowance cannot be read: nothing is paid
        facts = {}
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
    wanted = [(e, n) for e, n in wanted if not e.get("walled")]
    fits = reader.purse.fits(reader.page_cost(len(wanted), batch=True))
    if chronology and wanted and not fits:
        return _outcome("failed", f"needs_smd:{OVER}", code=OVER)  # never part of a chronology's records
    if wanted and fits:  # all or none: past the ceiling every page is listed no_text, read on demand
        window = reader.window(VISION, deadline)
        if window < MIN_WINDOW_S and not reader.claimed(VISION):
            return _paused(out, reader.matter, entries, record)
        got, waiting = reader.pages(wanted, window, batched=True)
        for e, n in wanted:
            if (e["sha256"], n) in got:
                e["_pages"][n] = got[(e["sha256"], n)]
        if waiting and chronology:
            return _paused(out, reader.matter, entries, record)
        if waiting:
            reader.give_up(VISION)  # not back by the wall: the rest no_text, never read at full price
        wall(entries, record)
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
    (out / READY).write_text("", encoding="utf-8")
    return _outcome("ready", "prepare.ready")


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


#: How long one ``prepare`` call from bin/ops-monitor may wait on its batches before it ends ``continue``.
SITTING_S = 3000.0


def again(row_home: Path, seat_app: str, repo: Path) -> str:
    """The row prepared again from the seat's own row (``handover_row``), as one line: ``ready``,
    ``continue:<marker>`` or ``failed:<code>``."""
    from workrunner_adapters.seat_calls import RealSeat

    seat = RealSeat(seat_app, repo, log=_log, scratch=matter_side(row_home) / "scratch")
    try:
        got = seat("handover_row", {"owed_id": row_home.name})
    except Exception as exc:  # noqa: BLE001 - an unreachable seat: the row is prepared on the next call
        return f"continue:prepare.unreachable.{type(exc).__name__}"
    if not got.get("ok"):
        return f"failed:handover_row_{got.get('error') or 'unread'}"
    try:
        cap = float((row_home / "cap_usd").read_text().strip())
    except (OSError, ValueError):
        return "failed:no_cap"
    try:
        end = prepare(row_home, row_home / "inputs" / "matter", seat, got["row"], cap,
                      deadline=time.monotonic() + SITTING_S)  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - one line, always: ops-monitor reads only the last
        _log(f"prepare: {type(exc).__name__}")
        return "failed:prepare_error"
    if end["state"] == "failed":
        return f"failed:{end['code']}"
    return "ready" if end["state"] == "ready" else f"continue:{end['marker']}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.prepare_matter")
    sub = ap.add_subparsers(dest="cmd", required=True)
    rd = sub.add_parser("read")
    for name in ("row", "file", "pages"):
        rd.add_argument(name)
    pr = sub.add_parser("prepare")
    pr.add_argument("row")
    pr.add_argument("--seat-app", required=True)
    pr.add_argument("--repo", required=True)
    for name in ("purge", "probe"):
        sub.add_parser(name).add_argument("--matter", required=True)
    for p in sub.choices.values():
        p.add_argument("--home", default=str(Path.home() / "workrunner"))
    args = ap.parse_args(argv)
    home = Path(args.home)
    if args.cmd == "purge":
        print(f"PURGED {purge(home, args.matter)}")
        return 0
    if args.cmd == "probe":
        left = probe(home, args.matter)
        print(f"PROBE {len(left)}")
        return 1 if left else 0
    if args.cmd == "prepare":
        print(again(home / args.row, args.seat_app, Path(args.repo)))
        return 0
    try:
        pages = parse_pages(args.pages)
    except ValueError:
        print("READ bad_pages", file=sys.stderr)
        return 2
    got = read_pages(home / args.row, args.file, pages)
    if not got["ok"]:
        print(f"READ {args.row} {got['error']}")
        return 1
    if got["text"]:
        print(got["text"])
    print(str(home / args.row / PREPARED / INDEX))
    print(f"READ {args.row} read {','.join(map(str, got['read'])) or 'none'} no_text {','.join(map(str, got['no_text'])) or 'none'}")  # fmt: skip
    return 0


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
    "read_pages",
    "records_dir",
]
