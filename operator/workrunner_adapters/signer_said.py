"""What the signing attorney wrote in the matter's saved emails, laid beside the row before its check (2026-12-23).

WHY. A signing attorney's instruction for a pleading sat in two saved emails of the matter file, among 80 saved
emails of 119 files. The lead fetched 23 of the 80, not those two, and the draft broke the instruction; a later row
fetched 82 and came out right. Which saved emails were read was the lead's choice, and nothing put the signer's own
words from the matter file in front of the check.

WHAT IT DOES. Once the signer is settled (``row_tools library``, or ``row_tools signer-scan <row>``), a run detached
from the lead reads the matter's saved emails (.msg and .eml rows of the listing the row already holds,
``case-files/listing.json``: it never lists the matter itself), newest first. A file the lead already fetched is read
from disk; the rest are pulled one at a time and deleted once read. Each email is split into its messages
(jobs/negotiation/messages.py). A message is the signer's when its sender carries an address the firm's roster gives
the signer; with no address at all, when the signer's roster name stands in it and no other roster attorney's does.
The email's own head is laid as the signer's own email; a quoted or forwarded block of theirs is laid too, labelled
as quoted. The same words twice are laid once (the earliest sent). The messages go into ``case-files/signer-said.txt``,
outside ``inputs/``, newest first, a day's messages marked as one day's when it holds more than one.

WHILE IT READS. ``row_tools check`` refuses a Word document with :data:`READING` while the run is alive (its pid and
start time, as side_run.py reads them, and never past :data:`WALL_S`); once it has ended, a scan that stopped at a
cap is the note :data:`PARTIAL`. A failure here is a note, never a refusal.

No name, value, matter or document is typed in here.

    python -m workrunner_adapters.signer_said dry <row home>     counts only, files already on disk, no pulls
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any, NamedTuple

#: Where the row's case files are laid out (row_tools ``CASE_FILES``; a test holds the two the same).
CASE = "case-files"
LAID, SUMMARY, MARK, LOCK, OUT, PULLS, PROGRESS = (
    "signer-said.txt",
    "signer-scan.json",
    "signer-scan.pid",
    "signer-scan.lock",
    "signer-scan.out",
    "signer-scan",
    "signer-scan.progress",
)
#: The caps of one run. Measured 2026-12-23: the matter the miss was on held 80 saved emails (168 MB), a large one
#: 1,608 (1.08 GB). 200 emails or 400 MB reads the first whole and the newest of the second; the time one pull takes
#: is not measured, so the run also stops at :data:`WALL_S`, the longest a check waits for it.
MAX_EMAILS = 200
MAX_BYTES = 400 * 1024 * 1024
WALL_S = 25 * 60
#: One saved email larger than this is not pulled (an email of scanned exhibits, never the words it is read for).
MAX_ONE = 40 * 1024 * 1024
#: The most characters laid in ``signer-said.txt``: about what one careful read holds; the rest is named by file.
MAX_CHARS = 60_000
#: The check's code while the run reads, and its note when the run stopped at a cap.
READING, PARTIAL = "signer_emails_being_read", "signer_scan_partial"  # the keys of SAYS below
EXTS = (".msg", ".eml")
_EMAIL = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+")
_spawn = subprocess.Popen  # how the detached run is begun (a test stands in for it)


class Said(NamedTuple):
    fid: str
    sent: str  # ISO date, or "" when the message shows none
    own: bool  # the email's own head, not a quoted or forwarded block
    body: str


# -- whose a message is -----------------------------------------------------------------------------------------


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def roster(home: Path) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """(the signer's roster entry, every other attorney's), as the last library call kept them (attorney_marks
    ``PEOPLE``, ``signer``); (None, []) when nobody is settled or the roster was not kept."""
    from workrunner_adapters import attorney_marks, library_who

    who = library_who.bare(attorney_marks.signer(home)).casefold()
    people = _json(home / "library" / attorney_marks.PEOPLE)
    if not who or not isinstance(people, list):
        return None, []
    mine = next(
        (p for p in people if isinstance(p, dict) and library_who.bare(str(p.get("name"))).casefold() == who), None
    )
    return mine, [p for p in people if isinstance(p, dict) and p is not mine]


def _emails(p: dict[str, Any]) -> set[str]:
    from workrunner_adapters.attorney_marks import EMAIL

    return {str(m[1]).casefold() for m in p.get("marks") or [] if isinstance(m, list) and len(m) == 2 and m[0] == EMAIL}


def _named(p: dict[str, Any], sender: str) -> bool:
    from workrunner_adapters.attorney_marks import _name  # pyright: ignore[reportPrivateUsage] - the one name matcher

    return any(_name(str(n)).search(sender) for n in [*(p.get("names") or []), p.get("name")] if str(n or "").strip())


def theirs(sender: str, mine: dict[str, Any], others: list[dict[str, Any]]) -> bool:
    """Whether a message's sender is the signer: by address when it carries one, else by a name only they have."""
    addresses = {a.casefold() for a in _EMAIL.findall(sender)}
    if addresses:
        return bool(addresses & _emails(mine))
    return _named(mine, sender) and not any(_named(p, sender) for p in others)


def said(text: str, fid: str, mine: dict[str, Any], others: list[dict[str, Any]]) -> list[Said]:
    """The signer's messages in one saved email's text (doc_pages ``email_text``)."""
    from jobs.negotiation import messages  # pyright: ignore[reportMissingImports] - the jobs runner

    lines = text.splitlines()
    if lines and lines[0].startswith("Email: "):  # the subject line email_text writes above the head
        lines = lines[1:]
    out = []
    for m in messages.split("\n".join(lines), ".msg"):
        body = re.sub(r"\A\s*Attachments:[^\n]*\n?", "", m.body).strip()
        if body and not m.is_letter and theirs(m.sender, mine, others):
            out.append(Said(fid, m.sent or "", m.form == messages.EMAIL, body))
    return out


def _digest(body: str) -> str:
    return hashlib.sha256(" ".join(body.casefold().split()).encode("utf-8")).hexdigest()


def kept(found: list[Said]) -> list[Said]:
    """Each set of words once, the earliest sent copy (an own email before a quote of it the same day); newest first,
    a message with no date last."""
    first: dict[str, Said] = {}
    for s in sorted(found, key=lambda s: (s.sent or "9999", not s.own)):
        first.setdefault(_digest(s.body), s)
    dated = sorted((s for s in first.values() if s.sent), key=lambda s: s.sent, reverse=True)
    return dated + [s for s in first.values() if not s.sent]


# -- the file laid out ------------------------------------------------------------------------------------------


def _head(s: Said) -> str:
    whose = "own email" if s.own else f"quoted in {s.fid}'s email"
    return f"=== {s.fid} | {s.sent or 'date not shown'} | {whose} ==="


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
        block += f"{_head(s)}\n{s.body}\n"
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


def emails(listed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The listing's saved emails, newest ``updated`` first, one with no date last."""

    def ext(r: dict[str, Any]) -> str:
        given = str(r.get("ext") or "").lower().lstrip(".")
        return f".{given}" if given else Path(str(r.get("name") or "")).suffix.lower()

    rows = [r for r in listed if isinstance(r, dict) and r.get("id") and ext(r) in EXTS]
    for r in rows:
        r["_ext"] = ext(r)
    return sorted(rows, key=lambda r: str(r.get("updated") or ""), reverse=True)


def _on_disk(home: Path, fid: str) -> Path | None:
    return next(iter(sorted((home / CASE / "files").glob(f"{fid} *"))), None)


class Scan:
    """One run's counts, as the summary keeps them."""

    def __init__(self, total: int) -> None:
        self.total, self.scanned, self.pulled_bytes, self.back_to = total, 0, 0, ""
        self.with_own, self.with_quoted = 0, 0
        self.not_read: list[str] = []
        self.found: list[Said] = []

    def read(self, row: dict[str, Any], text: str, mine: dict[str, Any], others: list[dict[str, Any]]) -> None:
        got = said(text, str(row["id"]), mine, others)
        self.scanned += 1
        self.back_to = str(row.get("updated") or "")[:10] or self.back_to
        self.with_own += any(s.own for s in got)
        self.with_quoted += any(not s.own for s in got)
        self.found += got


def _text(path: Path) -> str:
    from workrunner_adapters.doc_pages import email_text

    return email_text(path)


def _pull(seat: Any, home: Path, matter: str, row: dict[str, Any]) -> Path | str:
    """The email pulled alone into the run's own folder, or why it did not come."""
    folder = home / CASE / PULLS
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = f"{row['id']}{row['_ext']}"
    got = seat(
        "pull_files", {"matter_id": matter, "files": {str(row["id"]): name}, "dest": str(folder), "partial": True}
    )
    if not got.get("ok"):
        return str(got.get("error") or "refused")
    return (
        folder / name if (folder / name).is_file() else str((got.get("failed") or {}).get(str(row["id"])) or "missing")
    )


def _one(seat: Any, home: Path, matter: str, row: dict[str, Any], scan: Scan, who: tuple[Any, Any]) -> None:
    fid, local = str(row["id"]), _on_disk(home, str(row["id"]))
    path: Path | str = local or _pull(seat, home, matter, row)
    if isinstance(path, str):
        scan.not_read.append(f"{fid} {path}")
        return
    try:
        scan.read(row, _text(path), *who)
    except Exception as exc:  # noqa: BLE001 - an email that cannot be read is named, never the end of the run
        scan.not_read.append(f"{fid} unreadable:{type(exc).__name__}")
    finally:
        if local is None:
            path.unlink(missing_ok=True)


def _stopped(home: Path, began: float, stop: Callable[[], bool]) -> bool:
    return (
        stop() or time.monotonic() - began > WALL_S or (home / ".DELIVERED").exists() or (home / "closed.json").exists()
    )


def scan(seat: Any, home: Path, matter: str, stop: Callable[[], bool] = lambda: False) -> dict[str, Any]:
    """Every saved email the caps allow read, ``signer-said.txt`` laid and the summary written; never raises past
    what it reads. ``stop``: a stop asked of the run (SIGTERM)."""
    listed = _json(home / CASE / "listing.json")
    if not isinstance(listed, list):
        return _summary(home, {"ended": "no_listing"})
    mine, others = roster(home)
    if mine is None:
        return _summary(home, {"ended": "no_signer"})
    rows, began = emails(listed), time.monotonic()
    run = Scan(len(rows))
    for n, row in enumerate(rows):
        size = int(row.get("size") or 0)
        local = _on_disk(home, str(row["id"])) is not None
        if not local and size > MAX_ONE:
            run.not_read.append(f"{row['id']} oversize")
            continue
        if n >= MAX_EMAILS or (not local and run.pulled_bytes + size > MAX_BYTES) or _stopped(home, began, stop):
            run.not_read += [f"{r['id']} over_cap" for r in rows[n:]]
            break
        run.pulled_bytes += 0 if local else size
        _one(seat, home, matter, row, run, (mine, others))
        with contextlib.suppress(OSError):
            (home / CASE / PROGRESS).write_text(f"{n + 1} of {len(rows)}", encoding="utf-8")
    shutil.rmtree(home / CASE / PULLS, ignore_errors=True)
    found = kept(run.found)
    laid, chars = lay(home, found, run.not_read)
    return _summary(home, {"ended": "done", "signer": mine.get("name"), "listing": _listing_sha(home),
                           "total": run.total, "scanned": run.scanned, "back_to": run.back_to,
                           "with_own": run.with_own, "with_quoted": run.with_quoted, "messages": len(found),
                           "laid": laid, "chars": chars, "not_read": run.not_read})  # fmt: skip


def _summary(home: Path, doc: dict[str, Any]) -> dict[str, Any]:
    from workrunner_adapters.seat_home import write_whole

    with contextlib.suppress(OSError):
        write_whole(home / CASE / SUMMARY, json.dumps(doc, indent=1))
    return doc


def _listing_sha(home: Path) -> str:
    try:
        return hashlib.sha256((home / CASE / "listing.json").read_bytes()).hexdigest()
    except OSError:
        return ""


# -- alive, started, run ----------------------------------------------------------------------------------------


def alive(home: Path) -> bool:
    """Whether a run holds the row now: its pid begun when its mark says (side_run ``started_at``), within the wall."""
    from workrunner_adapters.side_run import started_at

    try:
        pid, at, began = (home / CASE / MARK).read_text(encoding="utf-8").strip().split("|")
        return bool(at) and started_at(int(pid)) == at and time.time() - float(began) < WALL_S + 120
    except (OSError, ValueError):
        return False


def _mark(home: Path, pid: int) -> None:
    from workrunner_adapters.seat_home import write_whole
    from workrunner_adapters.side_run import started_at

    write_whole(home / CASE / MARK, f"{pid}|{started_at(pid)}|{time.time()}\n")


def wanted(home: Path) -> str:
    """Why no run is started ("" when one is wanted): no listing, no signer, or a scan of this listing for this
    signer already done."""
    if not (home / CASE / "listing.json").is_file():
        return "no_listing"
    mine, _others = roster(home)
    if mine is None:
        return "no_signer"
    last = _json(home / CASE / SUMMARY) or {}
    same = last.get("ended") == "done" and last.get("signer") == mine.get("name")
    return "done" if same and last.get("listing") == _listing_sha(home) else ""


def start(home: Path, rid: str, argv: Sequence[str]) -> str:
    """The run begun detached: ``started``, ``running``, ``done`` (this listing read for this signer already), or
    ``no_listing`` / ``no_signer``. Never waits."""
    (home / CASE).mkdir(parents=True, exist_ok=True)
    with (home / CASE / LOCK).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if alive(home):
            return "running"
        if why := wanted(home):
            return why
        with (home / CASE / OUT).open("a", encoding="utf-8") as out:
            child = _spawn(  # row_tools' own run verb, on this row, with the flags it was given
                [sys.executable, "-m", "workrunner_adapters.row_tools", "signer-scan-run", rid, *argv],
                stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True,
            )  # fmt: skip
        _mark(home, child.pid)
    return "started"


def run(seat: Any, home: Path, row: dict[str, Any]) -> str:
    """The detached run: its own mark first, a stop (SIGTERM) heard, the mark taken away as it ends."""
    held = (home / CASE / MARK).read_text(encoding="utf-8").split("|")[0] if (home / CASE / MARK).is_file() else ""
    if alive(home) and held != str(os.getpid()):
        return "running"  # another run holds the row
    (home / CASE / PROGRESS).unlink(missing_ok=True)
    stop: list[bool] = []
    signal.signal(signal.SIGTERM, lambda *_a: stop.append(True))
    seat.stopping = lambda: bool(stop)  # the seat's retries read it (seat_calls.RealSeat)
    _mark(home, os.getpid())
    try:
        got = scan(seat, home, str(row.get("matter_id") or ""), lambda: bool(stop))
    finally:
        with contextlib.suppress(OSError):
            if (home / CASE / MARK).read_text(encoding="utf-8").split("|")[0] == str(os.getpid()):
                (home / CASE / MARK).unlink()
    return str(got.get("ended") or "done")


def verb(seat: Any, home: Path, rid: str, row: dict[str, Any], name: str, argv: Sequence[str]) -> str:
    """``signer-scan`` (start it) and ``signer-scan-run`` (the run it starts), for row_tools."""
    if name == "signer-scan-run":
        return run(seat, home, row)
    got = start(home, rid, argv)
    for line in told(home):
        print(line)
    return got


def after(home: Path, rid: str, argv: Sequence[str] | None, end: str) -> str:
    """``end`` of a row tool, after where the signer's emails stand (:func:`told`); with ``argv`` (``list`` and
    ``library``), the run started first when that tool ended well and one is wanted."""
    if argv is not None and end[:1].isdigit() and not wanted(home):
        start(home, rid, argv)
    for line in told(home):
        print(line)
    return end


# -- what the lead and the check are told -----------------------------------------------------------------------


def told(home: Path) -> list[str]:
    """The lines row_tools prints wherever ``signer-said.txt`` matters: where the scan stands and what binds."""
    if alive(home):
        return [f"SIGNER SAID still being read: {READING_SAY}"]
    last = _json(home / CASE / SUMMARY) or {}
    if last.get("ended") == "no_listing":
        return ["SIGNER SAID not read: the row holds no listing of the case; run row_tools `list`, then `signer-scan`"]
    if last.get("ended") != "done":
        return []
    k, total, n = int(last.get("scanned") or 0), int(last.get("total") or 0), int(last.get("messages") or 0)
    count = "none" if n == 0 and k == total else f"{n} messages"
    since = f", back to {last.get('back_to')}" if last.get("back_to") else ""
    out = [f"SIGNER SAID {home / CASE / LAID} {count}; scanned {k} of {total} saved emails, newest first{since}"]
    missed = list(last.get("not_read") or [])
    out += [f"NOT READ {n}" for n in missed[:10]]
    if len(missed) > 10:
        out.append(f"NOT READ and {len(missed) - 10} more, named in {home / CASE / LAID}")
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
SAYS: dict[str, str] = {"signer_emails_being_read": READING_SAY, "signer_scan_partial": PARTIAL_SAY}
BY_VERB: dict[tuple[str, str], str] = {
    ("signer-scan", "no_listing"): "The row holds no listing of its case, so the signer's emails were not read: run "
    "row_tools `list`, then `signer-scan` <row> again.",
    ("signer-scan", "no_signer"): "No signer is settled for this row, so whose emails to read is not known: run "
    "row_tools `library` (with --for when you know who signs); it starts the reading itself.",
}


def check(home: Path, word: bool, replay: bool) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(findings, notes) for the check: a Word document refused while the run is alive; a capped scan noted."""
    if replay or not word:
        return [], []
    try:
        if alive(home):
            return [{"code": READING, "what": _progress(home)}], []
        last = _json(home / CASE / SUMMARY) or {}
        k, total = int(last.get("scanned") or 0), int(last.get("total") or 0)
        if last.get("ended") == "done" and k < total:
            return [], [{"code": PARTIAL, "what": f"{k} of {total}"}]
    except Exception:  # noqa: BLE001 - a failure here is a note, never a refusal
        return [], [{"code": PARTIAL, "what": "the scan's record could not be read"}]
    return [], []


def _progress(home: Path) -> str:
    """How far the live run has come, so a second refusal is not the same as the first (ops-monitor's repeat)."""
    try:
        return f"{(home / CASE / PROGRESS).read_text(encoding='utf-8').strip()} saved emails read"
    except OSError:
        return "just started"


# -- the dry count ----------------------------------------------------------------------------------------------


def dry(home: Path) -> list[str]:
    """Counts only, from the files already on disk: never a pull, a name or a word."""
    listed = _json(home / CASE / "listing.json")
    if not isinstance(listed, list):
        return ["no listing"]
    mine, others = roster(home)
    if mine is None:
        return ["no signer settled"]
    rows = emails(listed)
    run = Scan(len(rows))
    for row in rows:
        path = _on_disk(home, str(row["id"]))
        if path is None:
            continue
        try:
            run.read(row, _text(path), mine, others)
        except Exception as exc:  # noqa: BLE001 - counted, never printed
            run.not_read.append(type(exc).__name__)
    found = kept(run.found)
    chars = sum(len(_head(s)) + len(s.body) + 2 for s in found)
    return [f"emails {run.total}", f"on disk {run.scanned + len(run.not_read)}", f"scanned {run.scanned}",
            f"with own {run.with_own}", f"with quoted {run.with_quoted}", f"messages {len(found)}",
            f"not read {len(run.not_read)}", f"chars {min(chars, MAX_CHARS)} of {chars}"]  # fmt: skip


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


__all__ = ["PARTIAL", "READING", "Said", "alive", "check", "dry", "kept", "said", "scan", "start", "theirs", "told"]
