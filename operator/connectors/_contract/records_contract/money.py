"""Amounts of money as code reads them, wherever they were written: with cents, whole dollars, or in words; and whether
a total comes to its parts and is printed where it is said to be."""

from __future__ import annotations

import re
from decimal import Decimal

_AMOUNT = re.compile(r"(?<![\w.])\$?\s?(\d{1,3}(?:,\d{3})+|\d+)\.(\d{2})(?!\d)")
_WORD_NUMBERS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen".split())} | {w: 10 * (i + 2) for i, w in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split())}  # fmt: skip
_SCALES = {"hundred": 100, "thousand": 1_000, "million": 1_000_000}
_IN_WORDS = re.compile(
    r"\b((?:(?:%s|hundred|thousand|million|and)[\s-]+)*(?:%s|hundred|thousand|million))\s+dollars\b"
    % ("|".join(_WORD_NUMBERS), "|".join(_WORD_NUMBERS)), re.I)  # fmt: skip
#: One amount printed alone, with or without cents: "$2,100", "50", "$1,250.00", "385.5".
_ALONE = re.compile(r"\$?\s?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?")
#: A number on its own, no part of a longer one: a table's own column prints no $.
_BARE = re.compile(r"(?<![\w.,/-])\d[\d,]*(?:\.\d+)?(?![\w/-])")


def amounts_in(text: str) -> set[int]:
    """Every amount printed with cents in ``text`` ($385.00, 1,250.00), in cents."""
    return {int(m.group(1).replace(",", "")) * 100 + int(m.group(2)) for m in _AMOUNT.finditer(text)}


def cents_of(value: object) -> int | None:
    """An amount as cents: from a printed amount ("$385.00", "$2,100", "50") or a number of dollars (385,
    385.5); None for anything that is not exactly one amount (a negative, a fraction of a cent)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        cents = Decimal(str(value)) * 100
        ok = cents.is_finite() and cents >= 0 and cents == cents.to_integral_value()
        return int(cents) if ok else None
    if not isinstance(value, str):
        return None
    alone = _ALONE.fullmatch(value.strip())
    if alone is not None:
        return int(alone.group(1).replace(",", "")) * 100 + int((alone.group(2) or "0").ljust(2, "0"))
    found = amounts_in(value)
    return next(iter(found)) if len(found) == 1 else None


def money(cents: int) -> str:
    """Cents as the worksheet prints them: $1,250.00."""
    return f"${cents // 100:,}.{cents % 100:02d}"


def _in_words(phrase: str) -> int | None:
    total, now = 0, 0
    for w in re.split(r"[\s-]+", phrase.lower()):
        if w in _WORD_NUMBERS:
            now += _WORD_NUMBERS[w]
        elif w == "hundred":
            now *= 100
        elif w in _SCALES:
            total, now = total + now * _SCALES[w], 0
        elif w != "and":
            return None
    return (total + now) * 100


def cents(text: str) -> set[int]:
    """Every amount the text gives, in cents: with cents, $ optional (``_AMOUNT``), a whole dollar amount with
    its $, and an amount written in words ("one hundred thousand dollars")."""
    out = amounts_in(text)
    out |= {int(m.group(1).replace(",", "")) * 100 for m in re.finditer(r"\$\s?(\d[\d,]*)(?![\d.,]*\d)", text)}
    return out | {c for m in _IN_WORDS.finditer(text) if (c := _in_words(m.group(1))) is not None}


def total_wrong(total: object, parts: object, text: str | None) -> str:
    """What code cannot vouch for in a total of money: its parts do not come to it, or ``text``, the words of the document
    it is in (None: not a file code reads), does not print it so; "" when both hold. An amount with a minus or in brackets
    is below zero."""
    said, worked = _signed(total), [_signed(p) for p in parts] if isinstance(parts, list) else []
    if said is None or not worked or None in worked:
        return "code cannot read the total and each of its parts as one amount"
    if (come := sum(p for p in worked if p is not None)) != said:
        return f"its parts come to {'-' if come < 0 else ''}${abs(come) / 100:,.2f}"
    whole = {m.group(0).replace(",", "") for m in _BARE.finditer(text or "")}
    printed = text is None or abs(said) in cents(text) or said % 100 == 0 and str(abs(said) // 100) in whole
    return "" if printed else "code does not find it printed there"


def _signed(part: object) -> int | None:
    if not isinstance(part, str):
        return cents_of(part)
    bare = part.strip().strip("()").lstrip("-\u2013\u2212 ")
    amount = cents_of(bare)
    return amount if amount is None or part.strip()[:1] not in tuple("(-\u2013\u2212") else -amount
