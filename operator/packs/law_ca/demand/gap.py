"""The records and billing gap audit, written by code from what the reads named and what the file's text holds.

For every provider either bills read named, code searches every document's text the wall kept for the
provider's name. A provider with a bill in the file, or a document filed under its own name, has records;
any other gets one line: "named in <file>, no records found". That is code's negative, and code says how far
it reaches: a file with no readable text is counted ("N files have no readable text"), because a provider's
records may be among them. A provider in the letter's bills table never gets a not-found line (``rows``
leaves it out, and the kind's check refuses a gap audit that has one: ``contradicts``).

The audit also lists what nobody read: the documents held out by the privilege wall and why, the ones that
could not be read, and the ones a machine transcribed. Its date is the day the file was pulled.
"""

from __future__ import annotations

import re
from typing import Any

from packs.law_ca.demand import bills

#: How many files one line names before it says how many more.
NAMED_MAX = 5


def _named_in(key: str, folded: dict[str, str]) -> list[str]:
    """The files whose folded text names the folded name ``key`` as whole words."""
    pattern = re.compile(rf"\b{re.escape(key)}\b")
    return [file for file, text in folded.items() if pattern.search(text)]


def rows(
    providers: list[dict[str, Any]], charges: list[dict[str, Any]], texts: dict[str, str], own: dict[str, str]
) -> list[dict[str, Any]]:
    """One not-found row per provider the reads named that has no bill in the file and no document of its own.

    ``texts``: each kept document's text by its file name; ``own``: each document's file name by its own name
    and folder, for "a document filed under the provider's name"."""
    billed = {bills.fold(c["provider"]) for c in charges}
    folded = {file: bills.fold(text) for file, text in texts.items()}
    out, seen = [], set()
    for p in providers:
        key = bills.fold(p["name"])
        if not key or key in seen or key in billed:
            continue
        seen.add(key)
        if any(re.search(rf"\b{re.escape(key)}\b", bills.fold(label)) for label in own):
            continue
        named = _named_in(key, folded) or [p["file"]]
        out.append({"provider": p["name"], "named_in": sorted(set(named)), "found": False})
    return out


def contradicts(gap_rows: list[dict[str, Any]], charges: list[dict[str, Any]]) -> list[str]:
    """Each provider the audit says has no records though the letter's bills table carries a bill of it."""
    billed = {bills.fold(c["provider"]) for c in charges}
    return [r["provider"] for r in gap_rows if not r.get("found") and bills.fold(r["provider"]) in billed]


def sentence(row: dict[str, Any]) -> str:
    named = row["named_in"]
    shown = ", ".join(named[:NAMED_MAX]) + (f" and {len(named) - NAMED_MAX} more" if len(named) > NAMED_MAX else "")
    return f"{row['provider']}: named in {shown}, no records found."


def unreadable(count: int) -> str:
    return f"{count} files have no readable text; a provider's records may be among them."


def paragraphs(
    gap_rows: list[dict[str, Any]], *, matter: str, pulled_on: str, held_out: list[dict[str, Any]],
    not_read: list[str], machine: list[str],
) -> list[tuple[str, bool]]:  # fmt: skip
    """The audit as plain paragraphs, each (text, bold), for companion.plain."""
    out: list[tuple[str, bool]] = [(f"Records and Billing Gap Audit: matter {matter}", True)]
    out.append((f"As of the matter's file on {pulled_on}.", False))
    out.append(("Providers named in the file with no records found", True))
    out += [(sentence(r), False) for r in gap_rows] or [
        ("None: every provider named has records or bills in the file.", False)
    ]
    if not_read:
        out.append((unreadable(len(not_read)), False))
    out.append(("Held out, not read", True))
    lines = [f"{h['name']}: {h['reason']}" for h in held_out] + [f"{n}: no readable text" for n in not_read]
    out += [(line, False) for line in lines] or [("None.", False)]
    out.append(("Read by machine transcription, not by a person", True))
    out += [(n, False) for n in machine] or [("None.", False)]
    return out
