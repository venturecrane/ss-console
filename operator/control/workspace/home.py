"""One request on the workspace: its pass, and the folder its work is done in.

    <root>/passes/<request>.json   the pass (:class:`Pass`), and its lock beside it; outside the folder the Lead works in
    <root>/homes/<request>/        the row home, laid as control/items/reasoning_inputs.py and code_inputs.py read it

What is laid here: the request and its thread, what came in since, the messages' files, the matter's list of files, the
Library's shelf and the profile lines for each kind the work turns out to be, and ``row.json``, the request as the flow
is given it. A piece that cannot be laid raises :class:`NotLaid`, and nothing goes on without it.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import secrets
import shutil
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from control.corrections import Line
from control.ports import Message, PortFailed
from workrunner_adapters import handed
from workrunner_adapters.seat_home import write_whole

if TYPE_CHECKING:
    from control.workspace.wiring import Setup

BETWEEN = "\n\n---\n\n"
#: Steps of a pass. ``IDLE``: not in hand; its folder is kept for the next one.
TAKE, LAY, LEAD, CHECK, DELIVER, HELD, SETTLE, IDLE = (
    "take",
    "lay",
    "lead",
    "check",
    "deliver",
    "held",
    "settle",
    "idle",
)
#: The steps something is being done or spent in.
#: What went out from here since the work was taken, in the request's own folder.
SENT = "sent-since.json"
AT_WORK = (TAKE, LAY, LEAD, CHECK, DELIVER)
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


class NotLaid(Exception):
    """A part of the folder could not be laid now. ``code`` is safe to print."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_whole(path, json.dumps(value, indent=1, sort_keys=True, ensure_ascii=False) + "\n")


def read_json(path: Path, empty: Any = None) -> Any:
    """What is there; ``empty`` when nothing readable is."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty


class NotSettled(NotLaid):
    """The Lead's to settle: what it asked for cannot be found as it named it."""


@contextmanager
def locked(path: Path) -> Iterator[bool]:
    """False when another tick has it. A program started meanwhile does not keep it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        os.close(fd)


class Pass:
    """``pass.json``: where this request stands here. Saved before each act it names, so that a tick after a crash
    does the same act again, and every one of them may be done twice."""

    def __init__(self, root: Path, request_id: str) -> None:
        if not _ID.fullmatch(request_id):
            raise ValueError("not a request id")
        self.request_id = request_id
        self.path = root / "passes" / f"{request_id}.json"
        self.lock = root / "passes" / f"{request_id}.lock"
        self.home = root / "homes" / request_id
        self.kept: dict[str, Any] = {"step": IDLE}
        self.load()

    def load(self) -> None:
        self.kept = read_json(self.path) or {"step": IDLE}

    def save(self, **now: Any) -> None:
        self.kept.update(now)
        write_json(self.path, self.kept)

    def __getitem__(self, key: str) -> Any:
        return self.kept[key]

    def get(self, key: str, empty: Any = None) -> Any:
        return self.kept.get(key, empty)

    @property
    def step(self) -> str:
        return str(self.kept["step"])

    def asking(self, pass_n: int) -> None:
        """A name for this attempt at the work, kept before it is used: asked again after a crash, the seat gives the
        same answer to the same name."""
        self.save(step=TAKE, wanted=pass_n, nonce=secrets.token_hex(8))


def passes(root: Path) -> list[Pass]:
    return [Pass(root, p.stem) for p in sorted((root / "passes").glob("*.json"))]


# -- the thread ------------------------------------------------------------------------------------------------


def when(said: str) -> datetime:
    at = datetime.fromisoformat(said)
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _said(m: Message) -> str:
    return f"From: {m.sender}\nReceived: {m.received_at}\nSubject: {m.subject}\n\n{m.text}"


def _mail(setup: Setup, emails: Sequence[Mapping[str, Any]]) -> list[Message]:
    """Every message of the request's conversations, oldest first, those on its record certainly among them."""
    threads = dict.fromkeys(str(e["conversation_id"]) for e in emails)
    try:
        found = {m.message_id: m for c in threads for m in setup.ports.mail.incoming(c)}
    except PortFailed as exc:
        raise NotLaid(f"mail_{exc.code}") from None
    if not {str(e["graph_id"]) for e in emails} <= set(found):
        raise NotLaid("mail_not_there_yet")
    return sorted(found.values(), key=lambda m: when(m.received_at))


def _files(setup: Setup, home: Path, messages: Sequence[Message]) -> None:
    """The files that came with the messages, each message's in a folder of its own; one that cannot be had is said."""
    for m in messages:
        folder = home / "thread" / "files" / re.sub(r"\W", "_", m.message_id)[-60:]
        for a in m.attachments:
            dest = folder / (Path(a.name).name or "file")
            if a.inline or dest.is_file():
                continue
            folder.mkdir(parents=True, exist_ok=True)
            try:
                got = setup.ports.mail.attachment(m.message_id, a.attachment_id, str(dest)).get("ok")
            except PortFailed:
                got = False
            if not got:
                write_whole(folder / f"{dest.name}.NOT_FETCHED.txt", "This file could not be fetched.\n")


def _lay_followed(setup: Setup, p: Pass) -> None:
    """A correction of SMD's has no email of its own: its thread is the one of the request it corrects."""
    before = p.home.parent / str(p.get("follows") or "-")
    folder = p.home / "inputs" / "request"
    if (before / "inputs" / "request").is_dir():
        shutil.copytree(before / "inputs" / "request", folder, dirs_exist_ok=True)
    else:
        folder.mkdir(parents=True, exist_ok=True)
        write_whole(folder / "request.txt", str(p["correction"]))
        write_whole(folder / "thread.txt", "")
    asked = before / "requester"
    sender = asked.read_text(encoding="utf-8") if asked.is_file() else ""
    write_whole(p.home / "requester", sender)
    at = datetime.fromtimestamp(setup.ports.clock.now(), timezone.utc).isoformat()
    p.save(
        claimed_at=at,
        laid=[],
        sender=sender,
        conversations=(read_json(before / "row.json") or {}).get("conversation_ids") or [],
    )


def lay_thread(setup: Setup, p: Pass) -> None:
    """The thread as it stands at the take."""
    emails, home = p["emails"], p.home
    if not emails:
        return _lay_followed(setup, p)
    mail = _mail(setup, emails)
    first = next(m for m in mail if m.message_id == str(emails[0]["graph_id"]))
    folder = home / "inputs" / "request"
    folder.mkdir(parents=True, exist_ok=True)
    write_whole(folder / "request.txt", _said(first))
    write_whole(folder / "thread.txt", BETWEEN.join(_said(m) for m in mail if m is not first))
    (home / "thread" / "after-claim.json").unlink(missing_ok=True)
    _files(setup, home, mail)
    write_whole(home / "requester", first.sender)
    p.save(claimed_at=mail[-1].received_at, laid=[m.message_id for m in mail], sender=first.sender, conversations=[])
    return None


def catch_up(setup: Setup, p: Pass) -> int:
    """What came in since the thread was laid, put where the Lead and the Checklist look for it; how many are new."""
    mail, path = _mail(setup, p["emails"]), p.home / "thread" / "after-claim.json"
    held = (read_json(path) or {}).get("messages") or []
    seen = {*p["laid"], *(m["message_id"] for m in held)}
    new = [m for m in mail if m.message_id not in seen and not m.ours]
    if new:
        _files(setup, p.home, new)
        keep = ("message_id", "sender", "received_at", "subject", "text")
        write_json(path, {"messages": [*held, *({k: getattr(m, k) for k in keep} for m in new)]})
    return len(new)


def lay_sent(setup: Setup, p: Pass, emails: Sequence[Mapping[str, Any]]) -> None:
    """What went out from here in the request's conversations, a reply sent while it was worked on among it."""
    keep = ("message_id", "recipients", "received_at", "subject", "text")
    ours = [{k: getattr(m, k) for k in keep} for m in _mail(setup, emails) if m.ours]
    write_json(p.home / SENT, {"messages": ours})


# -- the matter, the shelf and the lines -----------------------------------------------------------------------


def side(p: Pass) -> Path:
    """Where the paid reading keeps the matter it laid out (workrunner_adapters/prepare_reads.py ``matter_side``)."""
    return p.home.parent / ".matter" / p.request_id


def over(p: Pass, now: float) -> None:
    """The mark the daily sweep reads (ops-machine/bin/ops-sweep): it deletes the request's folder, and what is kept
    of it beside, 30 days after this date."""
    write_whole(p.home / ".DELIVERED", datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d\n"))


def drop_matter(p: Pass) -> None:
    """All that was brought here of a matter: another one's pages are never read as this one's."""
    for held in ("case-files", "prepared", "pages", "exhibits", "inputs/matter"):
        shutil.rmtree(p.home / held, ignore_errors=True)
    (p.home / "exhibits.json").unlink(missing_ok=True)
    shutil.rmtree(side(p), ignore_errors=True)


def lay_matter(setup: Setup, p: Pass) -> None:
    """Which matter, and all it holds, by folder."""
    matter, was = str(p.get("matter_id") or ""), p.home / "matter"
    if was.is_file() and was.read_text(encoding="utf-8") not in ("", matter):
        drop_matter(p)
    write_whole(p.home / "matter", matter)
    if not matter:
        return
    try:
        folders = {f.folder_id: f.path for f in setup.ports.practice.folders(matter)}
        files = setup.ports.practice.files(matter)
    except PortFailed as exc:
        raise NotLaid(f"matter_{exc.code}") from None
    rows = [
        {"file_id": f.file_id, "id": f.file_id, "name": f.name, "ext": Path(f.name).suffix.lower(),
         "folder": folders.get(f.folder_id, ""), "size": f.size}
        for f in files
    ]  # fmt: skip
    write_json(p.home / "case-files" / "listing.json", rows)


def _sender_of(setup: Setup, p: Pass) -> str:
    """The roster's name for who wrote first; empty when they are not on it."""
    who = str(p["sender"]).strip().casefold()
    return next((x.id for x in setup.people.roster if who in {e.strip().casefold() for e in x.emails}), "")


def lay_lines(setup: Setup, p: Pass) -> None:
    """The profile lines of whoever signs, for this work's kinds, each once and under one number."""
    who, found = str(p.get("signer") or "") or _sender_of(setup, p), dict[str, Line]()
    for kind in p.get("kinds") or [None]:
        for line in setup.profile.served(who, kind, str(p.get("matter_id") or "") or None):
            found.setdefault(line.entry_id, line)
    lines = [asdict(replace(ln, number=n)) for n, ln in enumerate(found.values(), 1)]
    write_json(p.home / "inputs" / "profile.json", [ln | {"stated_on": ln["stated_on"].isoformat()} for ln in lines])


def lay_shelf(setup: Setup, p: Pass, kinds: Sequence[str], signer: str) -> None:
    """The Library's forms and finished examples of these kinds, chosen for whoever signs, with their voice. None of
    them fits: then none is laid."""
    if not kinds:
        return p.save(kinds=[])
    from workrunner_adapters import attorney_marks  # here: it brings a pack with it

    said, home = (p.home / "inputs" / "request" / "request.txt").read_text(encoding="utf-8"), p.home
    thread = (home / "inputs" / "request" / "thread.txt").read_text(encoding="utf-8")
    practice = setup.ports.practice

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        return getattr(practice, op)(**args)

    try:
        who = practice.lead_attorney(
            str(p.get("matter_id") or ""), said, sender=str(p["sender"]), signer=signer, thread=thread
        )
        whose = who.get("whose") or {}
        if not who.get("ok"):
            raise NotLaid(str(who.get("error") or "attorney_not_read"))
        if whose.get("hold"):
            raise NotSettled(str(whose["hold"]))
        attorney_marks.keep(home, who)  # the check tells the signer's details from another attorney's by it
        for kind in kinds:
            shelf = home / "library" / kind
            shutil.rmtree(shelf, ignore_errors=True)  # another signer's papers never stay among these
            for sub in ("base", "examples"):
                (shelf / sub).mkdir(parents=True, exist_ok=True)
            got = handed.lay(seat, kind, shelf / "base", shelf / "examples", handed.chosen(whose))
            if not got["ok"]:
                raise NotLaid(str(got["library"].get("error") or got.get("error") or "library_not_read"))
    except PortFailed as exc:
        raise NotLaid(f"library_{exc.code}") from None
    p.save(kinds=list(kinds), signer=str(whose.get("key") or ""), signer_name=str(whose.get("name") or ""))
    return None


def lay_row(setup: Setup, p: Pass) -> None:
    """The request as the flow is given it."""
    before = p.get("delivered") or read_json(p.home.parent / str(p.get("follows") or "-") / "delivered.json") or []
    row = {
        "request_id": p.request_id, "matter_id": str(p.get("matter_id") or ""), "claimed_at": p["claimed_at"], "origin": p.get("origin") or "",
        "conversation_ids": list(dict.fromkeys([*p["conversations"], *(e["conversation_id"] for e in p["emails"])])),
        "pack": setup.pack, "checker": dict(setup.checker), "delivered": before,
    }  # fmt: skip
    write_json(p.home / "row.json", row)


def lay(setup: Setup, p: Pass) -> None:
    """All that can be laid before anyone has read the request."""
    p.home.mkdir(parents=True, exist_ok=True)
    lay_thread(setup, p)
    lay_matter(setup, p)
    lay_lines(setup, p)
    lay_row(setup, p)


__all__ = [
    "AT_WORK",
    "CHECK",
    "DELIVER",
    "HELD",
    "IDLE",
    "LAY",
    "LEAD",
    "SETTLE",
    "TAKE",
    "NotLaid",
    "NotSettled",
    "Pass",
    "catch_up",
    "drop_matter",
    "lay",
    "lay_lines",
    "lay_matter",
    "lay_row",
    "lay_shelf",
    "locked",
    "passes",
    "read_json",
    "side",
    "when",
    "write_json",
]
