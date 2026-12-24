"""Whose a saved email's messages are, and what a run of this row already read: signer_said.py's reading half
(2026-12-23).

WHOSE. A message is the signer's when its sender carries an address the firm's roster gives the signer. An address
the roster gives another attorney never binds. Any other sender (no address, or one the roster gives nobody: a second
domain, an alias, a roster entry with no address) is the signer's when the signer's roster name stands in it and no
other roster attorney's does.

WHAT IS A MESSAGE. Each saved email is split into its messages (jobs/negotiation/messages.py); a message's own words
end at the first attachment's text (``[Attachment n of m: name]``, the .msg reader's marker). A signer's message no
longer than :data:`ASSENT_CHARS` with another's message directly beneath it (the one it answers) carries that
message's head and first lines, bounded, so a bare assent is read with what it assents to. Decided by structure,
never by its words.

WHAT IS KEPT. Each email read is kept with its ``updated`` stamp in the row's own ``case-files/signer-scan-read.json``
for the signer and the roster it was read against (:func:`roster_key`): a later run of the row reads only what is
new or changed. An email is kept as begun before it is read, so one a run died reading is named, never read again
for that saved date. Across rows of one matter, signer_share.py.

PULLS. One email at a time, under :data:`PULL_TIMEOUT_S` with no retry; under a rehearsal (``OPS_REHEARSAL_CASE``,
rehearse_seat.py) never: a rehearsed run reads the files already on disk and names the rest.

No name, value, matter or document is typed in here.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import signal
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

CASE = "case-files"
READ = "signer-scan-read.json"
EXTS = (".msg", ".eml")
#: One pull's bound, its own and never the seat call's 900 s: an email that does not come in it is named, not waited
#: on, so the run's wall (signer_said ``WALL_S``) is never outlived by more than this.
PULL_TIMEOUT_S = 90
#: A signer's message this short, with the message it answers directly beneath, carries that message's first lines.
ASSENT_CHARS = 300
PARENT_LINES, PARENT_CHARS = 8, 600
_EMAIL = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+")
_ATTACHED = re.compile(r"^\s*\[Attachment \d+ of \d+\b", re.M)


class Said(NamedTuple):
    fid: str
    sent: str  # ISO date, or "" when the message shows none
    own: bool  # the email's own head, not a quoted or forwarded block
    body: str
    parent: str = ""  # the message a short one answers: its head and first lines, someone else's words


def load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def roster(home: Path) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """(the signer's roster entry, every other attorney's), as the last library call kept them (attorney_marks
    ``PEOPLE``, ``signer``); (None, []) when nobody is settled or the roster was not kept."""
    from workrunner_adapters import attorney_marks, library_who

    who = library_who.bare(attorney_marks.signer(home)).casefold()
    people = load(home / "library" / attorney_marks.PEOPLE)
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
    """Whether a message's sender is the signer: by the signer's address; never by another attorney's; else by a
    name only the signer has."""
    addresses = {a.casefold() for a in _EMAIL.findall(sender)}
    if addresses & _emails(mine):
        return True
    if any(addresses & _emails(p) for p in others):
        return False
    return _named(mine, sender) and not any(_named(p, sender) for p in others)


def _words(body: str) -> str:
    cut = _ATTACHED.search(body)
    return re.sub(r"\A\s*Attachments:[^\n]*\n?", "", body[: cut.start()] if cut else body).strip()


def _answered(m: Any) -> str:
    lines = _words(m.body).splitlines()[:PARENT_LINES]
    return f"{m.sender or 'sender not shown'} | {m.sent or 'date not shown'}\n" + "\n".join(lines)[:PARENT_CHARS]


def said(text: str, fid: str, mine: dict[str, Any], others: list[dict[str, Any]]) -> list[Said]:
    """The signer's messages in one saved email's text (doc_pages ``email_text``)."""
    from jobs.negotiation import messages  # pyright: ignore[reportMissingImports] - the jobs runner

    lines = text.splitlines()
    if lines and lines[0].startswith("Email: "):  # the subject line email_text writes above the head
        lines = lines[1:]
    split = messages.split("\n".join(lines), ".msg")
    out = []
    for n, m in enumerate(split):
        body = _words(m.body)
        if not body or m.is_letter or not theirs(m.sender, mine, others):
            continue
        below = split[n + 1] if n + 1 < len(split) else None
        answers = (
            below is not None and not below.is_letter and _words(below.body) and not theirs(below.sender, mine, others)
        )
        parent = _answered(below) if below is not None and answers and len(body) <= ASSENT_CHARS else ""
        out.append(Said(fid, m.sent or "", m.form == messages.EMAIL, body, parent))
    return out


def _digest(s: Said) -> str:
    return hashlib.sha256(" ".join(f"{s.body}\n{s.parent}".casefold().split()).encode("utf-8")).hexdigest()


def kept(found: list[Said]) -> list[Said]:
    """Each set of words once, the earliest sent copy (an own email before a quote of it the same day); newest sent
    first, a message with no date last."""
    first: dict[str, Said] = {}
    for s in sorted(found, key=lambda s: (s.sent or "9999", not s.own)):
        first.setdefault(_digest(s), s)
    dated = sorted((s for s in first.values() if s.sent), key=lambda s: s.sent, reverse=True)
    return dated + [s for s in first.values() if not s.sent]


def emails(listed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The listing's saved emails, newest saved (``updated``) first, one with no date last."""

    def ext(r: dict[str, Any]) -> str:
        given = str(r.get("ext") or "").lower().lstrip(".")
        return f".{given}" if given else Path(str(r.get("name") or "")).suffix.lower()

    rows = [r for r in listed if isinstance(r, dict) and r.get("id") and ext(r) in EXTS]
    for r in rows:
        r["_ext"] = ext(r)
    return sorted(rows, key=lambda r: str(r.get("updated") or ""), reverse=True)


def pairs(rows: list[dict[str, Any]]) -> str:
    """The saved emails as a set of (id, updated): what a scan was of; a new file of any other kind changes nothing."""
    got = sorted({(str(r["id"]), str(r.get("updated") or "")) for r in rows})
    return hashlib.sha256(json.dumps(got).encode("utf-8")).hexdigest()


def roster_key(mine: dict[str, Any], others: list[dict[str, Any]]) -> str:
    """The roster a read was made against: every attorney's name and addresses. A changed roster reads again."""
    seen = sorted((str(p.get("name") or ""), sorted(_emails(p))) for p in [mine, *others])
    return hashlib.sha256(json.dumps(seen).encode("utf-8")).hexdigest()


def usable(e: Any) -> bool:
    """A kept entry: one read (its messages), or one begun by a run that never finished it (``begun``)."""
    return isinstance(e, dict) and (isinstance(e.get("said"), list) or e.get("begun") is True)


def carried(path: Path, signer: str, key: str) -> dict[str, dict[str, Any]]:
    """What earlier runs read for this signer against this roster (:func:`roster_key`), by email id."""
    doc = load(path)
    if not isinstance(doc, dict) or (doc.get("signer"), doc.get("roster")) != (signer, key):
        return {}
    emails = doc.get("emails")
    return {k: v for k, v in emails.items() if usable(v)} if isinstance(emails, dict) else {}


def keep(path: Path, signer: str, key: str, read: dict[str, dict[str, Any]]) -> None:
    from workrunner_adapters.seat_home import write_whole

    with contextlib.suppress(OSError):
        write_whole(path, json.dumps({"signer": signer, "roster": key, "emails": read}))


def begun(updated: str) -> dict[str, Any]:
    """The entry kept just before an email is read: a run killed reading it leaves this, and the next names it."""
    return {"updated": updated, "begun": True}


def entry(updated: str, got: list[Said]) -> dict[str, Any]:
    return {"updated": updated, "said": [list(s) for s in got]}


def unkept(e: dict[str, Any]) -> list[Said]:
    return [Said(*(list(s) + [""])[:5]) for s in e.get("said") or [] if isinstance(s, list) and len(s) >= 4]


def rehearsal(seat: Any) -> bool:
    from workrunner_adapters import rehearse_seat

    return bool(os.environ.get(rehearse_seat.ENV)) or isinstance(seat, rehearse_seat.ReplaySeat)


class TimedOut(BaseException):
    """One pull past :data:`PULL_TIMEOUT_S`: raised through the seat call, which retries no BaseException."""


@contextlib.contextmanager
def bounded(seconds: float) -> Iterator[None]:
    """A hard bound on the block, by SIGALRM in the main thread (the detached run is one); elsewhere none."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def fire(*_a: Any) -> None:
        raise TimedOut

    before = signal.signal(signal.SIGALRM, fire)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def pull(seat: Any, folder: Path, matter: str, row: dict[str, Any]) -> Path | str:
    """The email pulled alone into ``folder``, or why it did not come."""
    if rehearsal(seat):
        return "not_pulled_in_rehearsal"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = f"{row['id']}{row['_ext']}"
    try:
        with bounded(PULL_TIMEOUT_S):
            got = seat(
                "pull_files",
                {"matter_id": matter, "files": {str(row["id"]): name}, "dest": str(folder), "partial": True},
            )
    except TimedOut:
        return "pull_timed_out"
    if not got.get("ok"):
        return str(got.get("error") or "refused")
    found = folder / name
    return found if found.is_file() else str((got.get("failed") or {}).get(str(row["id"])) or "missing")


__all__ = ["PULL_TIMEOUT_S", "Said", "begun", "carried", "emails", "keep", "kept", "pairs", "pull", "roster",
           "roster_key", "said", "theirs"]  # fmt: skip
