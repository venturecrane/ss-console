"""The client's file on the request's matter: the matter found and set, its files listed and fetched, their pages read.

Only the row's own matter is ever read: a file of another cannot be fetched, and what was fetched before the matter was
changed is taken away. Setting the matter is the one write here. Nothing is paid for: a page nobody has read yet, and
that has no text of its own, is said to be unread."""

from __future__ import annotations

import glob
import hashlib
import json
import re
import shutil
import tempfile
from itertools import groupby
from pathlib import Path

from jobs import case_turn  # pyright: ignore[reportMissingImports] - the jobs runner
from jobs.matter.store import PageStore  # pyright: ignore[reportMissingImports] - the jobs runner

from eight.plumbing import CASE_FILES, CUT_OFF, LISTING, NOTHING_SENT, PAGES, UNREACHABLE, Row, Seat, ops
from eight.plumbing.thread import Say, again, fitted, whole

FOUND = "case-files/matters.txt"
#: Which matter the files here are of.
OF_MATTER = "case-files/of-matter"
#: The sha256 of the first copy of each file fetched here, by its id: what the work was begun from.
FIRST = "case-files/first"
#: In a page folder: the sha256 of the file its pages were read from.
OF_BYTES = ".sha256"
#: The workspace's own store of page readings, in the folder that holds every row's home.
PAGE_STORE = "page-store"
#: On the first line of a page an agent read itself, so whoever checks the work knows to look at the page.
BY_AGENT = "read by an agent"
MOST_PAGES = 400
#: A page with fewer words than this is most often a scan with a printed stamp or header over it.
FEW_WORDS = 20
NO_MATTER = "No matter is set on this request: find it with `cases`, then set it with `matter`."


def lost(code: str) -> bool:
    """Whether a write's answer was lost, so it may have happened all the same."""
    return code not in NOTHING_SENT and code.partition(":")[0] in UNREACHABLE | CUT_OFF


def cases(seat: Seat, home: Path, words: str, say: Say) -> bool:
    """The matters whose number, title or people match, in a file; which one it is, is the agent's to say."""
    if not words.strip() or len(words) > 120:
        say("Give a matter number, or a name from the emails: 120 characters at most.")
        return False
    got = ops.cases(seat, words=words)
    if not got["ok"]:
        return again(say, "The matters could not be searched", got["error"])
    keys = ("number", "id", "title", "caption", "status")
    rows = [" | ".join(str(m.get(k) or "-") for k in keys) for m in got["matters"]]
    whole(home / FOUND, "".join(f"{r}\n" for r in rows))
    if not rows:
        say("No matter matched. Try other spellings, and the other people and numbers in the emails. If none fits, say "
            "what you looked for and what you found.")  # fmt: skip
        return True
    more = " There are more than these: use narrower words." if got["more"] else ""
    say(f"{len(rows)} found, one a line (number | id | title | caption | status): {home / FOUND}.{more}")
    say("Set the right one with `matter <row> <number> <id>`.")
    return True


REFUSED = {
    "staged": "The finished work is already on its way to be saved, so the matter can no longer be changed. Nothing "
    "was changed. If the work belongs on another matter, say so plainly in what you hand back.",
    "matter_mismatch": "That number and that id are not the same matter. Take both from one line of `cases`.",
    "matter_not_found": "There is no matter with that number. Take the number and the id from one line of `cases`.",
    "operator_matter": "That is the Operator's own matter, never a client's. Find the client's with `cases`.",
}


def set_matter(seat: Seat, home: Path, row: Row, number: str, matter_id: str, say: Say) -> bool:
    """The row's matter, asked for once. After a lost answer the row is read to see, never asked again blind."""
    if row.matter_id == matter_id:
        say("That matter is already the one set on this request.")
        return True
    got = ops.handover_matter(seat, owed_id=row.owed_id, number=number, id=matter_id)
    code = "" if got["ok"] else str(got["error"])
    if code and lost(code):
        now = ops.handover_row(seat, owed_id=row.owed_id)
        code = "" if now["ok"] and now["row"].get("matter_id") == matter_id else code
    if code:
        say(REFUSED.get(code) or f"The matter was not seen to be set ({code}). Wait a few minutes and run it again.")
        return False
    say("The matter is set. `list` shows its files.")
    return True


def _own(home: Path, row: Row) -> None:
    """Files and pages of the matter the row had before are taken away, so none is ever used on this one. Never which
    copy of a file came first: a matter set back would forget it, and old work would go over the client's newer words."""
    mark = home / OF_MATTER
    if mark.is_file() and mark.read_text(encoding="utf-8") == row.matter_id:
        return
    for old in (home / CASE_FILES, home / PAGES):
        shutil.rmtree(old, ignore_errors=True)
    (home / LISTING).unlink(missing_ok=True)
    whole(mark, row.matter_id)  # last: cut short before it, the clearing is done again


def listing(seat: Seat, home: Path, row: Row, say: Say) -> bool:
    if not row.matter_id:
        say(NO_MATTER)
        return False
    _own(home, row)
    with case_turn.may_wait():  # several whole-case listings at once once stalled the live Operator
        got = ops.matter_listing(seat, matter_id=row.matter_id)
    if not got["ok"]:
        return again(say, "The matter's files could not be listed", got["error"])
    whole(home / LISTING, json.dumps(got["files"], indent=1))
    say(f"{len(got['files'])} files on the matter, with each one's id, name, folder, size and dates: {home / LISTING}")
    say("`fetch` the ones you need by id.")
    return True


def _shown(home: Path, fid: str) -> str:
    """``<id> <name>``, the name a fetched file has here: its id first, so two of one name stay two files. It is
    exactly the one today's fetch gives, since the finish names a new version by it."""
    try:
        listed = json.loads((home / LISTING).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        listed = []
    f = next((f for f in listed if str(f.get("id")) == fid), {})
    name, end = Path(str(f.get("name") or fid)).name, f".{str(f.get('ext') or '').lstrip('.')}".rstrip(".")
    return fitted(f"{fid} {name}{'' if name.lower().endswith(end.lower()) else end}".replace("/", "_"))


def fetched(home: Path, fid: str) -> Path | None:
    found = sorted((home / CASE_FILES).glob(f"{glob.escape(fid)} *")) if fid else []
    return found[0] if found else None


def _first(home: Path, fid: str) -> Path:
    return home / FIRST / fid.replace("/", "_")


def first_sha(home: Path, fid: str) -> str:
    """The sha256 of the first copy of that file ever fetched here, "" when none was. An agent that fetches again gets
    the client's newer copy, and work begun from the older one must not pass as made from it. One that cannot be read
    raises: it is never "none was"."""
    try:
        sha = _first(home, fid).read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ValueError("the record of a first fetch is unreadable")
    return sha


def start_over(home: Path, fid: str) -> None:
    """The work on that file is to be done again from the client's copy as it is now: the next fetch is a first one.
    The record goes first, so one cut short leaves a copy with no record, never an old record trusted."""
    _first(home, fid).unlink(missing_ok=True)
    if copy := fetched(home, fid):
        copy.unlink()


def _here(home: Path, row: Row, fid: str, say: Say) -> Path | None:
    _own(home, row)
    if (path := fetched(home, fid)) is None:
        say("That file is not here: `fetch` it first, by its id from `list`.")
    return path


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch(seat: Seat, home: Path, row: Row, ids: list[str], say: Say) -> bool:
    """Those files as the client has them now; False when any did not come."""
    if not row.matter_id or not ids:
        say("Give the ids of the files, from `list`." if row.matter_id else NO_MATTER)
        return False
    _own(home, row)
    names, dest = {fid: _shown(home, fid) for fid in ids}, home / CASE_FILES
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as came:  # a fetch cut short leaves no half file to be read
        got = ops.pull_files(seat, matter_id=row.matter_id, files=names, dest=came, partial=True)
        if not got["ok"]:
            return again(say, "The files could not be fetched", got["error"])
        for fid in got["sha256"]:
            for old in dest.glob(f"{glob.escape(fid)} *"):  # the client may have renamed it since
                old.unlink()
            if not first_sha(home, fid):  # before the copy is here to work from; a later fetch never moves it
                whole(_first(home, fid), _sha(Path(came, names[fid])))
            path = Path(came, names[fid]).rename(dest / names[fid])
            _pages_of(home, path)
            say(str(path))
    for fid, why in got["failed"].items():
        say(
            f"NOT FETCHED {fid}: {why}. Run `fetch` for it once more; still not there, say so where the work needed it."
        )
    return not got["failed"]


def _pages_of(home: Path, path: Path) -> Path:
    """The folder of a fetched file's pages, emptied when the client has changed the file since they were read: a
    reading of the earlier pages is a reading of none of these."""
    folder, sha = home / PAGES / path.name.partition(" ")[0], _sha(path)
    mark = folder / OF_BYTES
    if not mark.is_file() or mark.read_text(encoding="utf-8") != sha:
        shutil.rmtree(folder, ignore_errors=True)
        whole(mark, sha)
    return folder


def _layers(path: Path) -> list[str] | None:
    """Each page's own text ("" for a page with none); None for a file that is no PDF or cannot be opened as one. Told
    by its first bytes: a client's file is often named without its ending."""
    with path.open("rb") as f:
        if b"%PDF-" not in f.read(1024):
            return None
    try:
        from pypdf import PdfReader  # pyright: ignore[reportMissingImports] - the jobs venv has it; CI may not

        return [(page.extract_text() or "").strip() for page in PdfReader(str(path)).pages]
    except Exception:  # noqa: BLE001 - a damaged PDF, or no PDF library here: no text is read, and that is said
        return None


def pages_named(text: str) -> list[int]:
    """ "3-5,9" as [3, 4, 5, 9]; none for anything else, or for more than may be asked at once."""
    out: set[int] = set()
    for part in text.split(","):
        if not (m := re.fullmatch(r"\s*(\d{1,6})(?:-(\d{1,6}))?\s*", part)):
            return []
        out |= set(range(int(m[1]), int(m[2] or m[1]) + 1))
    return sorted(out) if 0 not in out and len(out) <= MOST_PAGES else []


def _spans(pages: list[int]) -> str:
    runs = [[n for _, n in run] for _, run in groupby(enumerate(pages), lambda at: at[1] - at[0])]
    return ", ".join(f"{r[0]}-{r[-1]}" if len(r) > 1 else str(r[0]) for r in runs)


def _paid_for(seat: Seat, home: Path, sha: str, pages: list[int], say: Say) -> dict[int, str]:
    """The readings already paid for: the seat's, then this workspace's own (its page store, beside the rows)."""
    got = ops.page_readings(seat, sha256=sha, pages=pages) if pages else {"ok": True, "pages": {}}
    if not got["ok"]:
        say(f"The Operator's saved readings could not be looked up ({got['error']}): run it again later for them.")
    out = {int(n): t for n, t in (got["pages"] if got["ok"] else {}).items() if t and t.strip()}
    store = PageStore(home.parent / PAGE_STORE, lane="drafting", read_only=True, log=lambda _: None)
    return out | {n: t for n in pages if n not in out and (t := store.any_reading(sha, n))}


def read(seat: Seat, home: Path, row: Row, fid: str, pages: list[int], say: Say) -> bool:
    """Those pages as text files: an agent's own reading, else one already paid for, else the page's own text. False
    when any is still unread."""
    if not pages:
        say(f"Name the pages like 3-5,9, {MOST_PAGES} at most at once.")
        return False
    if (path := _here(home, row, fid, say)) is None:
        return False
    folder, name, layers = _pages_of(home, path), path.name.partition(" ")[2], _layers(path)
    if layers is not None and pages[-1] > len(layers):
        say(f"This file has {len(layers)} pages and no more.")
        pages = [n for n in pages if n <= len(layers)]
    mine = {n for n in pages if _by_agent(folder / f"{n}.txt")}
    asked = [n for n in pages if n not in mine]
    saved = _paid_for(seat, home, _sha(path), asked, say)
    own = {n: layers[n - 1] for n in asked if layers and layers[n - 1] and n not in saved}
    for n, text in (saved | own).items():
        whole(folder / f"{n}.txt", f"=== {name} | page {n} ===\n{text}\n")
    if have := sorted({*mine, *saved, *own}):
        say(f"Pages {_spans(have)} are in {folder}, each as <page>.txt.")
    if thin := [n for n, text in own.items() if len(re.findall(r"[^\W\d_]{2,}", text)) < FEW_WORDS]:
        say(f"Pages {_spans(thin)} hold only a few words and may be scans with a stamp: look at them in {path}.")
    if unread := [n for n in pages if n not in have]:
        why = "they have no text, most often a scan" if layers else "this could not be opened as a PDF"
        say(f"UNREAD: pages {_spans(unread)}: {why}. Take nothing from them yet. Open {path} yourself, then keep what "
            "you read with `save` so nobody reads it twice. For many pages, see whether `ready` names a run that reads "
            "them.")  # fmt: skip
    return not unread


def _by_agent(page: Path) -> bool:
    return page.is_file() and page.read_text(encoding="utf-8").partition("\n")[0].endswith(f"| {BY_AGENT} ===")


def save(home: Path, row: Row, fid: str, page: str, reading: Path, say: Say) -> bool:
    """An agent's own reading of one page it opened, kept for the others: only for a page the file has."""
    if (path := _here(home, row, fid, say)) is None:
        return False
    named, layers = pages_named(page), _layers(path)
    if len(named) != 1 or (layers is not None and named[0] > len(layers)):
        say(f"Name one page this file has{f', of its {len(layers)}' if layers else ''}.")
        return False
    try:
        text = reading.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        say(f"{reading} could not be read as plain text. Write your reading there first.")
        return False
    out = _pages_of(home, path) / f"{named[0]}.txt"
    whole(out, f"=== {path.name.partition(' ')[2]} | page {named[0]} | {BY_AGENT} ===\n{text or '(blank page)'}\n")
    say(f"Kept: {out}")
    return True
