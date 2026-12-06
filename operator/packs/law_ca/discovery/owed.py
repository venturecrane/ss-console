"""Which served sets are owed, decided by code from the values the reader returned.

The reader reports every discovery paper it found and what each says about
itself. It does not decide which ones our client must answer: a response
paper, a set our client propounded, a set a confirmed response already
answers, and a set served on another party are dropped here, by rule, whatever
the reader thought (plan, named risk 6).

Who a paper names is matched by tokens: a record name matches when its words
appear, in order and next to each other, in the name as printed, comparing
letters and digits only. So "Plaintiff ROWAN PELL" and "Rowan Pell." both name
our client "Rowan Pell". A responding party that names neither our client nor
another party in the record is unknown, and unknown is never "not owed": it
stops for a person (``party_unmatched``).
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent


def load_table(name: str) -> dict[str, Any]:
    with (_HERE / name).open("rb") as fh:
        return tomllib.load(fh)


SET_TYPES: dict[str, Any] = load_table("set_types.toml")
FORM_ITEMS: dict[str, Any] = load_table("form_items.toml")


def norm(name: Any) -> str:
    """A party name as compared on a caption: letter case and runs of whitespace forgiven, nothing else (ruling 2)."""
    return " ".join(str(name or "").casefold().split())


def tokens(name: Any) -> list[str]:
    return re.findall(r"[a-z0-9]+", str(name or "").casefold())


def names_party(printed: Any, record_name: Any) -> bool:
    """The record name's tokens appear, in order and contiguous, among the printed name's tokens."""
    want, got = tokens(record_name), tokens(printed)
    return bool(want) and any(got[i : i + len(want)] == want for i in range(len(got) - len(want) + 1))


def loose(text: str) -> str:
    """A literal phrase as a pattern that forgives runs of spaces (letter case is forgiven by the flag)."""
    return r"\s+".join(re.escape(w) for w in text.split())


def set_type_of(value: Any) -> str | None:
    """The closed-list key for what the reader called the type, by key or by label; None when not listed."""
    wanted = norm(value).replace(" ", "_")
    for key, entry in SET_TYPES.items():
        if wanted == key or norm(value) == norm(entry.get("label")):
            return key
    return None


def numbering_of(set_type: str) -> str:
    return str(SET_TYPES[set_type]["numbering"])


def heading_pattern(set_type: str) -> re.Pattern[str]:
    """A request's heading in a plain set: one of the type's heading words, "NO.", its number in group 1."""
    labels = sorted(SET_TYPES[set_type].get("headings", []), key=len, reverse=True)
    words = "|".join(loose(label) for label in labels) or r"(?!)"
    return re.compile(rf"(?:{words})\s+NO\.?\s*(\d+)\s*[:.]?", re.IGNORECASE)


@dataclass(frozen=True)
class Decision:
    """Code's verdict on one candidate. ``owed`` is None when its type is on no list or its party is unknown."""

    owed: bool | None
    not_owed_because: str | None
    excluded: bool  # dropped by a rule that holds whatever the type is
    party_unknown: bool = False


def _responding(candidate: dict[str, Any], our_client: str, parties: list[dict[str, Any]]) -> str:
    """ "ours", "other" (it names a different record party) or "unknown"."""
    printed = candidate.get("propounded_to")
    if names_party(printed, our_client):
        return "ours"
    others = [p.get("name") for p in parties if not names_party(p.get("name"), our_client)]
    return "other" if any(names_party(printed, name) for name in others) else "unknown"


def answers(response: dict[str, Any], served: dict[str, Any]) -> bool:
    """A response paper answers a served set when its type and number match and its parties are the set's, swapped."""
    return (
        bool(response.get("is_response"))
        and set_type_of(response.get("set_type")) == set_type_of(served.get("set_type"))
        and response.get("set_number") == served.get("set_number")
        and _same_party(response.get("propounded_by"), served.get("propounded_to"))
        and _same_party(response.get("propounded_to"), served.get("propounded_by"))
    )


def _same_party(a: Any, b: Any) -> bool:
    return names_party(a, b) or names_party(b, a)


def decide(
    candidate: dict[str, Any], our_client: str, parties: list[dict[str, Any]], answered: bool = False
) -> Decision:
    """The owed rules, in order. ``answered`` is code's confirmation that a response on the matter answers it."""
    reason = None
    if candidate.get("is_response"):
        reason = "is_a_response"
    elif names_party(candidate.get("propounded_by"), our_client):
        reason = "propounded_by_our_client"
    if set_type_of(candidate.get("set_type")) is None:
        # A paper on no list (a notice, a declaration) is listed apart; who it names decides nothing.
        return Decision(owed=None, not_owed_because=None, excluded=reason is not None)
    if reason is None and answered:
        reason = "already_answered"
    elif reason is None:
        responding = _responding(candidate, our_client, parties)
        if responding == "other":
            reason = "served_on_another_party"
        elif responding == "unknown":
            return Decision(owed=None, not_owed_because=None, excluded=False, party_unknown=True)
    return Decision(owed=reason is None, not_owed_because=reason, excluded=reason is not None)


@dataclass(frozen=True)
class Selection:
    """What the reading goes on with: the files to answer, or the question code to ask instead."""

    files: tuple[str, ...]
    question: str | None
    named_not_owed: tuple[str, ...] = ()


def select(owed_files: list[str], not_owed_files: list[str], ask_refers: list[list[str]]) -> Selection:
    """Which owed sets to answer, or which question to ask.

    ``ask_refers`` holds, per thing the request names, the papers it could mean.
    A request that names no paper means every set awaiting our client's
    response: all of them go on (none: ``served_missing``). Each thing named
    must fit exactly one awaiting set: one that fits only papers not awaiting
    us asks ``named_set_not_awaiting``; one that fits more than one awaiting
    set asks ``which_set``.
    """
    owed, not_owed = set(owed_files), set(not_owed_files)
    groups = [[f for f in g if f in owed or f in not_owed] for g in ask_refers]
    groups = [g for g in groups if g]
    if not groups:
        return Selection(tuple(owed_files), None) if owed_files else Selection((), "served_missing")
    chosen: list[str] = []
    named_not_owed: list[str] = []
    ambiguous = False
    for g in groups:
        awaiting = [f for f in g if f in owed]
        if not awaiting:
            named_not_owed += [f for f in g if f not in named_not_owed]
        elif len(awaiting) > 1:
            ambiguous = True
        elif awaiting[0] not in chosen:
            chosen.append(awaiting[0])
    if named_not_owed:
        return Selection((), "named_set_not_awaiting", tuple(named_not_owed))
    if ambiguous:
        return Selection((), "which_set")
    return Selection(tuple(f for f in owed_files if f in chosen), None)


def type_from_title(text: str) -> str | None:
    """The set type a paper's printed title names for certain, from its text layer; None when none does."""
    for key, entry in SET_TYPES.items():
        for title in entry.get("titles", []):
            if re.search(loose(title), text, re.IGNORECASE):
                return key
    return None
