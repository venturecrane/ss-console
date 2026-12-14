"""What a drafting request email says, read by code, never by the model: whether it asks to
change a filed document, which delivered documents it names (the kind of set and its number, as
the firm writes them), and which kinds of paper a change covers. Split from ``drafting_route``
(the module-size ceiling); the routing decisions stay there.
"""

from __future__ import annotations

import json
import re
from typing import Any

from . import drafting_revise_units as revise_units


#: A change asked of what is already there (``asked_delivery``): the attorney's
#: own verb for changing a document, read by code, never by the model.
CHANGE_ASK = re.compile(
    r"(?i)\b(?:revis(?:e|ed|ing|ion|ions)|edit(?:s|ed|ing)?|"
    r"chang(?:e|es|ed|ing)|fix(?:ed|ing)?|modif(?:y|ied|ying)|redo|"
    # Remaking a filed document is changing it ("redraft the special interrogatories", 2026-12-08).
    r"redraft(?:s|ed|ing)?|rewrit(?:e|es|ing|ten)|rework(?:s|ed|ing)?)\b"
)
#: Words a fresh request uses of NEW work as often as of a change ("the amended
#: complaint", "updated records", "the correct address"): a change only when the
#: email also names the delivered document (``names_delivery``; review, 2026-12-02).
_LOOSE_ASK = re.compile(r"(?i)\b(?:amend(?:ed|ing|ment)?|updat(?:e|ed|ing)|correct(?:ed|ing|ion|ions)?)\b")
#: Words of a delivered file's name that name no document of its own.
_NAME_NOISE = frozenset({"draft", "attorney", "review", "notes", "docx", "with", "from", "plaintiff", "defendant"})


#: The filed files an email may name a delivery by: its Word drafts and the court forms code filled on the
#: firm's own copy (role "form", 2026-12-13: "the form rogs" names a delivery that filed them).
NAMED_ROLES = ("draft", "form")


def _name_words(row: dict[str, Any]) -> set[str]:
    try:
        files = (json.loads(row.get("delivery_json") or "{}") or {}).get("files") or []
    except (TypeError, ValueError):
        return set()
    out: set[str] = set()
    for f in files:
        if isinstance(f, dict) and f.get("role", "draft") in NAMED_ROLES:
            words = re.findall(r"[a-z]{4,}", str(f.get("name") or "").lower())
            out |= {w[:6] for w in words if w not in _NAME_NOISE}
    return out


def names_delivery(text: str, delivered: list[dict[str, Any]]) -> bool:
    """The email names a delivered document: two words of its file name (one
    when the name has one), compared on their first six letters."""
    said = {w[:6] for w in re.findall(r"[a-z]{4,}", (text or "").lower())}
    for row in delivered:
        words = _name_words(row)
        if words and len(words & said) >= min(2, len(words)):
            return True
    return False


#: New paper served, to be answered ("served amended interrogatories; please
#: prepare responses"): fresh work in a new thread, whatever change word it uses.
_SERVED = re.compile(r"(?i)\b(?:serv(?:e|ed|ing)|propound(?:ed|ing)?)\b")
_DRAFT_ASK = re.compile(r"(?i)\b(?:prepar(?:e|ing)|draft(?:ing)?)\b")
_NUMBERS = "one two three four five six seven eight nine ten".split()
_ORDINALS = "first second third fourth fifth sixth seventh eighth ninth tenth".split()
_SET_WORDS = {w: str(i) for words in (_NUMBERS, _ORDINALS) for i, w in enumerate(words, 1)}
#: A set's number as the firm writes it: "Set Two", "set 2", "Set No. 2", "2nd set", "second set".
_SET_NO = re.compile(
    rf"(?i)\bset\s+(?:no\.?\s*|number\s+)?({'|'.join(_NUMBERS)}|\d{{1,2}})\b"
    rf"|\b({'|'.join(_ORDINALS)}|\d{{1,2}}(?:st|nd|rd|th))\s+set\b"
)


def set_numbers(names: list[str]) -> set[str]:
    """Set numbers named, as digits: a file's "Set Two" and an email's "set 2" or "2nd set" are one set."""
    found = [a or b for n in names for a, b in _SET_NO.findall(n)]
    return {_SET_WORDS.get(m.lower(), m.lower().rstrip("stndrh").lstrip("0") or "0") for m in found}


def _another_set(text: str, delivered: list[dict[str, Any]]) -> bool:
    """The email names a set number no delivered file carries ("Set Two")."""
    said = set_numbers([text or ""])
    if not said:
        return False
    names: list[str] = []
    for row in delivered:
        try:
            files = (json.loads(row.get("delivery_json") or "{}") or {}).get("files") or []
        except (TypeError, ValueError):
            continue
        names += [str(f.get("name") or "") for f in files if isinstance(f, dict)]
    return bool(said - set_numbers(names))


def asks_change(text: str, delivered: list[dict[str, Any]], attached: bool = False) -> bool:
    new_paper = _DRAFT_ASK.search(text or "") and (attached or _SERVED.search(text or ""))
    if new_paper or _another_set(text, delivered):
        return False  # new paper to answer (review r9, 2026-12-02), never a change to the filed set
    if CHANGE_ASK.search(text or ""):
        return True
    return bool(_LOOSE_ASK.search(text or "")) and names_delivery(text, delivered)


def draft_names(row: dict[str, Any]) -> list[str]:
    try:
        files = (json.loads(row.get("delivery_json") or "{}") or {}).get("files") or []
    except (TypeError, ValueError):
        return []
    return [str(f.get("name") or "") for f in files if isinstance(f, dict) and f.get("role", "draft") in NAMED_ROLES]


#: What a change rests on, after the document it changes: "revise the form interrogatory
#: responses, set two, based on the amended responses to the requests for admission".
_BASIS = re.compile(
    r"(?i)\b(?:based\s+(?:up)?on|in\s+light\s+of|per|according\s+to|consistent\s+with|to\s+match|to\s+reflect)\b"
)


def asked_of(text: str) -> str:
    """The part of the email naming the document to change: before what the change rests on,
    when that part names a kind of set; else the whole email."""
    head = _BASIS.split(text or "", maxsplit=1)[0]
    return head if revise_units.set_types_named(head) else text or ""


def how_named(text: str, row: dict[str, Any]) -> int:
    """How closely the email names one delivery's filed documents: 3, the kind of
    set and its number; 2, the kind of set (the email or the file gives no number);
    1, two words of a file's name; 0, not at all, or a kind or number it does not hold.
    The kind and number are read from the document the email changes (``asked_of``),
    never from the one it names as the reason."""
    names, asked = draft_names(row), asked_of(text)
    said_kinds, kinds = revise_units.set_types_named(asked), set().union(*map(revise_units.set_types_named, names))
    if said_kinds and kinds:
        if not said_kinds & kinds:
            return 0
        # Numbers count only on files of the kinds the email names: "special interrogatories set two" is never
        # matched by a filed "Form Interrogatories, Set Two" (second review of #4611).
        named = [
            n for n in names if not revise_units.set_types_named(n) or revise_units.set_types_named(n) & said_kinds
        ]
        said_sets, sets = set_numbers([asked]), set_numbers(named)
        if said_sets and sets:
            return 3 if said_sets & sets else 0
        return 2
    return 1 if names_delivery(text, [row]) else 0


#: Every filed paper of the class, whatever its kind ("correct all the discovery").
_ALL_PAPERS = re.compile(
    r"(?i)\ball\s+(?:of\s+)?(?:the\s+|our\s+)?(?:discovery|sets|responses|papers|requests|interrogatories)\b"
)


def kinds_asked(text: str) -> frozenset[str] | None:
    """The kinds of paper the change names (``asked_of``: never the paper it rests on); None for
    every paper of the class ("all the discovery"); empty when it names neither."""
    asked = asked_of(text)
    kinds = revise_units.set_types_named(asked)
    if kinds:
        return frozenset(kinds)
    return None if _ALL_PAPERS.search(asked) else frozenset()
