"""What a reader's own words say about each numbered line (pure).

Split from ``reply_items.py``, which resolves the reading to a digest;
``casework_reply.py`` resolves the same reading to a casework list. A choice made
in words ("the first one", "both", "none yet") is :mod:`.reply_choice`'s.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from typing import Any

from .reply_choice import read_choice

# A number is a standalone 1..999 token. Digits joined to other digits by
# - . / : are a phone number, a date, a time or a decimal, never an item.
_NUMBER = re.compile(r"(?<![\w])(?<!\d[-./:])([1-9]\d{0,2})(?![\w])(?![-./:]\d)")
_ALL = re.compile(r"\b(all(?:\s+of\s+them)?|every\s+one|everything)\b")
# Words that put the numbers after them on HOLD, until an approving word or
# the end of the clause: "got 1, not 2", "leave 2 and 3", "still working on 3",
# "all except 3", "all but 2". A hold is never an approval, so on the deadline
# digest path a held number is simply not acked.
_HOLD_WORDS = frozenset(
    {
        "not",
        "no",
        "neither",
        "nor",
        "except",
        "excluding",
        "but",
        "without",
        "still",
        "yet",
        "leave",
        "keep",
        "skip",
        "hold",
        "wait",
        "haven't",
        "havent",
        "never",
        "aren't",
        "hasn't",
        "hasnt",
        "didn't",
        "didnt",
        "don't",
        "dont",
        "isn't",
        "isnt",
        "can't",
        "cant",
        "cannot",
        "won't",
        "wont",
        "waiting",
        "pending",
    }
)
# The hold words that make "yes" mean "yes to all but these": "yes except 3".
_EXCEPT_WORDS = frozenset({"except", "excluding", "but", "without"})
# A hold word right before an approving one is about it: "don't close 1".
_NEGATIONS = _HOLD_WORDS - _EXCEPT_WORDS
# Words that turn a hold off again inside one clause: "leave 2 yes on 3".
_APPROVE_WORDS = frozenset(
    {
        "yes",
        "yeah",
        "yep",
        "ok",
        "okay",
        "approve",
        "approved",
        "go",
        "do",
        "got",
        "done",
        "fine",
        "sure",
        "close",
        "agreed",
        "confirm",
        "confirmed",
        "please",
    }
)
_YES_WORDS = frozenset({"yes", "yeah", "yep", "ok", "okay", "approve", "approved", "sure"})
# A person saying a task is FINISHED, as opposed to acknowledging the reminder
# ("got it", a bare number) or approving a proposal ("yes"). On a deadline
# digest a completion closes the task in Smokeball; everything else only quiets
# it. Closed set, exact words; "closing" and "closer" are not in it.
_COMPLETE_WORDS = frozenset(
    {"done", "finished", "complete", "completed", "close", "closed", "handled", "resolved"}
)
# Phrases that mean handled, folded to one word before tokenizing.
_COMPLETE_PHRASES = (("taken care of", "handled"), ("took care of", "handled"))
# A completion word next to one of these is a promise or a plan, not a
# completion: "will get 1 done today", "I'll close 1 after the FSC". The
# contraction is checked by suffix ("i'll", "we'll").
_FUTURE_WORDS = frozenset(
    {
        "will",
        "going",
        "gonna",
        "tomorrow",
        "later",
        "soon",
        "once",
        "after",
        "when",
        "before",
        "plan",
        "planning",
        "next",
        "today",
    }
)
# A reply that says yes and names nothing ("yes", "yes please", "sounds good").
_BARE_YES = re.compile(
    r"^\s*(?:yes|yeah|yep|ok|okay|sure|sounds good|go ahead|please do|do it|approved?)"
    r"(?:[\s,]+(?:please|thanks|thank you|go ahead|do it|sounds good))*[\s.!]*$"
)
# A greeting, a thank-you or a closing is not "all of them": "Hi all",
# "thanks all", "that's all", "1 is all I have".
_ALL_GREETERS = frozenset(
    {
        "hi",
        "hey",
        "hello",
        "thanks",
        "thank",
        "you",
        "morning",
        "afternoon",
        "evening",
        "at",
        "that's",
        "thats",
        "is",
        "was",
    }
)
# Where the reader's words end: the standard signature delimiter, a phone
# client's footer, or a line that is only a sign-off. A signature's phone
# number or suite number must never read as an item.
_SIGNOFF = re.compile(
    r"^\s*(?:--\s*|sent from my\b.*|(?:thanks|thank you|best|regards|best regards|"
    r"kind regards|cheers|sincerely|warmly|respectfully|talk soon)[\s,.!]*)$",
    re.IGNORECASE,
)
# A clause ends at punctuation, but a period inside a number ("1.5") does not.
_CLAUSE = re.compile(r"(?:[,;!?\n]|\.(?!\d))+")
# A clause that ASKS rather than answers: "Who is handling 3?", "Can you move 2
# to Monday?". A number in it is the subject of a question or a request for a
# different act, never a yes. Read as a question when the clause ends in "?",
# opens with an interrogative, carries a verb asking for some other change, or
# says "can/could/would/will you".
_INTERROGATIVES = frozenset(
    {"who", "whom", "whose", "what", "when", "where", "why", "how", "which", "is", "are", "was"}
)
_REQUEST_VERBS = frozenset(
    {
        "move",
        "reschedule",
        "postpone",
        "delay",
        "push",
        "shift",
        "change",
        "reassign",
        "assign",
        "switch",
        "swap",
        "extend",
        "update",
    }
)
_ASKING_AUX = frozenset({"can", "could", "would", "will"})
_WORD = re.compile(r"[a-z']+|\d+")
# A list's own item line, quoted or not: the digest's ("1. matter 2026-PI-101,
# ...") and the casework list's ("1. 2026-PI-104: ...").
_DIGEST_ITEM_LINE = re.compile(r"^[\s>]*\d{1,3}\.\s+(?:matter\b|\d{4}-)", re.MULTILINE)


def _own_words(text: str) -> str:
    """The reply above its signature."""
    kept: list[str] = []
    for line in text.replace("\r\n", "\n").split("\n"):
        if _SIGNOFF.match(line):
            break
        kept.append(line)
    return "\n".join(kept)


def _no_verdicts() -> dict[str, Any]:
    return {
        "asked": set(),
        "approve": set(),
        "hold": set(),
        "doubted": set(),
        "all": False,
        "conflict": False,
        "bare_yes": False,
        "complete": set(),
        "uncertain": set(),
        "all_complete": False,
        "bare_complete": False,
        "none": False,
    }


def _asking(clause: str, ends_in_question: bool) -> bool:
    """Whether one clause is a question or a request for some other act."""
    tokens = _WORD.findall(clause)
    if not tokens:
        return False
    if ends_in_question or tokens[0] in _INTERROGATIVES:
        return True
    if any(t in _REQUEST_VERBS for t in tokens):
        return True
    return any(a in _ASKING_AUX and b == "you" for a, b in zip(tokens, tokens[1:], strict=False))


def _selects_all(text: str) -> bool:
    """Whether ``text`` says "all" as a selector, not a greeting or a closing."""
    for match in _ALL.finditer(text):
        before = _WORD.findall(text[: match.start()])[-1:]
        if before and before[0] in _ALL_GREETERS | _HOLD_WORDS:
            continue
        return True
    return False


def _asked_about(words: str) -> set[int]:
    """The numbers a reply asks ABOUT, with 0 standing in for "all of them".

    Empty when no clause that names a number (or "all") is a question or a
    request. Non-empty means the reply is not an answer the caller may act on.
    """
    asked: set[int] = set()
    parts = re.split(f"({_CLAUSE.pattern})", words)
    for index in range(0, len(parts), 2):
        clause = parts[index]
        separator = parts[index + 1] if index + 1 < len(parts) else ""
        numbers = {int(m.group(1)) for m in _NUMBER.finditer(clause)}
        selects_all = _selects_all(clause)
        if not (numbers or selects_all):
            continue
        if _asking(clause, "?" in separator):
            asked |= numbers or {0}
    return asked


def _future(token: str) -> bool:
    return token in _FUTURE_WORDS or token.endswith("'ll")


def _completion(clause: str, numbers: set[int]) -> tuple[set[int], set[int], bool]:
    """What one clause says about finishing: ``(complete, uncertain, said_done)``.

    Clause-level and conservative. A clause with a completion word and no
    hold or future word marks every number in it complete ("done with 1 and
    3", "1 is done"). A clause with a completion word AND a hold or future
    word marks its numbers uncertain ("not done with 1", "2 not yet", "I'll
    close 1 after the FSC"): neither closed nor quieted, asked about instead.
    ``said_done`` is True when the clause carried a completion word at all,
    so a bare "done" or "all done" can be told from "got it"."""
    tokens = [m.group(0) for m in _WORD.finditer(clause)]
    said_done = any(t in _COMPLETE_WORDS for t in tokens)
    if not said_done:
        return set(), set(), False
    guarded = any(t in _HOLD_WORDS or _future(t) for t in tokens)
    return (set(), numbers, True) if guarded else (numbers, set(), True)


def _clause_verdicts(clause: str) -> tuple[set[int], set[int], set[int], set[str]]:
    """``(approve, hold, doubted, words)`` of one clause: each number under the word before
    it, and the approved ones another word of the clause says not to act on."""
    approve: set[int] = set()
    hold: set[int] = set()
    numbers = {match.start(1) for match in _NUMBER.finditer(clause)}
    tokens = [(m.group(0), m.start()) for m in _WORD.finditer(clause)]
    doubted: set[int] = set()
    holding = held = negated = False
    before = ""
    for token, start in tokens:
        if token.isdigit():
            if start in numbers:
                (hold if holding else approve).add(int(token))
                held = held or holding or negated
                if negated and not holding:
                    doubted.add(int(token))
        elif token in _HOLD_WORDS:
            holding = True
        elif token in _APPROVE_WORDS:
            holding, negated = False, before in _NEGATIONS
        before = token
    said = {token for token, _ in tokens}
    if approve and not held and said & _HOLD_WORDS and tokens[0][0] not in _HOLD_WORDS:
        # The hold comes after the numbers and has none of its own: "1 not yet".
        doubted |= approve
    after = tokens and tokens[0][0].isdigit() and before in _YES_WORDS | _HOLD_WORDS
    if (len(approve | hold) > 1 and after and said & _YES_WORDS and said & _HOLD_WORDS) or (
        said & {"none", "nothing"} and said & _EXCEPT_WORDS
    ):
        # "1 no 2 yes", "none but 2": a word that follows its number, or a hold on all but one. Ask.
        return approve | hold, approve | hold, doubted, said
    return approve, hold, doubted, said


def parse_reply_verdicts(
    text: object,
    *,
    valid: Collection[int] = (),
    sender: str = "",
    asked_done: bool = False,
) -> dict[str, Any]:
    """The reader's verdict per number, over their OWN words above any signature.

    A hold word ("leave", "not", "except", "still"...) holds every number after it in
    its clause until an approving word; every other number approves. "All" selects every line and the
    holds come off. ``doubted`` numbers are approved by position and denied by the words
    ("don't close 1", "2 not done"): a caller that acts on ``approve`` leaves them. A number both approved and held is a CONFLICT: the caller asks.
    ``bare_yes`` says yes and names nothing, which only a one-line list can resolve.
    ``none`` is the whole reply saying none of them: nothing changes, nothing is asked.

    ``valid`` (the list's numbers) and ``sender`` serve a choice made in words
    (:mod:`.reply_choice`). ``asked_done`` says the reply answers "I couldn't tell which of
    the numbered lines are done", so a reply that is nothing but a choice names finished lines.

    A reply that ASKS about a number ("Who is handling 3?") reads as nothing, with the
    asked numbers under ``asked``. So does one holding a line shaped like the list's own
    (the quoted list leaked in): asking costs one email, acting on it acts on things
    nobody chose."""
    if not isinstance(text, str) or not text.strip():
        return _no_verdicts()
    choice = read_choice(_own_words(text), valid, sender)
    words = choice.words
    for phrase, word in _COMPLETE_PHRASES:
        words = words.replace(phrase, word)
    if _DIGEST_ITEM_LINE.search(words):
        return _no_verdicts()
    if choice.none:
        return {**_no_verdicts(), "none": True}
    asked = _asked_about(words)
    if asked:
        return {**_no_verdicts(), "asked": asked}
    found = _read(words)
    if asked_done and choice.plain:
        found["complete"] = found["approve"] - found["hold"] - found["doubted"] - found["uncertain"]
        found["all_complete"] = found["all"]
    return found


def _read(words: str) -> dict[str, Any]:
    """The verdicts of an answer that asks nothing (:func:`parse_reply_verdicts`)."""
    found = _no_verdicts()
    said: set[str] = set()
    clean_done = limited = False
    for clause in _CLAUSE.split(words):
        approve, hold, doubted, tokens = _clause_verdicts(clause)
        found["doubted"] |= doubted
        found["approve"] |= approve
        found["hold"] |= hold
        said |= tokens
        # "All not done", "all but the memo": some limit no number states, so not all.
        limited = limited or bool(tokens & _HOLD_WORDS and not hold and _selects_all(clause))
        done_here, unsure_here, done = _completion(clause, approve | hold)
        found["complete"] |= done_here
        found["uncertain"] |= unsure_here
        # "I haven't done it" names nothing and finishes nothing.
        clean_done = clean_done or (
            done and not any(t in _HOLD_WORDS or _future(t) for t in tokens)
        )
    # "yes except 3": yes to every line but the named exception.
    but = said & _EXCEPT_WORDS and said & _YES_WORDS and found["hold"] and not found["approve"]
    found["all"] = _selects_all(words) and not limited or bool(but)
    named = found["all"] or found["approve"] or found["hold"]
    found["conflict"] = bool(found["approve"] & found["hold"])
    found["bare_yes"] = not named and bool(_BARE_YES.match(words))
    # Complete in one clause and uncertain in another: two things were said, so ask.
    found["complete"] -= found["uncertain"]
    # "all done": every line is finished.
    found["all_complete"] = found["all"] and clean_done
    # "done", "all handled, thanks": something is finished and nothing is named.
    found["bare_complete"] = clean_done and not (named or found["uncertain"])
    return found


def parse_reply_items(text: object) -> dict[str, Any]:
    """The item numbers a reader's reply confirms: ``{"all": bool, "numbers": [...]}``.

    A wrapper over :func:`parse_reply_verdicts`: the approved numbers minus the
    held ones, or "all" with the held numbers under ``"except"`` ("all except
    2" is ``{"all": True, "numbers": [], "except": [2]}``; the key is present
    only when something was held). A conflicting reply reads as nothing."""
    return selection(parse_reply_verdicts(text))


def selection(verdicts: dict[str, Any]) -> dict[str, Any]:
    """:func:`parse_reply_items` of verdicts already read."""
    if verdicts["conflict"]:
        return {"all": False, "numbers": []}
    if verdicts["all"]:
        result: dict[str, Any] = {"all": True, "numbers": []}
        if verdicts["hold"]:
            result["except"] = sorted(verdicts["hold"])
        return result
    return {
        "all": False,
        "numbers": sorted(verdicts["approve"] - verdicts["hold"] - verdicts["doubted"]),
    }


__all__ = ["parse_reply_items", "parse_reply_verdicts", "selection"]
