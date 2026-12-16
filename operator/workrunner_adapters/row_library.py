"""The firm's Document Library for the lead's document (``row_tools library``): whose files it takes, the files laid out,
and the lines the lead is shown. Reads only."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from workrunner_adapters.library_lead import OTHERS, said
from workrunner_adapters.seat_calls import SeatCall


def _whose(seat: SeatCall, home: Path, row: dict[str, Any]) -> tuple[dict[str, Any] | None, bool]:
    """Whose finished examples and rules the row's document takes, as the recipe route asks it (seat_job.lay_out,
    library_choice.decide): the matter's attorney, or one the request names. None (no case set, not read, or held):
    every attorney's examples and the firm-wide rules, as before. And whether the read failed, so it is said."""
    if not row.get("matter_id"):
        return None, False
    asked = home / "inputs" / "request" / "request.txt"  # flow.REQUEST_FILES[0], laid out at the claim
    text = asked.read_text(encoding="utf-8") if asked.is_file() else ""
    got = seat("matter_attorney", {"matter_id": str(row["matter_id"]), "request": text})
    whose = got.get("whose") if got.get("ok") else None
    # The firm's own (no attorney on the case: decide's empty Whose) is every attorney's, as before.
    mine = dict(whose) if isinstance(whose, dict) and whose.get("key") and not whose.get("hold") else None
    return mine, not got.get("ok")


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


def library(seat: SeatCall, home: Path, row: dict[str, Any], rest: list[str]) -> str:
    """The kind's forms and finished examples, the signer's own where the library holds them (the ones the format
    check in ``check`` then reads, result_format.examples_dirs), and that signer's rules in ``rules.txt`` beside them.
    What neither the signer nor the firm has is named, with the other attorneys' of it apart (library_lead.py)."""
    from workrunner_adapters.handover_job import library_slots, named_slots
    from workrunner_adapters.result_format import record_asked

    slots, known = named_slots(" ".join(rest)) if rest else (library_slots(row), True)
    if not slots:
        return "no_kind"
    record_asked(home, slots)  # the ones the check compares with
    whose, unread = _whose(seat, home, row)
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
        if seat("rules", {"kind": kind, "dest": str(rules), "whose": whose}).get("ok") and rules.is_file():
            print(rules)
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
