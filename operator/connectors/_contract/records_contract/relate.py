"""How a file's name relates to the words a paper was asked for in (ADR 0102).

A file whose name and folder share no word with the request's own words (after stop words and credentials) is
not shown to be the paper asked for.
"""

from __future__ import annotations

import re
from typing import Any

_WORD = re.compile(r"[a-z0-9]+")
STOP = frozenset(
    "a an and any all as at by for from in into me my of on or our please send the their this to with records record "
    "copy copies file files document documents note notes report reports visit visits every each attached attach "
    "email emails".split()
)
CREDENTIALS = frozenset("md m d do psyd phd abpp atr bc faaos faoa dr np pa rn".split())


def _norm(token: str) -> str:
    return token.lstrip("0") or "0" if token.isdigit() else token


def tokens(text: Any) -> set[str]:
    """Casefolded letter-or-digit runs, numbers without leading zeros."""
    return {_norm(t) for t in _WORD.findall(str(text or "").casefold())}


def relates(name: Any, folder: Any, asked: str) -> bool:
    """Does a file's name or folder share a word with the words it was asked for in?"""
    return bool(tokens(f"{name or ''} {folder or ''}") & (tokens(asked) - STOP - CREDENTIALS))


__all__ = ["CREDENTIALS", "STOP", "relates", "tokens"]
