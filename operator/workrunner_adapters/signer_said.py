"""What the signing attorney wrote in the matter's saved emails, laid beside the row before its check (2026-12-23).

WHY. A signing attorney's instruction for a pleading sat in two saved emails of the matter file, among 80 saved
emails of 119 files. The lead fetched 23 of the 80, not those two, and the draft broke the instruction; a later row
fetched 82 and came out right. Which saved emails were read was the lead's choice, and nothing put the signer's own
words from the matter file in front of the check.

WHAT IT DOES. Once the signer is settled and the row holds its listing (``case-files/listing.json``: it never lists
the matter itself), a run detached from the lead reads the matter's saved emails (.msg and .eml), newest saved first:
begun by the first of ``list``, ``fetch``, ``library`` or ``check`` that finds one wanted (``signer-scan`` too). A
file the lead already fetched is read from disk; the rest are pulled one at a time into the run's own folder and
deleted once read. Whose a message is, and what an email holds, is signer_read.py. The messages go into
``case-files/signer-said.txt``, outside ``inputs/``, newest sent first, a day's messages marked as one day's when it
holds more than one.

WHAT IS WANTED. A scan is wanted when none was finished for the row's current signer over the row's current saved
emails (each email's id and saved date): a signer settled anew, or a new or changed email, begins one; what an
earlier run read of unchanged emails is carried, not read again (signer_read ``carried``).

WHILE IT READS. The check refuses a Word document with :data:`READING` while a run holds the row (its pid and start
time, as side_run.py reads them, and never past the wall), at once; only the lead's own ``row_tools check`` waits
for it first, up to :data:`WAIT_S` (:func:`settle`), so the monitor's tick is never held. A READING alone is no
check failure to the monitor, which tries again next tick without resuming the lead (handover_from_worker
``UNREAD``). A finished scan with messages no row tool has shown is refused once as :data:`UNSEEN`, the refusal
itself showing it. Once ended, a scan stopped at a cap is the note :data:`PARTIAL`. A failure here is a note, never
a refusal.

LIMITS. One email over :data:`MAX_ONE`, pulled or already on disk, is named, not read. An email is kept as begun
before it is read, so one a run died reading is named ``read_died`` and not read again. Pulls are held to the seat's
load across rows (signer_share.py): one scan pulling per matter, two per workspace, and a matter's finished reads
shared by its rows.

ONE RUN AT A TIME. The run writes only while its own pid holds the mark and it is inside the wall; a run that finds
itself otherwise ends without writing. Its pulls are in a folder of its own pid.

No name, value, matter or document is typed in here.

    python -m workrunner_adapters.signer_said dry <row home>     counts only, files already on disk, no pulls
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

from workrunner_adapters import signer_read as rd
from workrunner_adapters import signer_share
from workrunner_adapters.signer_read import Said, kept, said, theirs

#: Where the row's case files are laid out (row_tools ``CASE_FILES``; a test holds the two the same).
CASE = rd.CASE
LAID, SUMMARY, MARK, LOCK, OUT, PULLS, PROGRESS, ARGV, SEEN = (
    "signer-said.txt",
    "signer-scan.json",
    "signer-scan.pid",
    "signer-scan.lock",
    "signer-scan.out",
    "signer-pulls",
    "signer-scan.progress",
    "signer-scan.argv",
    "signer-said.seen",
)
#: The caps of one run. Measured 2026-12-23: the matter the miss was on held 80 saved emails (168 MB), a large one
#: 1,608 (1.08 GB). 200 emails read or 400 MB pulled reads the first whole and the newest of the second; the time
#: one pull takes is not measured, so the run also stops at :data:`WALL_S`, the longest a check waits for it.
MAX_EMAILS = 200
MAX_BYTES = 400 * 1024 * 1024
WALL_S = 25 * 60
#: A run writes nothing after WALL_S + this (its last pull begun inside the wall ends within signer_read's bound);
#: another is not waited on after WALL_S + LATE_S, so the two never both write.
WRITE_S, LATE_S = rd.PULL_TIMEOUT_S + 10, rd.PULL_TIMEOUT_S + 30
#: One saved email larger than this is not pulled (an email of scanned exhibits, never the words it is read for).
MAX_ONE = 40 * 1024 * 1024
#: The most characters laid in ``signer-said.txt``: about what one careful read holds; the rest is named by file.
MAX_CHARS = 60_000
#: How long the check waits in-process for a live run before it refuses, polled every WAIT_EVERY_S: a scan nearly done
#: costs no refusal at all.
WAIT_S, WAIT_EVERY_S = 60, 2
#: The check's code while the run reads; its code when a finished scan was never yet printed to the lead (a row tool
#: prints it, :func:`told`); its note when the run stopped at a cap.
READING, UNSEEN, PARTIAL = "signer_emails_being_read", "signer_said_not_yet_shown", "signer_scan_partial"
_spawn = subprocess.Popen  # how the detached run is begun (a test stands in for it)


def _text(path: Path) -> str:
    from workrunner_adapters.doc_pages import email_text

    return email_text(path)


# -- the file laid out ------------------------------------------------------------------------------------------


def _head(s: Said) -> str:
    whose = "own email" if s.own else f"quoted in {s.fid}'s email"
    return f"=== {s.fid} | {s.sent or 'date not shown'} | {whose} ==="


def _block(s: Said) -> str:
    answered = f"--- the message it answers, not the signer's words ---\n{s.parent}\n" if s.parent else ""
    return f"{_head(s)}\n{s.body}\n{answered}"


def lay(home: Path, found: list[Said], not_read: list[str]) -> tuple[int, int]:
    """``signer-said.txt`` written whole: (messages laid, characters). Messages past :data:`MAX_CHARS` are named."""
    from workrunner_adapters.seat_home import write_whole

    days: dict[str, int] = {}
    for s in found:
        days[s.sent] = days.get(s.sent, 0) + 1
    parts, more, size, shown = [], list[str](), 0, set[str]()
    for s in found:
        tie = s.sent and days[s.sent] > 1 and s.sent not in shown
        block = f"--- {days[s.sent]} messages dated {s.sent}: which came first is not known ---\n" if tie else ""
        block += _block(s)
        if size + len(block) > MAX_CHARS:
            more.append(s.fid)
            continue
        shown.add(s.sent)
        parts.append(block)
        size += len(block)
    tail = [*([f"(more: {' '.join(dict.fromkeys(more))})"] if more else []), *(f"NOT READ {n}" for n in not_read)]
    write_whole(home / CASE / LAID, "\n".join([*parts, *tail]) + "\n")
    return len(parts), size


# -- the run ----------------------------------------------------------------------------------------------------


def _on_disk(home: Path, fid: str) -> Path | None:
    return next(iter(sorted((home / CASE / "files").glob(f"{fid} *"))), None)


class Scan:
    """One run's counts, as the summary keeps them, and what it read by email id (signer_read ``carried``)."""

    def __init__(self, total: int, carried: dict[str, dict[str, Any]]) -> None:
        self.total, self.scanned, self.read_now, self.pulled_bytes, self.back_to = total, 0, 0, 0, ""
        self.with_own, self.with_quoted = 0, 0
        self.not_read: list[str] = []
        self.found: list[Said] = []
        self.carried, self.read = carried, dict[str, dict[str, Any]]()

    def took(self, row: dict[str, Any], got: list[Said]) -> None:
        self.scanned += 1
        self.back_to = str(row.get("updated") or "")[:10] or self.back_to
        self.with_own += any(s.own for s in got)
        self.with_quoted += any(not s.own for s in got)
        self.found += got
        self.read[str(row["id"])] = rd.entry(str(row.get("updated") or ""), got)

    def reuse(self, row: dict[str, Any]) -> bool:
        """Whether an earlier read of this email (same saved date) stands: its messages taken, or, one a run died
        reading, named ``read_died`` and never read again."""
        fid = str(row["id"])
        e = self.carried.get(fid)
        if e is None or e.get("updated") != str(row.get("updated") or ""):
            return False
        if e.get("begun") is True:
            self.not_read.append(f"{fid} read_died")
            self.read[fid] = e
        else:
            self.took(row, rd.unkept(e))
        return True


def _one(
    seat: Any, home: Path, folder: Path, matter: str, row: dict[str, Any], run: Scan, who: tuple[Any, Any]
) -> None:
    fid, local = str(row["id"]), _on_disk(home, str(row["id"]))
    path: Path | str = local or rd.pull(seat, folder, matter, row)
    if isinstance(path, str):
        run.not_read.append(f"{fid} {path}")
        return
    try:
        run.took(row, said(_text(path), fid, *who))
    except Exception as exc:  # noqa: BLE001 - an email that cannot be read is named, never the end of the run
        run.not_read.append(f"{fid} unreadable:{type(exc).__name__}")
    finally:
        if local is None:
            path.unlink(missing_ok=True)


def _stopped(home: Path, began: float, stop: Callable[[], bool]) -> bool:
    return (
        stop() or time.monotonic() - began > WALL_S or (home / ".DELIVERED").exists() or (home / "closed.json").exists()
    )


def _capped(row: dict[str, Any], local: bool, run: Scan) -> bool:
    return run.read_now >= MAX_EMAILS or (not local and run.pulled_bytes + int(row.get("size") or 0) > MAX_BYTES)


def scan(seat: Any, home: Path, matter: str, stop: Callable[[], bool] = lambda: False,
         ours: Callable[[], bool] = lambda: True) -> dict[str, Any]:  # fmt: skip
    """Every saved email the caps allow read, ``signer-said.txt`` laid and the summary written while ``ours()``
    (this run holds the row, inside its wall); never raises past what it reads. ``stop``: a stop asked (SIGTERM)."""
    listed = rd.load(home / CASE / "listing.json")
    if not isinstance(listed, list):
        return _summary(home, {"ended": "no_listing"})
    mine, others = rd.roster(home)
    if mine is None:
        return _summary(home, {"ended": "no_signer"})
    rows, began, who = rd.emails(listed), time.monotonic(), (str(mine.get("name")), rd.roster_key(mine, others))
    run = Scan(len(rows), {**signer_share.carried(home, matter, *who), **rd.carried(home / CASE / rd.READ, *who)})
    gate, folder = signer_share.Gate(home, matter), home / CASE / f"{PULLS}-{os.getpid()}"
    try:
        _loop(seat, home, folder, matter, rows, run, (mine, others), who, gate, began, stop, ours)
    finally:
        gate.leave()
        shutil.rmtree(folder, ignore_errors=True)
    if not ours():
        return {"ended": "abandoned"}  # another run holds the row, or this one is past its wall: nothing written
    found = kept(run.found)
    laid, chars = lay(home, found, run.not_read)
    return _summary(home, {"ended": "done", "signer": who[0], "roster": who[1], "emails": rd.pairs(rows),
                           "total": run.total, "scanned": run.scanned, "back_to": run.back_to,
                           "with_own": run.with_own, "with_quoted": run.with_quoted, "messages": len(found),
                           "laid": laid, "chars": chars, "not_read": run.not_read, "at": str(time.time())})  # fmt: skip


def _too_large(home: Path, row: dict[str, Any]) -> str:
    """Why an email is not read for its size: a pull over :data:`MAX_ONE` by its listed size, a file already on
    disk over it by its own; "" when it is read."""
    local = _on_disk(home, str(row["id"]))
    if local is not None:
        return "too_large" if local.stat().st_size > MAX_ONE else ""
    return "oversize" if int(row.get("size") or 0) > MAX_ONE else ""


def _loop(seat: Any, home: Path, folder: Path, matter: str, rows: list[dict[str, Any]], run: Scan, people: tuple[Any, Any],
          who: tuple[str, str], gate: signer_share.Gate, began: float, stop: Callable[[], bool],
          ours: Callable[[], bool]) -> None:  # fmt: skip
    shared = False
    for n, row in enumerate(rows):
        fid = str(row["id"])
        if run.reuse(row):
            continue
        if why := _too_large(home, row):
            run.not_read.append(f"{fid} {why}")
            continue
        local = _on_disk(home, fid) is not None
        if _capped(row, local, run) or _stopped(home, began, stop):
            run.not_read += [f"{r['id']} over_cap" for r in rows[n:] if str(r["id"]) not in run.carried]
            return
        if not local and not rd.rehearsal(seat):
            if not gate.enter(began + WALL_S, stop):  # the seat's load: one scan per matter, SLOTS a workspace
                run.not_read += [f"{r['id']} seat_busy" for r in rows[n:] if str(r["id"]) not in run.carried]
                return
            if not shared:  # what another row of the matter read while this one waited
                shared, before = True, set(run.carried)
                run.carried.update(
                    {k: v for k, v in signer_share.carried(home, matter, *who).items() if k not in before}
                )
                if run.reuse(row):
                    continue
        run.pulled_bytes += 0 if local else int(row.get("size") or 0)
        run.read_now += 1
        if ours():
            rd.keep(
                home / CASE / rd.READ, *who, {**run.carried, **run.read, fid: rd.begun(str(row.get("updated") or ""))}
            )
        _one(seat, home, folder, matter, row, run, people)
        if ours():
            rd.keep(home / CASE / rd.READ, *who, {**run.carried, **run.read})
            signer_share.share(home, matter, *who, {fid: run.read[fid]} if fid in run.read else {})
            with contextlib.suppress(OSError):
                (home / CASE / PROGRESS).write_text(f"{n + 1} of {len(rows)}", encoding="utf-8")


def _summary(home: Path, doc: dict[str, Any]) -> dict[str, Any]:
    from workrunner_adapters.seat_home import write_whole

    with contextlib.suppress(OSError):
        write_whole(home / CASE / SUMMARY, json.dumps(doc, indent=1))
    return doc


# -- alive, wanted, started, run --------------------------------------------------------------------------------


def _held(home: Path) -> list[str]:
    try:
        return (home / CASE / MARK).read_text(encoding="utf-8").strip().split("|")
    except OSError:
        return []


def alive(home: Path) -> bool:
    """Whether a run holds the row now: its pid begun when its mark says (side_run ``started_at``), within the wall."""
    from workrunner_adapters.side_run import started_at

    try:
        pid, at, began = _held(home)
        return bool(at) and started_at(int(pid)) == at and time.time() - float(began) < WALL_S + LATE_S
    except ValueError:
        return False


def _mark(home: Path, pid: int) -> None:
    from workrunner_adapters.seat_home import write_whole
    from workrunner_adapters.side_run import started_at

    write_whole(home / CASE / MARK, f"{pid}|{started_at(pid)}|{time.time()}\n")


def wanted(home: Path) -> str:
    """Why no run is started ("" when one is wanted): no listing, no signer, or a scan of these saved emails for
    this signer already done."""
    listed = rd.load(home / CASE / "listing.json")
    if not isinstance(listed, list):
        return "no_listing"
    mine, _others = rd.roster(home)
    if mine is None:
        return "no_signer"
    last = rd.load(home / CASE / SUMMARY) or {}
    same = last.get("ended") == "done" and (last.get("signer"), last.get("roster")) == (
        mine.get("name"),
        rd.roster_key(mine, _others),
    )
    return "done" if same and last.get("emails") == rd.pairs(rd.emails(listed)) else ""


def start(home: Path, rid: str, argv: Sequence[str] | None) -> str:
    """The run begun detached: ``started``, ``running``, ``done`` (these emails read for this signer already), or
    ``no_listing`` / ``no_signer``. Never waits. ``argv`` None: the flags the row's last start was given."""
    (home / CASE).mkdir(parents=True, exist_ok=True)
    with (home / CASE / LOCK).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if alive(home):
            return "running"
        if why := wanted(home):
            return why
        flags = list(argv) if argv is not None else list(rd.load(home / CASE / ARGV) or [])
        (home / CASE / ARGV).write_text(json.dumps(flags), encoding="utf-8")
        with (home / CASE / OUT).open("a", encoding="utf-8") as out:
            child = _spawn(  # row_tools' own run verb, on this row, with the flags it was given
                [sys.executable, "-m", "workrunner_adapters.row_tools", "signer-scan-run", rid, *flags],
                stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True,
            )  # fmt: skip
        _mark(home, child.pid)
    return "started"


def run(seat: Any, home: Path, row: dict[str, Any]) -> str:
    """The detached run: its own mark first, a stop (SIGTERM) heard, no seat retries (signer_read ``pull``), the
    mark taken away as it ends."""
    held = _held(home)[:1]
    if alive(home) and held != [str(os.getpid())]:
        return "running"  # another run holds the row
    for left in (home / CASE).glob(f"{PULLS}-*"):  # a killed run's pulls: no run but this one holds the row
        shutil.rmtree(left, ignore_errors=True)
    (home / CASE / PROGRESS).unlink(missing_ok=True)
    stop: list[bool] = []
    signal.signal(signal.SIGTERM, lambda *_a: stop.append(True))
    seat.stopping = lambda: True  # the seat's own retries are not taken (seat_calls.RealSeat): one try, bounded
    _mark(home, os.getpid())
    began = time.monotonic()
    try:
        got = scan(seat, home, str(row.get("matter_id") or ""), lambda: bool(stop), lambda: _ours(home, began))
    finally:
        with contextlib.suppress(OSError):
            if _held(home)[:1] == [str(os.getpid())]:
                (home / CASE / MARK).unlink()
    return str(got.get("ended") or "done")


def _ours(home: Path, began: float) -> bool:
    """Whether this run may still write: its pid holds the mark and it is inside its wall."""
    return _held(home)[:1] == [str(os.getpid())] and time.monotonic() - began < WALL_S + WRITE_S


def verb(seat: Any, home: Path, rid: str, row: dict[str, Any], name: str, argv: Sequence[str]) -> str:
    """``signer-scan`` (start it) and ``signer-scan-run`` (the run it starts), for row_tools."""
    if name == "signer-scan-run":
        return run(seat, home, row)
    got = start(home, rid, argv)
    for line in told(home):
        print(line)
    return got


def after(home: Path, rid: str, argv: Sequence[str] | None, end: str) -> str:
    """``end`` of a row tool, after where the signer's emails stand (:func:`told`); the run started first when that
    tool ended well and one is wanted (``argv`` None: the flags of the row's last start)."""
    if end[:1].isdigit() or end == "ok" or end.startswith("failed"):
        with contextlib.suppress(OSError):
            start(home, rid, argv)
    for line in told(home):
        print(line)
    return end


# -- what the lead and the check are told -----------------------------------------------------------------------


def told(home: Path) -> list[str]:
    """The lines row_tools prints wherever ``signer-said.txt`` matters: where the scan stands and what binds."""
    if alive(home):
        return [f"SIGNER SAID still being read: {READING_SAY}"]
    last = rd.load(home / CASE / SUMMARY) or {}
    if last.get("ended") == "no_listing":
        return ["SIGNER SAID not read: the row holds no listing of the case; run row_tools `list`, then `signer-scan`"]
    if last.get("ended") != "done" or wanted(home) != "done":  # not one for this signer over these emails
        return [] if wanted(home) else ["SIGNER SAID not read for this signer and these emails: run `signer-scan`"]
    k, total, n = int(last.get("scanned") or 0), int(last.get("total") or 0), int(last.get("messages") or 0)
    count = "none" if n == 0 and k == total else f"{n} messages"
    since = f", back to one saved {last.get('back_to')}" if last.get("back_to") else ""
    out = [f"SIGNER SAID {home / CASE / LAID} {count}; scanned {k} of {total} saved emails, newest saved first{since}"]
    missed = list(last.get("not_read") or [])
    out += [f"NOT READ {n}" for n in missed[:10]]
    if len(missed) > 10:
        out.append(f"NOT READ and {len(missed) - 10} more, named in {home / CASE / LAID}")
    _show(home, last)
    return [*out, BINDS]


BINDS = ("Each sentence there in which the signer says how this document is to be written binds it; a later-dated "
         "one governs an earlier, and the request governs over all.")  # fmt: skip
READING_SAY = ("The signing attorney's own emails in the matter file are still being read into "
               "case-files/signer-said.txt. Change nothing for this: run row_tools `check` again shortly, and once it "
               "is past this, have the helper walk signer-said.txt against the document before you end.")  # fmt: skip
PARTIAL_SAY = ("Only the newest of the matter's saved emails were read for the signer's own words ({what}): an older "
               "instruction may be in the rest. If the request or thread points to one, row_tools `fetch` it and read "
               "it.")  # fmt: skip


#: The words for this file's codes (lead_says spreads them in): the check's, and ``signer-scan``'s ends.
UNSEEN_SAY = ("The signing attorney's own emails in the matter file were read into case-files/signer-said.txt "
              "({what}) after you last ran a row tool: have the helper walk it against the document, change what it "
              "settles, and end again.")  # fmt: skip
SAYS: dict[str, str] = {"signer_emails_being_read": READING_SAY, "signer_said_not_yet_shown": UNSEEN_SAY,
                        "signer_scan_partial": PARTIAL_SAY}  # fmt: skip
BY_VERB: dict[tuple[str, str], str] = {
    ("signer-scan", "no_listing"): "The row holds no listing of its case, so the signer's emails were not read: run "
    "row_tools `list`, then `signer-scan` <row> again.",
    ("signer-scan", "no_signer"): "No signer is settled for this row, so whose emails to read is not known: run "
    "row_tools `library` (with --for when you know who signs); it starts the reading itself.",
}


def settle(home: Path, rid: str, argv: Sequence[str]) -> None:
    """Before the lead's own ``row_tools check`` (never the finish's, whose tick waits instead): a wanted run begun,
    then waited for up to :data:`WAIT_S`, so a scan nearly done costs no refusal."""
    with contextlib.suppress(OSError):
        start(home, rid, argv)
    until = time.monotonic() + WAIT_S
    while alive(home) and time.monotonic() < until:
        time.sleep(WAIT_EVERY_S)


def check(home: Path, word: bool, replay: bool) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(findings, notes) for the check, at once: a Word document refused while a run reads (one wanted for the
    current signer, roster and emails is begun first, with the row's own flags); a finished scan with messages that
    no row tool has shown the lead, refused once (the refusal shows it); a capped scan noted."""
    if replay or not word:
        return [], []
    try:
        if not alive(home) and wanted(home) == "":
            start(home, home.name, None)
        if alive(home):
            return [{"code": READING, "what": _progress(home)}], []
        last = rd.load(home / CASE / SUMMARY) or {}
        k, total, n = int(last.get("scanned") or 0), int(last.get("total") or 0), int(last.get("messages") or 0)
        if last.get("ended") != "done" or wanted(home) != "done":
            return [], []
        unseen = n > 0 and _seen(home) != str(last.get("at"))
        if unseen:
            _show(home, last)
        return [{"code": UNSEEN, "what": f"{n} messages, {home / CASE / LAID}"}] if unseen else [], (
            [{"code": PARTIAL, "what": f"{k} of {total}"}] if k < total else []
        )
    except Exception:  # noqa: BLE001 - a failure here is a note, never a refusal
        return [], [{"code": PARTIAL, "what": "the scan's record could not be read"}]


def _show(home: Path, last: dict[str, Any]) -> None:
    """The finished scan marked shown: by a row tool's SIGNER SAID line, or by the check's own refusal of it."""
    with contextlib.suppress(OSError):
        (home / CASE / SEEN).write_text(str(last.get("at")), encoding="utf-8")


def _seen(home: Path) -> str:
    try:
        return (home / CASE / SEEN).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _progress(home: Path) -> str:
    """How far the live run has come."""
    try:
        return f"{(home / CASE / PROGRESS).read_text(encoding='utf-8').strip()} saved emails read"
    except OSError:
        return "just started"


# -- the dry count ----------------------------------------------------------------------------------------------


def dry(home: Path) -> list[str]:
    """Counts only, from the files already on disk: never a pull, a name or a word."""
    listed = rd.load(home / CASE / "listing.json")
    if not isinstance(listed, list):
        return ["no listing"]
    mine, others = rd.roster(home)
    if mine is None:
        return ["no signer settled"]
    rows = rd.emails(listed)
    run, failed = Scan(len(rows), {}), 0
    for row in rows:
        path = _on_disk(home, str(row["id"]))
        if path is None or path.stat().st_size > MAX_ONE:
            continue
        try:
            run.took(row, said(_text(path), str(row["id"]), mine, others))
        except Exception:  # noqa: BLE001 - counted, never printed
            failed += 1
    found = kept(run.found)
    chars = sum(len(_block(s)) + 1 for s in found)
    return [f"emails {run.total}", f"on disk {run.scanned + failed}", f"scanned {run.scanned}",
            f"with own {run.with_own}", f"with quoted {run.with_quoted}", f"messages {len(found)}",
            f"not read {failed}", f"chars {min(chars, MAX_CHARS)} of {chars}"]  # fmt: skip


def lines(items: Iterator[str]) -> None:
    for line in items:
        print(line)


def main(argv: list[str] | None = None) -> int:
    given = sys.argv[1:] if argv is None else argv
    if len(given) != 2 or given[0] != "dry":
        print("usage: python -m workrunner_adapters.signer_said dry <row home>")
        return 2
    lines(iter(dry(Path(given[1]))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "PARTIAL",
    "READING",
    "UNSEEN",
    "Said",
    "alive",
    "check",
    "dry",
    "kept",
    "said",
    "scan",
    "start",
    "theirs",
    "told",
]
