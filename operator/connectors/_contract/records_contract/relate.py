"""How a file's name relates to the words a record was asked for in (ADR 0102).

Lifted from the records lane's ``jobs/records/rank.py`` (``score`` and what it reads), so the lane's
ranking and the work runner's ``matter_records`` kind relate a file to a request the same way: a file
whose name and folder share no word with the request's own words (after stop words and credentials) is
not shown to be the record asked for. ``rank`` imports every name here.
"""

from __future__ import annotations

import re
from typing import Any

from records_contract.internal import _WORD

STOP = frozenset(
    "a an and any all as at by for from in into me my of on or our please send the their this to with records record "
    "copy copies file files documents document notes note report reports visit visits every each attached attach "
    "email emails".split()
)
CREDENTIALS = frozenset("md m d do psyd phd abpp atr bc faaos faoa dr np pa rn".split())
_MONTHS = "january february march april may june july august september october november december".split()
_MDY = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})\b")


def _norm(token: str) -> str:
    return token.lstrip("0") or "0" if token.isdigit() else token


def tokens(text: Any) -> set[str]:
    """Casefolded letter-or-digit runs, numbers without leading zeros."""
    return {_norm(t) for t in _WORD.findall(str(text or "").casefold())}


def date_tokens(dates: Any) -> set[str]:
    """Each date's year, month (number, name, 3-letter name) and day."""
    out: set[str] = set()
    for d in dates if isinstance(dates, list) else [dates] if dates else []:
        out |= tokens(d) - CREDENTIALS
        for m, day, year in _MDY.findall(str(d)):
            if 1 <= int(m) <= 12:
                name = _MONTHS[int(m) - 1]
                out |= {name, name[:3], _norm(m), _norm(day), year[-2:] if len(year) == 2 else year}
    for name in list(out):
        if name in _MONTHS:
            out.add(name[:3])
    return out


def _words(rec: dict[str, Any]) -> tuple[set[str], set[str], set[str]]:
    hints = rec.get("hints") or {}
    provider = tokens(hints.get("provider")) - STOP - CREDENTIALS
    dates = date_tokens(hints.get("dates") or hints.get("date"))
    asked = tokens(rec.get("asked")) - STOP - CREDENTIALS - provider - dates
    return provider, asked, dates


def score(name: Any, rec: dict[str, Any]) -> int:
    have = tokens(name)
    provider, asked, dates = _words(rec)
    return 2 * len(provider & have) + len(asked & have) + len(dates & have)


def relates(name: Any, folder: Any, asked: str) -> bool:
    """Does a file's name or folder share a word with the record's own words (:func:`score` above 0)?"""
    return score(f"{name or ''} {folder or ''}", {"asked": asked}) > 0


def real_phrase(asked: str) -> bool:
    """Are the record's words enough to name a document: at least one word that is not a stop word, and
    either two words or more, or that one word of four letters or more ("the" or "it" alone never is)."""
    words = tokens(asked)
    content = words - STOP - CREDENTIALS
    return bool(content) and (len(words) >= 2 or any(len(w) >= 4 for w in content))


__all__ = ["CREDENTIALS", "STOP", "date_tokens", "real_phrase", "relates", "score", "tokens"]
