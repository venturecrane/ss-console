"""The firm's Document Library for the lead's document (``row_tools library``): whose files it takes, the files laid out,
and the lines the lead is shown. Reads only."""

from __future__ import annotations

import json
import shutil
from email.utils import parseaddr
from pathlib import Path
from typing import Any

from document_deliverables.library.by_hand import library_who
from document_deliverables.support import attorney_marks, firm_rules, handed, tool_says, working_notes
from document_deliverables.support.sitting_end import unreached
from document_deliverables.library.by_hand.library_lead import OTHERS, retire, said
from document_deliverables.seat.calls.seat_calls import SeatCall

#: A stocked form has not the firm's page: its margins and caption are the finished papers' (measured 2026-12-16).
BLANK_FORM = "BLANK FORM, only where there is no finished paper:"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def _address(value: Any) -> str:
    found = parseaddr(str(value or ""))[1]
    return found if "@" in found else ""


def _sender(home: Path, row: dict[str, Any], text: str) -> str:
    """The address the request came from: the request email as laid out (handover_job ``_message``), else the row's own
    record of it, else the thread's."""
    lines = text.splitlines()
    laid = len(lines) > 1 and lines[0].startswith("From: ") and lines[1].startswith("Received: ")
    envelope = row.get("envelope") or {}
    found = (_address(v) for v in (lines[0][len("From: ") :] if laid else "", envelope.get("requested_by"),
                                   envelope.get("requester"), _read(home / "requester")))  # fmt: skip
    return next((a for a in found if a), "")


def _whose(seat: SeatCall, home: Path, row: dict[str, Any], signer: str) -> tuple[dict[str, Any], bool]:
    """Whose finished examples and rules the row's document takes and who else is named (library_who.decide); {} when
    there is nothing to choose from or it was not read. And whether the read failed, so it is said."""
    folder = home / "inputs" / "request"  # flow.REQUEST_FILES, laid out at the claim
    text = _read(folder / "request.txt")
    later = _read(home / "thread" / "after-claim.json")
    args = {"matter_id": str(row.get("matter_id") or ""), "request": text, "sender": _sender(home, row, text)}
    if not any((args["matter_id"], args["sender"], signer)):
        return {}, False
    try:
        said = [str(m.get("text") or "") for m in json.loads(later or "{}").get("messages") or []]
    except (ValueError, AttributeError):
        said = []
    got = seat("lead_attorney", {**args, "signer": signer, "thread": "\n".join([_read(folder / "thread.txt"), *said])})
    return got if got.get("ok") else {}, not got.get("ok")


def _lay_library(seat: SeatCall, folder: Path, kind: str, whose: dict[str, Any] | None) -> dict[str, Any]:
    """One kind's base, examples and other attorneys' files in ``folder`` (library_lead.py), the signer's rules in
    ``rules.txt`` and their voice beside the examples (handed.py), emptied first so no earlier call's files (another
    attorney's examples, a stale choice or voice record) are read as this one's."""
    for sub in ("base", "examples", OTHERS):
        shutil.rmtree(folder / sub, ignore_errors=True)
        (folder / sub).mkdir(parents=True)
    rules = folder / "rules.txt"
    rules.unlink(missing_ok=True)
    (folder / working_notes.NAME).unlink(missing_ok=True)
    return handed.lay(
        seat,
        kind,
        folder / "base",
        folder / "examples",
        handed.chosen(whose),
        others_dir=folder / OTHERS,
        rules=lambda who: seat("rules", {"kind": kind, "dest": str(rules), **who, "every": True}),
    )


def _docx(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.suffix.lower() == ".docx") if folder.is_dir() else []


def _not_read(folder: Path, laid_out: dict[str, Any], laid: list[Path]) -> str:
    """The ending when the kind's library or its voice could not be read ("" when both were): never called empty."""
    got, voice = laid_out["library"], laid_out["voice"]
    if not got.get("ok"):
        return f"library_{got.get('error') or 'unread'}"
    if not laid and not _docx(folder / OTHERS) and not got.get("kinds"):  # nothing, and no name of anything else
        print("THE LIBRARY COULD NOT BE READ: ask again")
        return "library_unread"
    if unreached(voice):  # the voice read never reached the seat: the row waits, as for any unread input
        print(f"THE VOICE COULD NOT BE READ ({voice.get('error') or 'unread'}): ask again")
        return f"voice_{voice.get('error') or 'unread'}"
    handed.stamp(folder)  # when this attorney's voice was first laid out here: a re-run never ages a draft
    return ""


def _show(home: Path, folder: Path, kind: str, laid_out: dict[str, Any], laid: list[Path]) -> None:
    """The lines the lead is shown of one kind as laid out in ``folder``: its rules and SMD's notes, its papers
    (``laid``), whose stand for the firm's, and the voice."""
    rules, ruled = folder / "rules.txt", laid_out["rules"]
    given = ruled.get("ok") and rules.is_file()
    notes, skipped = folder / working_notes.NAME, ruled.get("notes_skipped")
    for line in [
        *([str(rules), *tool_says.once(home, [tool_says.RULES])] if given else []),
        *firm_rules.said(kind, ruled),
        *([str(notes), *tool_says.once(home, [working_notes.SMD_NOTES])] if notes.is_file() else []),
        *([f"SMD NOTES LEFT OUT: {skipped}"] if skipped else []),
    ]:
        print(line)
    for f in laid:  # the finished papers first: a new document starts as a copy of one
        print(f if f.parent.name == "examples" else f"{BLANK_FORM} {f}")
    for line in laid_out["library"].get("standard") or []:  # whose paper stands for the firm's, or why nobody's does
        print(line)
    for line in handed.told(folder / "examples"):  # the voice the paper is written in, after the papers
        print(line)


def library(seat: SeatCall, home: Path, row: dict[str, Any], rest: list[str], signer: str = "") -> str:
    """The kind's forms and finished examples, the signer's own where the library holds them (the ones the format
    check in ``check`` then reads, result_format.examples_dirs), and that signer's rules in ``rules.txt`` beside them.
    What neither the signer nor the firm has is named, with the other attorneys' of it apart (library_lead.py).
    ``signer``: the attorney the lead says signs (``--for``)."""
    from document_deliverables.support.handed_task import library_slots, named_slots
    from document_deliverables.support.result_format import record_asked

    slots, known = named_slots(" ".join(rest)) if rest else (library_slots(row), True)
    if not slots:
        return "no_kind"
    got, unread = _whose(seat, home, row, signer)
    attorney_marks.keep(home, got)
    chosen = got.get("whose") or {}
    if signer and (unread or chosen.get("hold")):
        if got.get("roster"):
            print(f"--for FITS NO ONE ATTORNEY; the firm's attorneys: {', '.join(got['roster'])}")
        return "signer_unread" if unread else str(chosen["hold"])
    # No attorney, or a hold: every attorney's examples and the firm-wide rules.
    whose = chosen if chosen.get("key") and not chosen.get("hold") else None
    for line in library_who.said(got, bool(row.get("delivered"))) if not unread else []:
        print(line)
    n, held = 0, set[str]()
    for kind, sub in slots:
        folder = home / "library" / (sub or kind)
        laid_out = _lay_library(seat, folder, kind, whose)
        got = laid_out["library"]
        laid = _docx(folder / "examples") + _docx(folder / "base")  # Word files only: a choice record is none
        gone = retire(home, row, folder, unread=unread)  # what it answered is the row's now: the claim's others go
        if stop := _not_read(folder, laid_out, laid):
            return stop
        if gone:
            print(f"TAKEN OUT OF inputs/: {gone} other attorneys' examples and forms of {kind}; draft from {folder}")
        held |= set(got.get("kinds") or [])
        _show(home, folder, kind, laid_out, laid)
        others = _docx(folder / OTHERS)
        n += len(laid) + len(others)
        signer = str((whose or {}).get("name") or (whose or {}).get("key") or "")
        lines = said(kind, signer, folder / OTHERS, got.get("missing") or [])
        if not _docx(folder / "examples") and not any(x.startswith("NO EXAMPLE") for x in lines):
            lines.append(f"NO FINISHED EXAMPLE under {kind}")
        for line in lines:
            print(line)
    record_asked(home, slots)  # the ones the check compares with
    if unread:
        print("THE SIGNER COULD NOT BE READ: these are every attorney's; ask again for the signer's own")
    if n:
        return f"{n} signer_unread" if unread else str(n)
    # Ask again by one of these names: each kind a reader named carries its description, the signer's first.
    from document_deliverables.library.keeper import library_find, stock_keeper_state

    keeper = stock_keeper_state.home(home.parent)
    print(f"THE LIBRARY HOLDS {library_find.said_kinds(keeper, sorted(held), signer)}")
    return "0 empty_slot" if known else "no_such_name"


def exhibit_rules(seat: SeatCall, home: Path, row: dict[str, Any]) -> str | None:
    """The firm's recorded rules, the signer's and the firm-wide ones for every kind of document, as ``rules.txt`` for
    an exhibit (what speaks of exhibits is recorded for the papers that produce them); None when not read."""
    from document_deliverables.support.exhibit_names import SIGNER_UNREAD

    got, unread = _whose(seat, home, row, "")
    chosen = got.get("whose") or {}
    whose = chosen if chosen.get("key") and not chosen.get("hold") else None
    dest = home / "library" / "exhibits" / "rules.txt"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.unlink(missing_ok=True)
    ruled = seat("rules", {"kind": "exhibits", "dest": str(dest), "whose": whose, "every": True})
    if not ruled.get("ok") or ruled.get("unread") or not dest.is_file():
        return None
    return _read(dest) + (f"\n{SIGNER_UNREAD}\n" if unread else "")


__all__ = ["exhibit_rules", "library"]
