"""Which served sets are owed, decided by code from the values the reader returned.

The reader reports every discovery paper it found and what each says about
itself. It does not decide which ones our client must answer: a set our client
propounded, a set already answered, and a response paper are dropped here, by
rule, whatever the reader thought (plan, named risk 6).
"""

from __future__ import annotations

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
    """A party name as compared: letter case and runs of whitespace forgiven, nothing else (ruling 2)."""
    return " ".join(str(name or "").casefold().split())


def set_type_of(value: Any) -> str | None:
    """The closed-list key for what the reader called the type, by key or by label; None when not listed."""
    wanted = norm(value).replace(" ", "_")
    for key, entry in SET_TYPES.items():
        if wanted == key or norm(value) == norm(entry.get("label")):
            return key
    return None


def numbering_of(set_type: str) -> str:
    return str(SET_TYPES[set_type]["numbering"])


@dataclass(frozen=True)
class Decision:
    """Code's verdict on one candidate. ``owed`` is None when its type is on no list."""

    owed: bool | None
    not_owed_because: str | None
    excluded: bool  # dropped by a rule that holds whatever the type is


def decide(candidate: dict[str, Any], our_client: str) -> Decision:
    """The owed rules, in order. A response paper is never owed, even one that names our client."""
    reason = None
    if candidate.get("is_response"):
        reason = "is_a_response"
    elif norm(candidate.get("propounded_by")) == norm(our_client):
        reason = "propounded_by_our_client"
    elif candidate.get("response_on_matter"):
        reason = "already_answered"
    elif norm(candidate.get("propounded_to")) != norm(our_client):
        reason = "served_on_another_party"
    if set_type_of(candidate.get("set_type")) is None:
        return Decision(owed=None, not_owed_because=None, excluded=reason is not None)
    return Decision(owed=reason is None, not_owed_because=reason, excluded=reason is not None)


@dataclass(frozen=True)
class Selection:
    """What the reading goes on with: the files to answer, or the question code to ask instead."""

    files: tuple[str, ...]
    question: str | None


def select(owed_files: list[str], ask_names: list[str]) -> Selection:
    """One owed set, or an ask that names owed sets: go on. None owed: served_missing. Else: which_set."""
    if not owed_files:
        return Selection((), "served_missing")
    named = [f for f in owed_files if f in set(ask_names)]
    if named:
        return Selection(tuple(named), None)
    if ask_names:
        # The ask names a paper we do not owe: answering another set in its place would be a guess.
        return Selection((), "which_set")
    if len(owed_files) == 1:
        return Selection(tuple(owed_files), None)
    return Selection((), "which_set")
