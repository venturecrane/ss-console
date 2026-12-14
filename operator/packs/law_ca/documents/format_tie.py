"""When the firm's examples split evenly on a role, code settles it: one rule for every kind, never a hold for SMD.

WHY (2026-12-13, the readiness sweep). A discovery response was held ``format_role_ambiguous`` before any paid
run because two of the firm's examples disagreed on how one kind of paragraph is spaced (format_check.py). A
tie is a decision code can make, and a hold for it puts a person in the loop for nothing the firm asked.

THE RULE, the same for the library step, the format writer and both format checks (each reads the firm's values
through format_check.firm_uses, so they never disagree):

1. ``attorney_own``: the requesting attorney's own examples (the files the workspace laid out from that
   attorney's tier, chosen.py's record beside the examples), where they settle the role by a majority;
2. ``newest``: else the newest example that shows the role, as the firm's current practice: the date the
   document itself records (its core properties, modified, else created), then the later in the order the
   examples were given.

Each settled tie is recorded (role, property, rule) in the job's library result and in the note to the
attorney. Only a role no example shows is left unchecked, as before. The rule settles only what used to hold the
job (each role's spacing and underline); a paragraph layout the examples split on (indent, justification, space
before and after) stays absent, left as drafted and never checked, as before (format_apply).
"""

from __future__ import annotations

import re
import zipfile
from collections import Counter
from collections.abc import Callable, Sequence
from io import BytesIO
from pathlib import Path
from typing import Any

ATTORNEY_OWN, NEWEST = "attorney_own", "newest"
#: The attorney's own tiers in chosen.py's record (operator_connector_sdk.library.pick ATTORNEY, ATTORNEY_ANY_SET).
_OWN_TIERS = ("attorney", "attorney_any_set")
_DATE = re.compile(rb"<dcterms:(modified|created)\b[^>]*>([^<]{4,40})</dcterms:\1>")
#: The note's code and sentence for a settled tie (the note's ``detail`` names the role and the rule).
NOTE = "format_tie_settled"
NOTE_TEXT = "The firm's finished examples were split evenly on the formatting named here; it was set by the rule named."
_RULE_WORDS = {ATTORNEY_OWN: "the requesting attorney's own examples", NEWEST: "the newest example"}


class Example(bytes):
    """A finished example's bytes, with whether it is the requesting attorney's own (``own``)."""

    own: bool = False

    def __new__(cls, data: bytes, own: bool = False) -> Example:
        made = super().__new__(cls, data)
        made.own = own
        return made


def own_names(folder: Path) -> set[str]:
    """The files of ``folder`` the workspace laid out from the attorney's own tier (chosen.py's record)."""
    from packs.law_ca.documents import chosen

    record = chosen.read(folder)
    raw = record.get("examples")
    files: list[Any] = raw if isinstance(raw, list) else []
    return {str(f.get("name")) for f in files if isinstance(f, dict) and f.get("tier") in _OWN_TIERS}


def dated(data: bytes) -> str:
    """The date the document records of itself (core properties: modified, else created), or ""."""
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            core = z.read("docProps/core.xml")[:65536] if "docProps/core.xml" in z.namelist() else b""
    except (zipfile.BadZipFile, KeyError, OSError, ValueError):
        return ""
    found = {m.group(1): m.group(2) for m in _DATE.finditer(core)}
    return (found.get(b"modified") or found.get(b"created") or b"").decode("ascii", "replace").strip()


def decide(cast: Sequence[tuple[Any, int]], examples: Sequence[bytes]) -> tuple[Any, str | None] | None:
    """The value of a role from each example's own value (``cast``: (value, the example's index)): the majority,
    rule None; on a tie, among the values tied for the most examples only, the attorney's own majority, else the
    newest example's. None when no example cast one."""
    if not cast:
        return None
    counts = Counter(v for v, _i in cast)
    top = _majority(counts)
    if top is not None:
        return top, None
    # Only the values tied for the most examples are candidates: a minority value is never chosen.
    most = max(counts.values())
    tied = [(v, i) for v, i in cast if counts[v] == most]
    own = _majority(Counter(v for v, i in tied if getattr(examples[i], "own", False)))
    if own is not None:
        return own, ATTORNEY_OWN
    newest = max(tied, key=lambda vi: (dated(examples[vi[1]]), vi[1]))
    return newest[0], NEWEST


def settle(
    votes: dict[tuple[str, str], list[tuple[Any, int]]], examples: Sequence[bytes]
) -> tuple[dict[tuple[str, str], Any], tuple[tuple[str, str, str], ...]]:
    """Each key's value (``decide``), and each key settled on a tie with the rule used, sorted."""
    settled: dict[tuple[str, str], Any] = {}
    decided: list[tuple[str, str, str]] = []
    for key, cast in votes.items():
        got = decide(cast, examples)
        if got is not None:
            settled[key] = got[0]
            if got[1] is not None:
                decided.append((key[0], key[1], got[1]))
    return settled, tuple(sorted(decided))


def _majority(counter: Counter[Any]) -> Any:
    ranked = counter.most_common(2)
    if not ranked or (len(ranked) == 2 and ranked[0][1] == ranked[1][1]):
        return None
    return ranked[0][0]


def why(decided: Sequence[tuple[str, str, str]]) -> list[str]:
    """Each settled tie in words, for the note's ``detail``: the property, the role and the rule followed."""
    return [f"The {prop} of the {role} followed {_RULE_WORDS.get(rule, rule)}." for role, prop, rule in decided]


def notes(documents: list[dict[str, Any]], read: Callable[[dict[str, Any]], bytes], refs: Any) -> list[dict[str, Any]]:
    """Each tie settled for a made Word file (its own reference, reference.py), as a line of the note to the
    attorney under that file: the property, the role and the rule followed (``why``). The note itself is no
    document of the set (discovery/companion.py)."""
    from packs.law_ca.discovery import companion

    out: list[dict[str, Any]] = []
    for d in documents:
        if not str(d.get("name", "")).lower().endswith(".docx") or companion.is_note(str(d["name"])):
            continue
        data = read(d)
        decided = refs.of(data).firm.decided if data else ()
        out += [{"code": NOTE, "file": d["name"], "detail": line} for line in why(decided)]
    return out


__all__ = [
    "ATTORNEY_OWN",
    "NEWEST",
    "NOTE",
    "NOTE_TEXT",
    "Example",
    "dated",
    "decide",
    "notes",
    "own_names",
    "settle",
    "why",
]
