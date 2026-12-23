"""The lead's reach into its own rows on the seat, over calls that already exist. Reads only: nothing here files,
sends or ends a row (the finish does, bin/ops-monitor).

    python -m workrunner_adapters.row_tools <verb> <row> [args] [--seat-app A] [--repo R] [--home ~/workrunner]

* ``thread <row>``: the request and its whole thread laid out again (``inputs/request/``), and every message in
  the conversation since the claim in ``thread/`` (``answer_thread``); the files attached to every message, the
  request email's and those before the claim included, in ``thread/files/`` (``answer_file``). Where the
  Operator's own turn on the email left a note of what it did on the file (the whole-email hand-over), it is
  laid out as ``inputs/request/seat-note.txt`` and printed as ``SEAT NOTE <path>``; none, nothing is printed.
* ``new <row> [--since <ISO UTC>]``: how many emails arrived in the row's conversation since then (by default the newest
  message the lead's last ``thread`` laid out, else the claim), from anyone, the Operator's own and one the seat took as a request
  of its own left out. bin/ops-monitor asks it before staging and before the finish.
* ``matter <row> <number> <id>``: set the row's matter when the row names none, or replace the workspace's own
  choice before staging (lead_seat ``set_matter``; the seat's refusal is the code).
* ``cases <row> <words>``: the firm's matters whose number, title or parties match a name or number from the
  thread (the connector's matter search, and its contacts by name then their matters, as matter_resolution finds a
  matter), one line each: number, id, title, caption and status; ``(more)`` when a search was cut off. Then ``matter``.
* ``list <row>``: every file on the row's matter (``matter_listing``) in ``case-files/listing.json``.
* ``fetch <row> <file id>...``: those files, as the firm has them now, in ``case-files/files/`` (``pull_files``), one
  line each; ``NOT FETCHED <file id> <why>`` for each that did not come; last, ``<count fetched> failed <count>``.
* ``read <row> <file id> <pages e.g. 3-5,9>``: the pages already saved for that file's bytes (the seat's page store,
  then the workspace's), each in ``pages/<file id>/<n>.txt``; then, for a file ``prepare`` laid out, the rest read
  once and paid on the row (prepare_matter ``read``: saved, so no page of the same bytes is paid twice); with no
  prepare, each page's text layer laid out from the fetched file. A page still not read (a scan, an image) is
  named: open it yourself and ``save`` your reading.
* ``save <row> <file id> <page> <reading file>``: the lead's own reading of a page it opened, counted as read; with
  the path of a PDF it will file in place of the file id, for that PDF's bytes and page (result_check reads it): a
  PDF made again, or another put in its place, is read again. A reading saved under a case file's id is never lost.
* ``prepare <row>``: the half-price reading of the whole matter (prepare_matter), started detached; the lead never
  waits on it. Prints ``started``, ``running``, ``ready`` (``prepared/index.json``) or the last code; slow, refused
  or failed means carry on without it. ``prepare-run`` is that detached run: the matter pulled, then prepared.
* ``recipe <row> chronology [-- <client name words>]``: the seat chronology's own route for one client of the row's
  matter, started detached, filing and sending nothing (row_recipe.py); ``recipe <row> status`` prints each
  client's ``running``, ``done <output>`` or code. ``recipe-run`` is that detached run. ``prepare`` and ``recipe``
  are one paid run per row at a time, each reserving its ceiling before it starts (side_run.py), and each ``-run``
  is refused to anything but the run its starter began.
* ``library <row> [<kind>] [--for "<attorney>"]``: the firm's Document Library forms and finished examples for a kind
  (the row's own with none), in ``library/<kind>/base`` and ``library/<kind>/examples``. The kind by any name code knows it by: a
  lane's (``demand``), the kind's, or one slot's own (``demand_letter.litigation``). With nothing under the name, the
  names the library does hold, ending ``0 empty_slot`` for a kind code knows and ``no_such_name`` for any other;
  ``library_unread`` when no name came back, and ``<n> signer_unread`` when whose examples to take was not read.
  Who signs is the lead's to decide: code starts from the sender, when the roster lists them as an attorney, else the
  matter's (library_who.py), prints who was chosen, why and who else is named, and takes another with ``--for``. What
  neither the signer nor the firm has an example of is named, and the other attorneys' examples of it are in
  ``library/<kind>/others``, for content and structure only (library_lead.py). The finished papers are printed first.
* ``related <row>``: this sender's other requests the workspace has had, newest first, each with where its request,
  its thread and its work are, and how it ended (the monitor's line in ``~/outbox``). Needs ``thread`` first, which
  records the sender.
* ``exhibit <row> records|bills|other <letter> <file id>[:without=<pages>]... [--patient-of-record "<name>|<why>"]``:
  an exhibit built from the fetched files and saved pages by the drafting lane's exhibit code (exhibit_tool.py).
* ``check <row> <result.json>``: code's check (result_check.run) on a result before it is ended, ``check.json``,
  pictures of each file's pages, beside its example's, to open (page_pairs.py), and ``exhibits.txt``: every place its
  documents speak of an exhibit, beside the files it holds and the firm's own rules for exhibits, for the lead to
  settle (exhibit_names.py).

Each verb works only on a row this workspace holds a task for (``~/inbox/[task-]monitor-*-<row>.md``), that no
person holds (still_ours.held_by_person) and that the seat still gives as the workspace's. Prints file paths,
counts and codes, never client text; the last line is ``<VERB> <row> <code or count>``.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import traceback
from email.utils import parseaddr
from pathlib import Path
from typing import Any

from workrunner_adapters import lead_says, row_files, row_library, still_ours, tool_says
from workrunner_adapters.seat_calls import SeatCall, error_code
from workrunner_adapters.seat_errors import case_turns, shown_name, unreachable
from workrunner_adapters.seat_home import write_whole as _write_whole

VERBS = (
    "thread",
    "new",
    "cases",
    "matter",
    "list",
    "fetch",
    "read",
    "save",
    "prepare",
    "library",
    "related",
    "check",
    "exhibit",
    "recipe",
    "prepare-run",
    "recipe-run",
    "seat",
    "examples-find",
    "examples-keep",
)
#: Where ``list`` and ``fetch`` lay the case's files out, apart from ``run_job``'s ``<home>/matter`` (a file).
CASE_FILES = "case-files"
#: The verbs that list a whole case and can wait their turn for it (jobs/case_turn.py): nothing files or claims in them.
LISTS = ("list", "prepare-run", "recipe-run")
#: prepare's detached reading: its last line, in the row's home (its claim on the row: side_run.py).
PREPARE_OUT = "prepare.out"
#: The sender of a row's request, as ``thread`` read it: what ``related`` matches on.
REQUESTER = "requester"


def write_whole(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_whole(path, text)


def own_task(ops_home: Path, rid: str) -> bool:
    inbox = ops_home / "inbox"
    return any(inbox.glob(f"monitor-*-{rid}.md")) or any(inbox.glob(f"task-monitor-*-{rid}.md"))


def gate(seat: SeatCall, home: Path, rid: str) -> dict[str, Any] | str:
    """The row as the seat gives it now, or the code refusing the verb."""
    ops_home = still_ours.ops_home(home)
    if not own_task(ops_home, rid):
        return "not_this_sessions_row"
    if still_ours.held_by_person(ops_home, rid):
        return "held_by_person"
    return still_ours.read(seat, rid)


def read_since(home: Path, row: dict[str, Any]) -> str:
    """When the lead last read the row's thread: the newest message ``thread`` laid out (``after-claim.json``), so
    what came after it is new to the lead, on the seat's own clock; else the row's claim."""
    try:
        got = json.loads((home / "thread" / "after-claim.json").read_text(encoding="utf-8"))
        seen = [str(m.get("received_at") or "") for m in got.get("messages") or [] if isinstance(m, dict)]
    except (OSError, ValueError, AttributeError):
        seen = []
    return max([str(row.get("claimed_at") or ""), *seen])


def _ref(value: Any) -> str:
    return str(value or "").strip().strip("<>").lower()


def ours_to_answer(seat: SeatCall, home: Path, msgs: list[dict[str, Any]]) -> set[str]:
    """The queued emails that are this lead's all the same: the request of another open row of the conversation (a
    job that came back to the workspace, its task here and its conversation the same), read from the seat only when
    one is queued."""
    from workrunner_adapters.handover_job import CONVERSATION

    queued = {_ref(m.get("internet_message_id")) for m in msgs if m.get("queued") is True}
    try:
        key = (home / CONVERSATION).read_text(encoding="utf-8").strip()
    except OSError:
        return set()
    if not queued - {""} or not home.parent.is_dir():
        return set()
    ops_home, refs = still_ours.ops_home(home), set()
    for h in home.parent.iterdir():
        try:
            same = h != home and (h / CONVERSATION).read_text(encoding="utf-8").strip() == key
        except OSError:
            same = False
        if same and own_task(ops_home, h.name) and isinstance(got := still_ours.read(seat, h.name), dict):
            refs.add(_ref(got.get("request_ref")))
    return queued & refs


def _queued(m: dict[str, Any], ours: set[str]) -> bool:
    return m.get("queued") is True and _ref(m.get("internet_message_id")) not in ours


def new_mail(seat: SeatCall, row: dict[str, Any], since: str, home: Path | None = None) -> int | str:
    """Every message the seat gives as received in the row's conversation since then (the seat already leaves out
    the Operator's own), but one the seat took as a request of its own (``queued``: its own job answers it), unless
    that job came back to this conversation (:func:`ours_to_answer`)."""
    got = seat("answer_thread", {"request_ref": str(row.get("request_ref") or ""), "since": since})
    if not got.get("ok"):
        return f"thread_{got.get('error') or 'unread'}"
    msgs = [m for m in got.get("messages") or [] if isinstance(m, dict)]
    ours = ours_to_answer(seat, home, msgs) if home else set()
    return sum(1 for m in msgs if not _queued(m, ours))


def thread(seat: SeatCall, home: Path, row: dict[str, Any]) -> str:
    """The request and its thread laid out, and one line printed per message: its id, time, sender and who sent
    it (``ours``: this mailbox sent it, by the Operator or by hand; ``theirs``; ``unknown`` when the seat does not
    say). One of ours names the email it answered (``answers <id>``). After the claim the seat gives the received mail and, apart, what this mailbox sent (``sent``); with no
    ``sent`` it says so plainly. The id of a sent reply is what ``ALREADY ANSWERED`` names."""
    from workrunner_adapters.handover_job import SEAT_TURN_OPEN, lay_out_request_again, write_seat_notes

    # The seat's notes first: a mail the seat cannot give now still leaves them read by this thread (seat_turn).
    note = write_seat_notes(row, home / "inputs" / "request")
    if note is not None:
        print(f"SEAT NOTE {note}")
        print(tool_says.SEAT_NOTE_READ)
    mail = seat("handover_mail", {"owed_id": str(row["id"])})
    if not lay_out_request_again(seat, row, home / "inputs" / "request", mail):
        return "mail_unread"
    since = str(row.get("claimed_at") or "")
    got = seat("answer_thread", {"request_ref": str(row.get("request_ref") or ""), "since": since}) if since else {}
    out = home / "thread"
    files = out / "files"
    files.mkdir(parents=True, exist_ok=True)
    msgs = [m for m in got.get("messages") or [] if isinstance(m, dict)] if got.get("ok") else []
    write_whole(out / "after-claim.json", json.dumps({"requester": got.get("requester"), "messages": msgs}, indent=1))
    if parseaddr(str(got.get("requester") or ""))[1]:
        write_whole(home / REQUESTER, parseaddr(str(got["requester"]))[1].lower() + "\n")
    print(home / "inputs" / "request")
    print(out / "after-claim.json")
    if row.get("seat_turn_open") is True:  # the seat's turn on the email still runs; its note may yet arrive
        print(SEAT_TURN_OPEN)
    if row.get("inferred_matter_id") and not row.get("matter_id"):  # a guess: nothing reads or files on it
        print(
            f"HINT the Operator's last read was case {row.get('inferred_matter_number') or '-'}"
            f" (id {row['inferred_matter_id']}); confirm it from the thread and the parties, then run"
            f" row_tools matter {row['id']} <number> <id>"
        )
    elif not row.get("matter_id"):
        print(tool_says.NO_CASE)
    before = [mail["request"]] + [m for m in mail.get("thread") or [] if isinstance(m, dict)]
    after = [{**m, "ours": False} for m in msgs]  # the seat's received list: the firm's mail only
    sent = got.get("sent") if got.get("ok") else None
    if isinstance(sent, list):
        after += [{**m, "ours": True} for m in sent if isinstance(m, dict)]
    elif since:
        print("sent messages could not be read")
    seen: set[str] = set()
    ours = ours_to_answer(seat, home, msgs)
    marked: set[str] = set()  # which markers a MESSAGE line carried: each one's words follow, once
    for m in sorted(before + after, key=lambda m: str(m.get("received_at") or "")):
        mid = str(m.get("graph_message_id") or m.get("internet_message_id") or "")
        if mid and mid not in seen:
            seen.add(mid)
            who = "unknown" if not isinstance(m.get("ours"), bool) else ("ours" if m["ours"] else "theirs")
            queued = f" {tool_says.QUEUED_MARK}" if _queued(m, ours) else ""
            marked |= {tool_says.QUEUED} if queued else set()
            marked |= {tool_says.ANSWERS} if _answered(m) else set()
            print(f"MESSAGE {mid} {m.get('received_at') or '-'} {_address(m)} {who}{queued}{_answered(m)}")
    for words in (tool_says.QUEUED, tool_says.ANSWERS):
        if words in marked:
            print(words)
    # Every message is named before any file is fetched: a slow file never hides the thread from the lead.
    sys.stdout.flush()
    if not any("attachments" in m or "attachments_unread" in m for m in before):  # an older seat lists none
        print(row_files.OLD_SEAT_FILES)
    fetched = row_files.fetch_files(seat, files, before + msgs)
    for line in fetched:
        print(line)
    if any(line.startswith(tool_says.NOT_FETCHED_MARK + " ") for line in fetched):
        print(tool_says.NOT_FETCHED)  # the lead opens it another way, or says it was left out
    return str(len(msgs))


def _answered(m: dict[str, Any]) -> str:
    """Which email one of our messages answered, as the seat recorded it; nothing from a seat that does not say."""
    if m.get("ours") is not True or "answers" not in m:
        return ""
    mark = tool_says.ANSWERS_MARK
    return f" {mark} {m['answers']}" if m["answers"] else f" {mark}-which-email-unknown"


def _address(m: dict[str, Any]) -> str:
    return parseaddr(str(m.get("sender") or ""))[1].lower() or "-"


def listing(seat: SeatCall, home: Path, row: dict[str, Any]) -> str:
    if not row.get("matter_id"):
        return "no_matter"
    got = seat("matter_listing", {"matter_id": str(row["matter_id"])})
    if not got.get("ok"):
        return f"listing_{got.get('error') or 'unread'}"
    write_whole(home / CASE_FILES / "listing.json", json.dumps(got.get("files") or [], indent=1))
    print(home / CASE_FILES / "listing.json")
    from workrunner_adapters.exhibit_tool import clients, scope

    print(f"CLIENTS {clients(seat, home, row)}")  # whose pages a filed PDF holds is checked against them
    print(f"BILL RULE {scope(seat, home)}")  # which listed files a bills exhibit must hold
    return str(len(got.get("files") or []))


def _listed(home: Path) -> dict[str, dict[str, Any]]:
    try:
        return {str(f.get("id")): f for f in json.loads((home / CASE_FILES / "listing.json").read_text("utf-8"))}
    except (OSError, ValueError):
        return {}


def fetch(seat: SeatCall, home: Path, row: dict[str, Any], ids: list[str]) -> str:
    from workrunner_adapters.names import fitted

    if not row.get("matter_id"):
        return "no_matter"
    listed = _listed(home)
    names = {i: "".join(fitted(f"{i} {shown_name({'id': i, **(listed.get(i) or {})})}".replace("/", "_"))) for i in ids}
    dest = home / CASE_FILES / "files"
    dest.mkdir(parents=True, exist_ok=True)
    was = {i: {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in dest.glob(f"{i} *")} for i in ids}
    got = seat("pull_files", {"matter_id": str(row["matter_id"]), "files": names, "dest": str(dest), "partial": True})
    if not got.get("ok"):
        return f"fetch_{got.get('error') or 'refused'}"
    for fid, sha in (got.get("sha256") or {}).items():
        for old, held in was.get(fid, {}).items():
            if held != sha:  # the firm changed the file: a reading of its earlier pages is none of these
                shutil.rmtree(home / "pages" / fid, ignore_errors=True)
                if old.name != names[fid]:
                    old.unlink(missing_ok=True)
        print(f"{dest / names[fid]} {sha}")
    failed = got.get("failed") or {}
    for fid, why in failed.items():
        print(f"NOT FETCHED {fid} {why}")
    return f"{len(got.get('sha256') or {})} failed {len(failed)}"


def _pages(text: str) -> list[int]:
    from workrunner_adapters.prepare_ondemand import parse_pages

    return parse_pages(text)


def read(seat: SeatCall, home: Path, fid: str, pages: list[int]) -> str:
    from workrunner_adapters import order_pages
    from workrunner_adapters.prepare_reads import INDEX, PREPARED, _SeatStore

    found = sorted((home / CASE_FILES / "files").glob(f"{fid} *"))
    if not found:
        return "fetch_first"
    sha = hashlib.sha256(found[0].read_bytes()).hexdigest()
    got = order_pages.chained(_SeatStore(seat), root=home.parent / "page-store").readings(sha, pages)
    name = found[0].name.partition(" ")[2]
    for n, text in sorted(got.items()):
        write_whole(home / "pages" / fid / f"{n}.txt", f"=== {name} | page {n} ===\n{text}\n")
        print(home / "pages" / fid / f"{n}.txt")
    unsaved = [n for n in pages if n not in got]
    if unsaved:
        unsaved = _paid(home, fid, unsaved)
    if unsaved and not (home / PREPARED / INDEX).exists():
        unsaved = _by_hand(home, fid, found[0], unsaved)
    if unsaved:
        print(f"not saved, open {found[0]} yourself and save your reading of each: pages {','.join(map(str, unsaved))}")
    return f"saved {len(got)} unsaved {len(unsaved)}"


def _by_hand(home: Path, fid: str, path: Path, pages: list[int]) -> list[int]:
    """No prepare (failed, refused or not started): each PDF page's text layer laid out from the fetched file
    (fetched_pages ``lay``). A page with no text (a scan, an image file) is never laid out as read: its reading is the
    paid read's, else the lead's own (``save``). The pages still not read."""
    from workrunner_adapters import fetched_pages

    laid, unread = fetched_pages.lay(home, fid, path, pages)
    for p in laid:
        print(p)
    return unread


def save(home: Path, fid: str, page: str, reading: Path) -> str:
    """The lead's own reading of one page it opened itself, when no read gave one (a scan, an image, the paid read
    refused): saved as that page's, so it counts as read. Only a page of a fetched file."""
    from workrunner_adapters.handover_job import _page_count

    if fid.lower().endswith(".pdf") and Path(fid).is_file():
        return _save_filed(home, Path(fid), page, reading)
    found = sorted((home / CASE_FILES / "files").glob(f"{fid} *"))
    if not found:
        return "fetch_first"
    count = _page_count(home, fid)
    if not page.isdigit() or not count or not 1 <= int(page) <= count:
        return "no_such_page"
    try:
        text = reading.read_text(encoding="utf-8").strip()
    except OSError:
        return "reading_unread"
    from workrunner_adapters.verify_pictures import LEAD_MARK  # the independent read shows such a page as a picture

    out = home / "pages" / fid / f"{int(page)}.txt"
    name = found[0].name.partition(" ")[2]
    write_whole(out, f"=== {name} | page {int(page)} | {LEAD_MARK} ===\n{text or '(blank page)'}\n")
    print(out)
    return "saved 1"


def _save_filed(home: Path, pdf: Path, page: str, reading: Path) -> str:
    """A reading of a page of a PDF the lead will file (one it made: an exhibit of scans, a photograph), kept for
    these very bytes, where result_check reads a page with no text layer: the PDF made again is read again."""
    from workrunner_adapters.exhibit_check import page_texts

    data = pdf.read_bytes()
    count = len(page_texts(data) or [])
    if not page.isdigit() or not 1 <= int(page) <= count:
        return "no_such_page"
    try:
        text = reading.read_text(encoding="utf-8").strip()
    except OSError:
        return "reading_unread"
    print(filed_reading(home, pdf.name, data, int(page), text))
    return "saved 1"


def filed_reading(home: Path, name: str, data: bytes, page: int, text: str) -> Path:
    """A page's reading of a PDF to be filed, by the PDF's bytes and page (result_cites ``filed_key``): any file added,
    removed or made again under the same name has none of it."""
    from workrunner_adapters.result_cites import filed_key

    out = home / "pages" / filed_key(hashlib.sha256(data).hexdigest()) / f"{page}.txt"
    write_whole(out, f"=== {name} | page {page} ===\n{text or '(blank page)'}\n")
    return out


def _ending(ops_home: Path, rid: str) -> str:
    for out in sorted((ops_home / "outbox").glob(f"task-monitor-*-{rid}.md")):
        lines = [x for x in out.read_text(encoding="utf-8", errors="replace").splitlines() if x.startswith("MONITOR ")]
        if lines:
            return lines[-1].split()[2] if len(lines[-1].split()) > 2 else "ended"
    return "open"


def related(home: Path) -> str:
    """This sender's other rows on the workspace, by its recorded address, newest first."""
    try:
        who = (home / REQUESTER).read_text(encoding="utf-8").strip()
    except OSError:
        return "thread_first"
    ops_home = still_ours.ops_home(home)
    others = []
    for h in home.parent.iterdir():
        try:
            same = h != home and (h / REQUESTER).read_text(encoding="utf-8").strip() == who
        except OSError:
            same = False
        if same:
            others.append(h)
    others.sort(key=lambda h: (h / REQUESTER).stat().st_mtime, reverse=True)
    for h in others[:20]:
        work = sorted((ops_home / "work").glob(f"*/handover-{h.name}"))
        print(
            f"{h.name} {_ending(ops_home, h.name)} {h / 'inputs' / 'request'} {h / 'thread'} {work[0] if work else ''}"
        )
    return str(len(others))


def matter(seat: SeatCall, rid: str, rest: list[str]) -> str:
    if len(rest) != 2:
        return "usage"
    from workrunner_adapters.lead_seat import set_matter

    got = set_matter(seat, rid, rest[0], rest[1])
    return f"ok {got.get('matter_id') or ''}".strip() if got.get("ok") else str(got.get("error") or "matter_refused")


def cases(seat: SeatCall, home: Path, rest: list[str]) -> str:
    got = seat("cases", {"words": " ".join(rest)}) if rest else {"ok": False, "error": "usage"}
    if not got.get("ok"):
        return str(got.get("error") or "cases_unread")
    found = [m for m in got.get("matters") or [] if isinstance(m, dict)]
    lines = [" | ".join(str(m.get(k) or "-") for k in ("number", "id", "title", "caption", "status")) for m in found]
    lines += ["(more)"] if got.get("more") is True else []  # a search was cut off: narrow the words
    write_whole(home / "cases.txt", "".join(f"{x}\n" for x in lines))
    print(home / "cases.txt")
    if not found:
        print(tool_says.NO_MATCH)
    return str(len(found))


def prepare(home: Path, rid: str, argv: list[str]) -> str:
    """The reading started detached (side_run.py: its ceiling reserved first, refused while a recipe holds the row),
    or where it stands. Never waits."""
    from workrunner_adapters import side_run
    from workrunner_adapters.prepare_reads import INDEX, PREPARED, READY

    if (home / PREPARED / READY).exists():
        print(home / PREPARED / INDEX)
        return "ready"
    if (side_run.holder(home) or ("",))[0] == "prepare":
        print(tool_says.PREPARE_RUNS)
        return "running"
    begun = [*argv, "prepare-run", rid]  # a failed reading is said, never started (and paid) again
    return reading_failed(home / PREPARE_OUT, rid) or tool_says.said_while(
        side_run.start(home, "prepare", begun, home / PREPARE_OUT), tool_says.PREPARE_RUNS
    )


def reading_failed(out: Path, rid: str) -> str:
    """How this row's last detached reading failed, read from its own last line in ``out`` (:func:`ended`, as main
    printed it): its ``failed:<code>``, or ``failed:<code>`` for one that raised (:data:`CRASHED`); "" for one that
    did not fail, one that raised because the seat was not reached (seat_errors ``unreachable``: counted at its whole
    ceiling, so the row's ceiling ends the retries ``refused:over_cap``), a line of another row, or no run yet."""
    last = out.read_text(encoding="utf-8").strip().rpartition("\n")[2] if out.exists() else ""
    head, crash = ended("prepare-run", rid, ""), CRASHED.format(verb="prepare-run", code="")
    end = last.removeprefix(head) if last.startswith(head) else ""
    code = end.removeprefix(crash) if end.startswith(crash) else ""  # one that raised as the seat went: run again
    return end if end.startswith("failed:") else f"failed:{code}" if code and not unreachable(code) else ""


def prepare_run(seat: SeatCall, home: Path, row: dict[str, Any], seat_app: str, repo: Path) -> str:
    """The detached run its starter began (side_run.py), inside the ceiling it reserved: the matter pulled when it is
    not laid out, then prepared (prepare_matter ``again``); what it did not pay settled at 0."""
    from workrunner_adapters import side_run
    from workrunner_adapters.prepare_matter import again
    from workrunner_adapters.prepare_reads import settle

    given = side_run.given(home, "prepare")
    if given is None:
        return "refused:prepare_run_is_started_by_prepare"
    side_run.hold(home, "prepare", given)
    end, died = "", True
    try:
        end, died = _prepare_run(seat, home, row, seat_app, repo, given, again), False
    finally:
        if not given.exists():  # ended before paying anything; raised: counted whole, as a killed prepare is
            settle(given, side_run.limit(given) if died else 0.0)
        side_run.release(home)
    print(end)
    return end


def _prepare_run(seat: SeatCall, home: Path, row: dict[str, Any], seat_app: str, repo: Path, given: Path,
                 again: Any) -> str:  # fmt: skip
    matter_dir = home / "inputs" / "matter"
    if row.get("matter_id") and not any(matter_dir.glob("*")):
        from workrunner_adapters.prepare_reads import pulled

        if end := pulled(seat, matter_dir, str(row["matter_id"])):
            return end
    if not row.get("matter_id"):
        return "failed:no_matter"
    return again(home, seat_app, repo, given)


def _paid(home: Path, fid: str, pages: list[int]) -> list[int]:
    """The pages read once and paid on the row, for a file prepare laid out; the pages still not read."""
    from workrunner_adapters import prepare_ondemand
    from workrunner_adapters.prepare_reads import ALLOWANCE, INDEX, PREPARED, row_spent, spent_on, unsettled

    if not (home / PREPARED / INDEX).exists():
        print(f"not prepared: row_tools prepare {home.name}, or open the file yourself")
        return pages
    try:
        cap = float((home / "cap_usd").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return pages
    before = spent_on(home, "read-") + unsettled(home, "read-")
    allowance = {"allowance_usd": max(0.0, cap - row_spent(home)), "reads_before_usd": before}
    write_whole(home / ALLOWANCE, json.dumps(allowance))
    got = prepare_ondemand.read_pages(home, fid, pages)
    if not got.get("ok"):
        print(f"paid read refused: {got.get('error')}")
        return pages
    if got.get("text"):
        print(got["text"])
    return [n for n in pages if n not in set(got.get("read") or [])]


def check(home: Path, row: dict[str, Any], result: Path, seat: SeatCall | None = None) -> str:
    from workrunner_adapters import exhibit_names, page_pairs, result_check

    page_pairs.clear(home)  # first: whatever breaks below, an earlier draft's pictures are never this one's
    (home / exhibit_names.OUT).unlink(missing_ok=True)  # nor its exhibits
    said = json.loads(result.read_text(encoding="utf-8"))
    looks: list[result_check.Look] = []
    done = result_check.run(home, row, said, owed=str(row.get("id") or ""), looks=looks)
    print("\n".join([str(home / result_check.CHECK_JSON), *done.lines]))
    pairs = page_pairs.told(home, looks)
    for line in [*pairs, *(_exhibits_named(seat, home, row, said) if seat else [])]:
        print(line)
    paired = page_pairs.OPEN in pairs and any(look.example is not None for look in looks)
    has_say = bool(done.findings or done.notes)  # every one carries its say (lead_says ``said``)
    for line in tool_says.after_check([*done.lines, *pairs], said=has_say, paired=paired):
        print(line)
    docs = [Path(str(f.get("path") or "")) for f in said.get("files") or [] if isinstance(f, dict)]
    if line := tool_says.render(str(row.get("id") or home.name), result.parent / "render", docs):
        print(line)
    return "ok" if done.ok else f"failed {len(done.findings)}"


def _exhibits_named(seat: SeatCall, home: Path, row: dict[str, Any], said: dict[str, Any]) -> list[str]:
    """``exhibits.txt`` laid out for the lead, never part of the check's own answer."""
    from workrunner_adapters import exhibit_check, exhibit_names, exhibit_tool

    try:
        exhibit_tool.scope(seat, home)
        firm = exhibit_check.load(home / CASE_FILES / exhibit_tool.FIRM)
        return exhibit_names.write(home, said, firm, row_library.exhibit_rules(seat, home, row))
    except Exception as exc:  # noqa: BLE001 - a read that fails is said; the check's own answer stands
        return [f"EXHIBITS NAMED could not be laid out ({error_code(exc)}): run check again"]


def run(verb: str, seat: SeatCall, home: Path, rid: str, rest: list[str], since: str = "", **where: Any) -> str:
    row = gate(seat, home, rid)
    if isinstance(row, str):
        return row
    if verb == "new":
        return str(new_mail(seat, row, since or read_since(home, row), home))
    if verb == "thread":
        return thread(seat, home, row)
    if verb in ("seat", "exhibit") or verb.startswith("examples-"):
        return _beside(verb, seat, home, row, rest, where)
    if verb == "list":
        return listing(seat, home, row)
    if verb == "fetch":
        return fetch(seat, home, row, rest)
    if verb == "related":
        return related(home)
    if verb == "matter":
        return matter(seat, rid, rest)
    if verb == "cases":
        return cases(seat, home, rest)
    if verb == "library":
        return row_library.library(seat, home, row, rest, str(where.get("signer") or ""))
    if verb == "read":
        return read(seat, home, rest[0], _pages(rest[1])) if len(rest) == 2 else "usage"
    if verb == "save":
        return save(home, rest[0], rest[1], Path(rest[2])) if len(rest) == 3 else "usage"
    if verb in SIDE:
        return side(verb, seat, home, rid, row, rest, **where)
    return check(home, row, Path(rest[0]), seat) if rest else "usage"


def _beside(verb: str, seat: SeatCall, home: Path, row: dict[str, Any], rest: list[str], where: dict[str, Any]) -> str:
    """The verbs whose code lives in its own module, imported when called."""
    if verb == "seat":  # code's own read before it files (ops-monitor act): open, new or ok
        from workrunner_adapters.handover_job import seat_turn

        return seat_turn(row, home)
    if verb == "exhibit":
        from workrunner_adapters.exhibit_tool import exhibit

        return exhibit(seat, home, row, rest)
    # A kind with no example: the firm's own found and kept (row_examples.py).
    from workrunner_adapters import row_examples

    return row_examples.run(verb, seat, home, row, rest, where)


#: The verbs of the paid runs beside the lead (side_run.py): each starter and the detached run it begins.
SIDE = ("prepare", "prepare-run", "recipe", "recipe-run")


def side(verb: str, seat: SeatCall, home: Path, rid: str, row: dict[str, Any], rest: list[str], **where: Any) -> str:
    """``prepare`` / ``recipe`` and the detached ``-run`` each starts, with the flags its run is begun with."""
    from workrunner_adapters import row_recipe

    flags = {"seat_app": "--seat-app", "repo": "--repo", "home_root": "--home"}
    argv = [f"{flags[k]}={v}" for k, v in where.items() if k in flags]
    if verb == "prepare":
        return prepare(home, rid, argv)
    if verb == "recipe":
        return row_recipe.start(seat, home, row, rest, argv)
    if verb == "recipe-run":
        return row_recipe.run(seat, home, row, rest)
    return prepare_run(seat, home, row, str(where.get("seat_app") or ""), Path(str(where.get("repo") or ".")))


#: The variable seat-probe reads the seat token from (seat_calls.RealSeat, the ops user's ~/.ops-secrets).
SEAT_TOKEN = "FLY_API_TOKEN"


def seat_token(secrets: Path) -> None:
    """The seat token from the workspace's tool secrets when this process was given none: a lead's tools run
    without it (bin/ops-monitor, ops-tool-env), so only row_tools' own seat calls hold it."""
    if os.environ.get(SEAT_TOKEN) or not secrets.is_file():
        return
    script = f'. "$1" >/dev/null 2>&1; printf %s "${{{SEAT_TOKEN}:-}}"'
    got = subprocess.run(  # noqa: S603 - bash reads the secrets file as the shells do (%q-quoted values)
        ["/bin/bash", "-c", script, "_", str(secrets)], capture_output=True, text=True, timeout=10, env={}, check=False
    )
    if got.stdout:
        os.environ[SEAT_TOKEN] = got.stdout


def ended(verb: str, row: str, end: str) -> str:
    """The last line of every verb (main): what the lead reads, and what :func:`reading_failed` reads back."""
    return f"{verb.upper()} {row} {end}"


#: A verb's ending when it raised (main), its code by :func:`seat_errors.error_code`.
CRASHED = "{verb}_failed {code}"


def main(argv: list[str] | None = None) -> int:
    from workrunner_adapters.seat_calls import RealSeat

    seat_token(Path.home() / ".ops-secrets")

    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.row_tools")
    ap.add_argument("verb", choices=VERBS)
    ap.add_argument("row")
    ap.add_argument("rest", nargs="*")
    ap.add_argument("--since", default="")
    ap.add_argument("--for", dest="signer", default="", help="library: the attorney who signs")
    for flag in (
        "--attorney",
        "--signed-as",
        "--authored-because",
        "--why",
        "--describe",
        "--set-type",
        "--id",
    ):  # examples-keep (row_examples.py)
        ap.add_argument(flag, default="")
    ap.add_argument("--new-kind", action="store_true", help="examples-keep: a kind no name there is matches")
    ap.add_argument("--seat-app", default=os.environ.get("OPS_SEAT_APP", ""))
    ap.add_argument("--repo", default=str(Path.home() / "dev" / "ss-console"))
    ap.add_argument("--home", default=str(Path.home() / "workrunner"))
    a = ap.parse_args(argv)
    home = Path(a.home) / a.row
    seat = RealSeat(a.seat_app, Path(a.repo), log=lambda line: print(line, file=sys.stderr), scratch=home / "readback")
    waits = case_turns().may_wait() if a.verb in LISTS else contextlib.nullcontext()
    try:
        with waits:
            end = run(
                a.verb,
                seat,
                home,
                a.row,
                a.rest,
                a.since,
                seat_app=a.seat_app,
                repo=a.repo,
                home_root=a.home,
                signer=a.signer,
                attorney=a.attorney,
                signed_as=a.signed_as,
                authored_because=a.authored_because,
                why=a.why,
                describe=a.describe,
                set_type=a.set_type,
                id=a.id,
                new_kind=a.new_kind,
            )
    except Exception as exc:  # noqa: BLE001 - the last line is what the lead reads: it is printed whatever broke
        traceback.print_exc()
        end = CRASHED.format(verb=a.verb, code=error_code(exc))
    print(lead_says.row_words(end, a.verb, a.rest), end="")  # a refusal's meaning and next step, with its code
    print(ended(a.verb, a.row, end))
    return 0 if end[:1].isdigit() or end.startswith(("ok", "saved", "started", "running", "ready", "done")) else 1


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["VERBS", "gate", "new_mail", "read_since", "run"]
