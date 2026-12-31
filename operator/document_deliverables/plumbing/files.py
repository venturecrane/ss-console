"""The client's file on the request's matter: the matter found and set, its files listed and fetched, their pages read.

Only the row's own matter is ever read: what was fetched before the matter was changed is taken away. Setting the matter
is the one write here. Nothing is paid for: a page with no text that nobody has read yet is said to be unread."""

from __future__ import annotations

import glob
import hashlib
import json
import re
import shutil
import tempfile
import zipfile
from itertools import groupby
from pathlib import Path

from tasks import case_turn  # pyright: ignore[reportMissingImports] - the task runner
from tasks.matter.store import PageStore  # pyright: ignore[reportMissingImports] - the task runner
from records_contract import first_copy

from document_deliverables.plumbing import CASE_FILES, CUT_OFF, LISTING, NOTHING_SENT, PAGES, UNREACHABLE, Row, Seat, ops  # fmt: skip
from document_deliverables.plumbing.thread import Say, again, fitted, read_json, whole

FOUND = "case-files/matters.txt"
OF_MATTER = "case-files/of-matter"  # which matter the files here are of
AS_FETCHED = "case-files/as-fetched"  # each Word file as it came: an agent may have changed the one it works from
OF_BYTES = ".sha256"  # in a page folder: the sha256 of the file its pages were read from
PAGE_STORE = "page-store"  # the workspace's own store of page readings, in the folder that holds every row's home
BY_AGENT = "read by an agent"  # on the first line of a page one read itself, so whoever checks looks at the page
PAID = ".paid"  # <n>.paid beside a page paid for before: it was looked at, however few words it holds
MOST_PAGES = 400
FEW_WORDS = 20  # a page with fewer is most often a scan with a printed stamp or header over it
NO_MATTER = "No matter is set on this request: find it with `cases`, then set it with `matter`."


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
    """The row's matter, and that of each task with none. After a lost answer the row is read, never asked again blind."""
    if row.matter_id == matter_id and all(t["matter_id"] for t in row.raw.get("tasks") or []):
        say("That matter is already the one set on this request.")
        return True
    got = ops.handed_matter(seat, owed_id=row.owed_id, number=number, id=matter_id)
    code = "" if got["ok"] else str(got["error"])
    if code not in NOTHING_SENT and code.partition(":")[0] in UNREACHABLE | CUT_OFF:
        now = ops.handed_row(seat, owed_id=row.owed_id)
        on = {now["row"].get("matter_id"), *(t["matter_id"] or "" for t in now["row"]["tasks"])} if now["ok"] else {""}
        code = "" if matter_id in on and "" not in on else code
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
    clear(home)
    whole(mark, row.matter_id)  # last: cut short before it, the clearing is done again


def clear(home: Path, *more: str) -> None:
    for old in (CASE_FILES, AS_FETCHED, PAGES, *more):
        shutil.rmtree(home / old, ignore_errors=True)
    (home / LISTING).unlink(missing_ok=True)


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
    f = next((f for f in read_json(home / LISTING, []) if str(f.get("id")) == fid), {})
    name, end = Path(str(f.get("name") or fid)).name, f".{str(f.get('ext') or '').lstrip('.')}".rstrip(".")
    return fitted(f"{fid} {name}{'' if name.lower().endswith(end.lower()) else end}".replace("/", "_"))


def fetched(home: Path, fid: str) -> Path | None:
    found = sorted((home / CASE_FILES).glob(f"{glob.escape(fid)} *")) if fid else []
    return found[0] if found else None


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
    names, dest, aside = {fid: _shown(home, fid) for fid in ids}, home / CASE_FILES, home / AS_FETCHED
    for folder in (dest, aside):
        folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as came:  # a fetch cut short leaves no half file to be read
        got = ops.pull_files(seat, matter_id=row.matter_id, files=names, dest=came, partial=True)
        if not got["ok"]:
            return again(say, "The files could not be fetched", got["error"])
        for fid in got["sha256"]:
            for old in [p for d in (dest, aside) for p in d.glob(f"{glob.escape(fid)} *")]:
                old.unlink()  # the client may have renamed it since
            first_copy.keep(home, fid, _sha(Path(came, names[fid])))  # before the copy is here to work from
            if zipfile.is_zipfile(Path(came, names[fid])):
                shutil.copyfile(Path(came, names[fid]), aside / names[fid])
            path = Path(came, names[fid]).rename(dest / names[fid])
            _pages_of(home, path)
            say(str(path))
    for fid, why in got["failed"].items():
        say(f"NOT FETCHED {fid}: {why}. Run `fetch` for it once more; if not there still, say so where it was needed.")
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
    store = PageStore(home.parent / PAGE_STORE, work_kind="drafting", read_only=True, log=lambda _: None)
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
        whole(folder / f"{n}{PAID}", "") if n in saved else None
    if have := sorted({*mine, *saved, *own}):
        say(f"Pages {_spans(have)} are in {folder}, each as <page>.txt.")
    if thin := [n for n, text in own.items() if _few(text)]:
        say(f"Pages {_spans(thin)} hold only a few words and may be scans with a stamp: look at them in {path}.")
    if unread := [n for n in pages if n not in have]:
        why = "they have no text, most often a scan" if layers else "this could not be opened as a PDF"
        say(f"UNREAD: pages {_spans(unread)}: {why}. Take nothing from them yet. Open {path} yourself, then keep what "
            "you read with `save` so nobody reads it twice. For many pages, see whether `ready` names a run that reads "
            "them.")  # fmt: skip
    return not unread


def not_read(home: Path) -> list[str]:
    """Each fetched PDF with pages that hold no text, or a scan under a few words, and that nobody's reading is kept of:
    a paper can be fetched, even named as a source, and never looked at. One that cannot be opened is said too; a photo,
    which an agent opens as it is, never."""
    out, at = list[str](), home.parent / PAGE_STORE
    store = PageStore(at, work_kind="drafting", read_only=True, log=lambda _: None)
    for path in sorted(p for p in (home / CASE_FILES).glob("*") if p.is_file() and b"%PDF-" in p.read_bytes()[:1024]):
        folder, sha, layers = home / PAGES / path.name.partition(" ")[0], _sha(path), _layers(path)
        kept = {p.stem for p in folder.glob("*.*") if p.suffix == PAID or _by_agent(p)}
        thin = [n for n, text in enumerate(layers or [], 1) if _few(text) and str(n) not in kept]
        if left := [n for n in thin if not store.any_reading(sha, n)]:
            out.append(f"NOT READ: pages {_spans(left)} of {path}: few words or none, and no reading of them is kept.")
        elif layers is None and not kept:
            out.append(f"NOT READ: {path}: it could not be opened here, and no reading of it is kept.")
    return out


def _few(text: str) -> bool:
    return len(re.findall(r"[^\W\d_]{2,}", text)) < FEW_WORDS


def _by_agent(page: Path) -> bool:
    head = page.read_text(encoding="utf-8", errors="replace").partition("\n")[0] if page.is_file() else ""
    return head.endswith(f"| {BY_AGENT} ===")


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
