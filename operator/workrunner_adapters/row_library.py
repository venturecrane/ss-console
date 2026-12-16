"""The firm's Document Library for the lead's document (``row_tools library``): whose files it takes, the files laid out,
and the lines the lead is shown. Reads only."""

from __future__ import annotations

import shutil
from email.utils import parseaddr
from pathlib import Path
from typing import Any

from workrunner_adapters import firm_rules, library_choice
from workrunner_adapters.library_lead import OTHERS, said
from workrunner_adapters.seat_calls import SeatCall


def _sender(home: Path, row: dict[str, Any], text: str) -> str:
    """The address the request came from: the request email as laid out (handover_job ``_message``), else the row's own
    record of it."""
    lines = text.splitlines()
    if len(lines) > 1 and lines[0].startswith("From: ") and lines[1].startswith("Received: "):
        return parseaddr(lines[0][len("From: ") :])[1]
    envelope = row.get("envelope") or {}
    return parseaddr(str(envelope.get("requested_by") or envelope.get("requester") or ""))[1]


def _whose(seat: SeatCall, home: Path, row: dict[str, Any], signer: str) -> tuple[dict[str, Any], bool]:
    """Whose finished examples and rules the row's document takes, as the recipe route asks it (seat_job.lay_out,
    library_choice.decide); {} when not read. And whether the read failed, so it is said."""
    asked = home / "inputs" / "request" / "request.txt"  # flow.REQUEST_FILES[0], laid out at the claim
    text = asked.read_text(encoding="utf-8") if asked.is_file() else ""
    args = {"matter_id": str(row.get("matter_id") or ""), "request": text, "sender": _sender(home, row, text)}
    if not any((args["matter_id"], args["sender"], signer)):
        return {}, False
    got = seat("matter_attorney", args | ({"signer": signer} if signer else {}))
    whose = got.get("whose") if got.get("ok") else None
    return dict(whose) if isinstance(whose, dict) else {}, not got.get("ok")


def _chosen_line(whose: dict[str, Any]) -> str:
    """Who the examples and rules were chosen for, and why."""
    if whose.get("hold"):
        return f"CHOSEN FOR nobody ({whose['hold']}): every attorney's examples and the firm's rules"
    source = str(whose.get("source") or library_choice.NOBODY)
    name = whose.get("name") or whose.get("key")
    if not name:
        return f"CHOSEN FOR the firm: {library_choice.WHY[library_choice.NOBODY]}; every attorney's examples"
    return f"CHOSEN FOR {name}: {library_choice.WHY.get(source, source)}"


def _lay_library(seat: SeatCall, folder: Path, kind: str, whose: dict[str, Any] | None) -> dict[str, Any]:
    """One kind's base, examples and other attorneys' files in ``folder`` (library_lead.py), emptied first so no
    earlier call's files (another attorney's examples, a stale choice record) are read as this one's."""
    for sub in ("base", "examples", OTHERS):
        shutil.rmtree(folder / sub, ignore_errors=True)
        (folder / sub).mkdir(parents=True)
    dirs = {"base_dir": folder / "base", "examples_dir": folder / "examples", "others_dir": folder / OTHERS}
    return seat(
        "library", {"kind": kind, **{k: str(v) for k, v in dirs.items()}, **({"whose": whose} if whose else {})}
    )


def _docx(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.suffix.lower() == ".docx") if folder.is_dir() else []


def library(seat: SeatCall, home: Path, row: dict[str, Any], rest: list[str], signer: str = "") -> str:
    """The kind's forms and finished examples, the signer's own where the library holds them (the ones the format
    check in ``check`` then reads, result_format.examples_dirs), and that signer's rules in ``rules.txt`` beside them.
    What neither the signer nor the firm has is named, with the other attorneys' of it apart (library_lead.py).
    ``signer``: the attorney who will sign, when the lead knows it is someone else."""
    from workrunner_adapters.handover_job import library_slots, named_slots
    from workrunner_adapters.result_format import record_asked

    slots, known = named_slots(" ".join(rest)) if rest else (library_slots(row), True)
    if not slots:
        return "no_kind"
    record_asked(home, slots)  # the ones the check compares with
    chosen, unread = _whose(seat, home, row, signer)
    if signer and (unread or chosen.get("hold")):
        return "signer_unread" if unread else str(chosen["hold"])
    # No attorney, or a hold: every attorney's examples and the firm-wide rules.
    whose = chosen if chosen.get("key") and not chosen.get("hold") else None
    if not unread:
        print(_chosen_line(chosen))
    n, held = 0, set[str]()
    for kind, sub in slots:
        folder = home / "library" / (sub or kind)
        rules = folder / "rules.txt"
        rules.unlink(missing_ok=True)
        got = _lay_library(seat, folder, kind, whose)
        if not got.get("ok"):
            return f"library_{got.get('error') or 'unread'}"
        laid = _docx(folder / "base") + _docx(folder / "examples")  # Word files only: a choice record is none
        if (
            not laid and not _docx(folder / OTHERS) and not got.get("kinds")
        ):  # nothing, and no name of anything else: not read, never empty
            print("THE LIBRARY COULD NOT BE READ: ask again")
            return "library_unread"
        held |= set(got.get("kinds") or [])
        ruled = seat("rules", {"kind": kind, "dest": str(rules), "whose": whose, "every": True})
        for line in [*([str(rules)] if ruled.get("ok") and rules.is_file() else []), *firm_rules.said(kind, ruled)]:
            print(line)
        for f in laid:
            print(f)
        others = _docx(folder / OTHERS)
        n += len(laid) + len(others)
        signer = str((whose or {}).get("name") or (whose or {}).get("key") or "")
        lines = said(kind, signer, folder / OTHERS, got.get("missing") or [])
        if not _docx(folder / "examples") and not any(x.startswith("NO EXAMPLE") for x in lines):
            lines.append(f"NO FINISHED EXAMPLE under {kind}")
        for line in lines:
            print(line)
    if unread:
        print("THE SIGNER COULD NOT BE READ: these are every attorney's; ask again for the signer's own")
    if n:
        return f"{n} signer_unread" if unread else str(n)
    print(f"THE LIBRARY HOLDS {', '.join(sorted(held))}")  # ask again by one of these names
    return "0 empty_slot" if known else "no_such_name"


__all__ = ["library"]
