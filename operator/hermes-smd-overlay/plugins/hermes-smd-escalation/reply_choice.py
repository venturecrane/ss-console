"""A choice of numbered lines made in words: "the first one", "both", "none yet".

THE RULE. A choice is read only when EVERY clause of the reply is nothing but the
choice, a short list of choosing words, or a courtesy. There is no list of words that
spoil a choice: "the first one is wrong" and "give me one day" hold a word that is not
a choosing word, so nothing in them is a choice and the reply reads as it did before.
A count that could be an item ("one is done", "just two") is not read either. Reading a
choice where there is none can close a task; not reading one costs a question.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass

_COUNTS = {
    word: at
    for at, word in enumerate("one two three four five six seven eight nine ten".split(), start=1)
}
_ORDINALS = {
    word: at
    for at, word in enumerate(
        "first second third fourth fifth sixth seventh eighth ninth tenth".split(), start=1
    )
} | {f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n, 'th') }": n for n in range(1, 11)}
_ITEM = frozenset({"number", "numbers", "line", "lines", "item", "items"})
_AGREE = frozenset({"yes", "yeah", "yep", "ok", "okay", "sure", "please"})
_ALL = frozenset({"all", "everything"})
_BUT = frozenset({"but", "except"})
#: Saying a line is in hand, not that it is finished.
_IN_HAND = frozenset({"got", "have", "i've", "on", "fine", "good"})
_LEAVE = frozenset(
    {"not", "don't", "dont", "isn't", "aren't", "haven't", "leave", "keep", "skip", "hold", "yet"}
)
#: The whole vocabulary a choice may be made with.
_CHOOSING = (
    _ITEM
    | _AGREE
    | _ALL
    | _BUT
    | _IN_HAND
    | _LEAVE
    | frozenset(
        "the and plus also just only both of them those these that it i one ones is are as alone "
        "to with do go close approve approved closed done finished complete completed handled "
        "resolved".split()
    )
)
#: "Just 1 and 3 to do", "1 as is": the lines that are NOT finished.
_UNDONE = re.compile(r"\bto (?:do|go|close)\b|\bas (?:is|are)\b")
_THING = r"(?:them|it|those|these|(?:the )?(?:lines|items|rest)|(?:them |it )?all|everything|both)"
_NONE = re.compile(
    rf"(?:no|nope|none|neither|nothing)(?: of {_THING})?(?: (?:is|are))?"
    r"(?: (?:done|finished|closed|complete|ready))?"
    r"(?: (?:yet|now|right now|so far|for now|at the moment|either|thanks|thank you))*"
    r"|not (?:done )?(?:yet|now|right now)"
    rf"|(?:please )?(?:leave|keep) {_THING}(?: (?:as (?:it|they) (?:is|are)|as is|alone|open|for now))*"
)
_COURTESY = re.compile(
    r"(?:thanks|thank you|many thanks|sorry|great|perfect)(?: (?:so much|very much|again))?"
    r"(?P<whom>(?: [a-z]+)?)"
    r"|(?:hi|hello|hey|good morning|good afternoon|good evening)(?P<name>(?: [a-z]+){0,2})"
)
_AGREES = re.compile(r"(?:(?:yes|yeah|yep|ok|okay|sure|please|sounds good)(?: |$))+")
_CLAUSE = re.compile(r"((?:[,;!?\n]|\.(?!\d))+)")
_TOKEN = re.compile(r"[a-z0-9']+|[^\sa-z0-9'#:]")
_DIGITS = re.compile(r"[1-9]\d{0,2}")


@dataclass(frozen=True)
class Choice:
    """``words`` with every choice written as digits. ``plain``: the whole reply is a
    choice of lines (and does not say they are only in hand). ``none``: the whole
    reply says none of them."""

    words: str
    plain: bool = False
    none: bool = False


def _bare_count(tokens: list[str]) -> bool:
    """ "One and three": the clause is counts and nothing else, so they are the lines."""
    return all(t in _COUNTS or t in _AGREE or t in _ITEM or t == "and" for t in tokens)


def _span(which: str, count: int, valid: list[int]) -> list[int] | None:
    if which == "first":
        return list(range(1, count + 1))
    return valid[-count:] if 0 < count <= len(valid) else None


def _pick(tokens: list[str], at: int, valid: list[int]) -> tuple[list[int], int] | None:
    """The lines chosen at ``tokens[at]`` and how many tokens said so."""
    token = tokens[at]
    follows = tokens[at + 1] if at + 1 < len(tokens) else ""
    if token in ("first", "last"):
        count = _COUNTS.get(follows) or (int(follows) if _DIGITS.fullmatch(follows) else 0)
        lines = _span(token, count or 1, valid)
        return (lines, 2 if count else 1) if lines else None
    return ([_ORDINALS[token]], 1) if token in _ORDINALS else None


def _ordinal_fits(tokens: list[str], at: int, earlier: bool, alone: bool) -> bool:
    """An ordinal that names a line, not "first" meaning "before anything else"."""
    before = tokens[at - 1] if at else ""
    after = tokens[at + 1] if at + 1 < len(tokens) else ""
    written = not tokens[at][0].isdigit()  # "2nd one" may be a street or a floor
    return before == "the" or (written and (after in {"one", "ones", *_ITEM} or earlier or alone))


def _read_clause(
    text: str, valid: list[int], earlier: bool, only: bool
) -> tuple[str, bool, bool] | None:
    """``(clause in digits, it names lines, an ordinal named one)``; None when the clause
    holds anything but a choice and choosing words."""
    tokens = _TOKEN.findall(text)
    counted, ordinal = _bare_count(tokens), earlier
    named = [t for t in tokens if t in _ORDINALS or t == "last"]
    alone = all(t in _ORDINALS or t in _AGREE or t == "and" for t in tokens) and (
        only or len(named) > 1
    )
    out: list[str] = []
    picks: list[int] = []
    at = 0
    while at < len(tokens):
        token, before = tokens[at], tokens[at - 1] if at else ""
        lines, took = [], 1
        if token in _ORDINALS or token == "last":
            found = _pick(tokens, at, valid)
            if found is None or not _ordinal_fits(tokens, at, ordinal, alone):
                return None
            (lines, took), ordinal = found, True
        elif _DIGITS.fullmatch(token):
            lines = [int(token)]
        elif token in _COUNTS and (counted or before in _ITEM):
            lines = [_COUNTS[token]]
        elif token in _COUNTS and before not in {"the", "that", *_ORDINALS, "last"}:
            return None
        elif token not in _CHOOSING:
            return None
        picks += lines
        out.append(" and ".join(map(str, lines)) if lines else token)
        at += took
    return _settled(out, picks, valid, ordinal)


def _settled(
    out: list[str], picks: list[int], valid: list[int], ordinal: bool
) -> tuple[str, bool, bool] | None:
    """ "Both" and "all" beside what else the clause chose."""
    every = bool(_ALL & set(out))
    if every and picks and not _BUT & set(out):
        return None
    if "both" in out:
        if every or _LEAVE & set(out) or _BUT & set(out):
            return None
        if len(picks) != 2:
            if picks or len(valid) != 2:
                return None
            picks = valid
            out[out.index("both")] = f"{valid[0]} and {valid[1]}"
    return " ".join(out), bool(picks) or every, ordinal


def _signature_cut(text: str, sender: str) -> str:
    """``text`` above a line that is only the sender's own name, when nothing under it
    reads as more of the answer."""
    local = re.sub(r"[^a-z]", "", sender.split("@")[0].lower())
    lines = text.split("\n")
    for at in range(1, len(lines)):
        words = lines[at].strip(" ,.-").split()
        if not (1 <= len(words) <= 3 and all(w[0].isupper() for w in words)):
            continue
        if not any(len(w) > 2 and w.lower() in local for w in words):
            continue
        below = [ln.strip() for ln in lines[at + 1 :] if ln.strip()]
        said = set(_TOKEN.findall(" ".join(below).lower())) & (_LEAVE | _BUT | {"no", "wait"})
        if not said and not any(ln[0].islower() for ln in below):
            return "\n".join(lines[:at])
    return text


def _courtesy(clause: str) -> bool:
    found = _COURTESY.fullmatch(clause)
    if found is None:
        return False
    named = (found.group("whom") or found.group("name") or "").split()
    return not set(named) & (_CHOOSING | {"no", "wait", *_COUNTS, *_ORDINALS})


def read_choice(text: str, valid: Collection[int] = (), sender: str = "") -> Choice:
    """The reader's own words (signature cut where it is known), lower-cased, with a
    choice made in words written as digits. ``valid`` is the numbers the list carries,
    which "both" and "the last one" need."""
    text = _signature_cut(text.replace("\u2019", "'").replace("\u2018", "'"), sender)
    words = text.lower()
    lines = sorted(valid)
    parts = _CLAUSE.split(words)
    clauses = [" ".join(p.split()) for p in parts[::2]]
    said = [c for c in clauses if c and not _courtesy(c)]
    if said and all(_NONE.fullmatch(c) for c in said):
        return Choice(words, none="?" not in words)
    content = [c for c in said if not _AGREES.fullmatch(c)]
    earlier = chose = False
    for at, clause in enumerate(clauses):
        if clause not in content:
            continue
        read = _read_clause(clause, lines, earlier, len(content) == 1)
        if read is None:
            return Choice(words)
        digits, names, earlier = read
        parts[2 * at] = f" {digits} "  # apart from its period: "1. 2 is done", never "1.2"
        chose = chose or names
    in_hand = _IN_HAND & set(_TOKEN.findall(words))
    return Choice("".join(parts), plain=chose and not in_hand and not _UNDONE.search(words))


__all__ = ["Choice", "read_choice"]
