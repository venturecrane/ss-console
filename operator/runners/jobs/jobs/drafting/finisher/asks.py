"""The request's asks, fixed by code before the agent reads anything, and the
check that every one is answered.

WHY (2026-11-30). The redo census of the drafting lane's later rounds found the
top real failure was an ask the earlier round missed (9 of 20), and never a
wrong fact (0). So the finisher's edits answer the request ask by ask.

WHY CODE OWNS THE LIST (2026-12-04). Until now the agent chose which email
lines were asks and could declare one "needs no change". A declared ask that
named no response number was never questioned, so "Fix the date in No. 3. Also
correct the verification date to December 1." with only No. 3 done could reach
the reader (second review of #4351). The agent no longer chooses or declares.

THE LIST (:func:`classify`, then :func:`verified`), fixed at pull time and
frozen beside the base (``finish.inputs``):

* one small call on the firm's review model for the whole email, its own
  lines numbered (:func:`own_lines`), returning the asks ``{line, span,
  numbers_named, keep}``; a call that fails or does not parse is
  ``ask_unread``;
* each span is verbatim in its line and placed once among the own text's
  words (:func:`_places`); two spans never share a word; else ``ask_unread``;
* every response-number mention in the own text (``revise.numbers.mentions``)
  sits inside a span (``instructions.uncovered``), else ``ask_unread``: a span
  holding a mention is an ask whatever the model said of its line;
* each ask's numbers are the mentions inside its span at the one place
  ``_places`` found it, read by code (the model's ``numbers_named`` is
  recorded, never trusted), so a series ("Nos. 4-7", "12.*") expands exactly
  as ``lane._named`` expands it;
* each span is cut into CLAUSES (:func:`_clauses`: at a sentence end, ";"
  and "and" between clauses, never inside a number mention such as "Nos. 4
  and 7"), and a clause is finishable only on POSITIVE evidence that it is
  one simple ask on the responses (:func:`_simple`); anything else holds
  before the session. A false hold costs SMD a hand finish; a false pass
  files a partial draft. The checks read curly quotes and apostrophes as
  straight ones. A clause passes only when it has, in this order: no
  negation or approval word (:data:`_KEEP`: not, n't, never, no need, fine,
  as written, stays, alone, without changing, leave, keep, unchanged, as
  is; ``ask_keep``, whatever the model said); no reference word
  (:data:`_REFERENCE`: match, same as, consistent with, refer, like, per,
  see, as in; ``ask_reference``); no word
  naming a document part outside the responses (:data:`_OUTSIDE`: caption,
  verification, signature, proof of service, title, heading, footer,
  header, exhibit, date of service, cover, attorney block, page number;
  ``ask_outside_responses``); no joining word left in it (:data:`_JOIN`: &,
  +, plus, then, along with, as well as, too, also, a dash before "and";
  ``ask_compound``); exactly one response-number group as
  ``numbers.mentions`` reads one ("No. 3", "Nos. 4 and 7", "Nos. 4-7"):
  none is ``ask_names_no_response``, two are ``ask_compound``; and at most
  one instruction verb (:data:`_VERB`, a closed list; a verb after "to", as
  in "change No. 6 to say", is the first verb's object, not a second ask;
  two are ``ask_compound``);
* each ask has exactly one ending: it names response numbers, and each must
  change (``lane.py``: ``ask_partly_done``); it names none, and the job is
  held before the session (``ask_names_no_response``); it says to leave
  something as it is, held before the session (``ask_keep``); no asks at all
  is ``ask_unread``.

At finish (:func:`coverage`): every row names a frozen ask (``ask_missing`` /
``ask_unknown``) and every frozen ask has a row (``ask_uncovered``). The
RESIDUE (:func:`residue`) is every run of the own text's words no span covers;
the hold-only reader (``reader.py``) reads it.

This reader only holds; any change that lets a clause pass needs a new design review.
Common shapes it holds, which go to SMD by hand: an abbreviation with a
period ("Dr. Lee", "Acme Inc.": the period cuts the sentence, and the rest
names no response), and quoted new text that holds a joining word, a verb
or a reference word ('to say "Plaintiff will update this response."').

WHAT IS STILL TRUSTED TO A MODEL. Two things, both the reader's judgment,
neither proven impossible to miss:

* a two-part ask inside one clause that has one verb and one number group
  and no joining word code reads, the parts set off by commas or left
  implicit: "Fix No. 3: date should be Dec 1, amount $500.", "Fix No. 3 so
  the date is right, the amount is right.", "Fix both dates in No. 3.". Code
  sees one simple ask; only the reader's ``met`` judges whether every part
  of it was done;
* the residue: words the classifier returns as no ask at all, which only the
  reader's residue read can refuse.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from ..revise import instructions as ins_mod, numbers as num
from ..verify.items import parse_json
from .edits import Reason

#: Where the quoted history of a reply starts: nothing below it is this email's
#: (until a later email's attributed line, ``_ADDED``).
_HISTORY = re.compile(
    r"^\s*(?:>|on .{3,200} wrote:\s*$|from:\s|sent:\s|-{2,}\s*original message|_{5,}|sent from my )",
    re.I,
)
#: "On <date>, <name>" whose "wrote:" wraps onto the next line.
_ON = re.compile(r"^\s*on\s.{3,200}$", re.I)
_WROTE = re.compile(r"^.{0,200}\bwrote:\s*$", re.I)
#: The attributed line ``request_additions.attributed`` puts above a later
#: email's words: ours, not the attorney's, so never part of the own text.
_ADDED = re.compile(r"^\s*Added by .{1,200} in the same email thread:\s*$")
_WORD = re.compile(r"\w+")
MAX_ASKS = 60
STAGE = "finisher-asks"
MAX_TOKENS = 4000
MAX_LINES = 80
#: Words that say to leave part of the document as it is: an ask holding one
#: is ``ask_keep`` whatever the classifier said (a false hold is a hand finish).
#: Any negation or approval word is read as one, outside quoted text.
_KEEP = re.compile(
    r"n't\b|\b(?:not|dont|never|no\s+need|no\s+changes?|fine|good\s+as|as\s+written|stays?|alone|"
    r"without\s+chang\w*|leave|leaving|left\s+as|as\s+(?:it\s+)?is|keep|keeping|unchanged)\b",
    re.I,
)
#: Curly quotes and apostrophes read as straight ones by the hold checks only
#: (one character for one): it can only make more clauses hold.
_STRAIGHT = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})
#: Where one ask's span is cut into clauses: a sentence end, ";", and "and"
#: between clauses (never inside a number mention, ``_clauses``).
_CUT = re.compile(r"(?<=[.!?])\s+|;\s*|,?\s+and\s+", re.I)
#: A clause naming another part as the model for the change.
_REFERENCE = re.compile(r"\b(?:match\w*|same\s+as|consistent\s+with|refer\w*|like|per|see|as\s+in)\b", re.I)
#: A document part outside the responses.
_OUTSIDE = re.compile(
    r"\b(?:captions?|verifications?|signatures?|proofs?\s+of\s+service|titles?|headings?|footers?|headers?|"
    r"exhibits?|dates?\s+of\s+service|cover|attorney\s+block|page\s+numbers?)\b",
    re.I,
)
#: A joining word ``_CUT`` leaves inside a clause.
_JOIN = re.compile(r"[&+]|\b(?:plus|then|along\s+with|as\s+well\s+as|too|also)\b|[\u2013\u2014]\s*and\b", re.I)
#: The closed list of instruction verbs (with their -s / -d / -ed / -ing forms).
_VERB = re.compile(
    r"(?<!\bto\s)\b(?:fix|change|update|add|delete|remove|correct|revise|replace|insert|strike|amend|say|"
    r"state|include|make|reword|shorten|expand)(?:s|es|d|ed|ing)?\b",
    re.I,
)
COMPOUND, OUTSIDE, REFERENCE = "ask_compound", "ask_outside_responses", "ask_reference"

UNREAD, NO_RESPONSE, KEEP = "ask_unread", "ask_names_no_response", "ask_keep"

SYSTEM = (
    "You read an attorney's email asking for changes to a filed set of discovery responses. Its lines are "
    "numbered [1], [2], ... List each request in the email for a change to the document, or to leave part of "
    "it as it is. For each, line is the number of the line it stands in, and span is the words of that line "
    "that make the request, copied exactly, character for character, from that line only (never reworded, "
    "never joined with another line); two spans never share a word. numbers_named lists the response or "
    "request numbers the span names, as written. keep is true only when the span says to leave something "
    "unchanged. Greetings, thanks, signatures and context are not requests: return no span for them. Return "
    'ONLY JSON: {"asks": [{"line": <n>, "span": "<exact words of that line>", "numbers_named": ["<number>"], '
    '"keep": true|false}]}; {"asks": []} when the email asks for nothing.'
)


class Hold(Exception):
    """An ask list code will not hand to the agent: the job is held at pull."""

    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code, self.why = code, why


def strip_history(text: str) -> list[str]:
    """The email's lines with every quoted history cut ("> " lines, and from
    an "On ... wrote:" or forwarded header to the next later email's
    attributed line, which is kept)."""
    lines = str(text or "").replace("\r\n", "\n").split("\n")
    out: list[str] = []
    skipping = False
    for i, line in enumerate(lines):
        if _ADDED.match(line):
            skipping = False
            out.append(line)
            continue
        if skipping:
            continue
        wrapped = _ON.match(line) and i + 1 < len(lines) and _WROTE.match(lines[i + 1])
        if _HISTORY.match(line) or wrapped:
            skipping = True
            continue
        out.append(line)
    return out


def own_lines(request_text: str) -> list[str]:
    """The email's own lines that hold a word, in order: history cut, the
    attributed lines dropped, nothing else (a signature, a P.S., a greeting
    all stay; the classifier reads each)."""
    return [x.strip() for x in strip_history(request_text) if not _ADDED.match(x) and _WORD.search(x)]


def own_text(request_text: str) -> str:
    """The request's own words, quoted history cut: where a new fact may be
    found (``facts.py``), and what the frozen asks are tied to."""
    return "\n".join(own_lines(request_text))


@dataclass(frozen=True)
class Ask:
    """One frozen ask: its number, the attorney's words (``quote``), the own
    line it stands in (1-based) and the response numbers code read in it."""

    i: int
    quote: str
    line: int = 0
    numbers: tuple[str, ...] = field(default=())

    def as_dict(self) -> dict[str, Any]:
        return {"i": self.i, "quote": self.quote, "line": self.line, "numbers": list(self.numbers)}


def thawed(raw: Any) -> list[Ask]:
    """The frozen list as ``as_dict`` wrote it; [] for anything else."""
    out = []
    for a in raw if isinstance(raw, list) else []:
        if isinstance(a, dict) and isinstance(a.get("i"), int) and isinstance(a.get("quote"), str):
            nums = tuple(str(n) for n in a.get("numbers") or [])
            out.append(Ask(a["i"], a["quote"], int(a.get("line") or 0), nums))
    return out


# ---- the classifier: one call for the whole email ------------------------------------------
def _user(own: list[str]) -> str:
    return "THE EMAIL:\n" + "\n".join(f"[{n}] {x}" for n, x in enumerate(own, start=1))


def classify(request: str, ask: Callable[[str, str, str, int], str] | None) -> list[dict[str, Any]]:
    """The classifier's asks, each ``{"line", "span", "numbers_named",
    "keep"}``, from ONE call for the whole email (its cost is one call per
    pull, whatever the email's length). ``Hold(ask_unread)`` when there is no
    model, the call fails or the answer does not parse: never an empty list.
    Code checks each span against the line it names (:func:`verified`)."""
    own = own_lines(request)
    if ask is None:
        raise Hold(UNREAD, "no model to read the email's asks with")
    if not own or len(own) > MAX_LINES:
        raise Hold(UNREAD, f"the email has {len(own)} own lines; 1 to {MAX_LINES} are read")
    try:
        text = ask(STAGE, SYSTEM, _user(own), MAX_TOKENS)
    except Exception as exc:  # noqa: BLE001 - a failed reading holds; it never passes
        raise Hold(UNREAD, f"the email was not read ({type(exc).__name__})") from None
    got = parse_json(text)
    items = got.get("asks") if isinstance(got, dict) else None
    if not isinstance(items, list):
        raise Hold(UNREAD, "the reading did not answer in the expected shape")
    return list(items)


# ---- verified: code's checks on the classifier's list ---------------------------------------
def _tokens(lines: list[str]) -> list[tuple[int, int, int, str]]:
    """(line, start, end, lowercased word) for every word of the own lines."""
    return [(n, m.start(), m.end(), m.group(0).lower()) for n, x in enumerate(lines) for m in _WORD.finditer(x)]


def _places(words: list[str], quote: str) -> list[int]:
    """Where the quote's words start among ``words``, every occurrence."""
    q = [w.lower() for w in _WORD.findall(quote)]
    if not q:
        return []
    return [s for s in range(len(words) - len(q) + 1) if words[s : s + len(q)] == q]


def _item(x: Any, own: list[str]) -> tuple[int, str, bool, list[str]]:
    """(line, span, keep, numbers_named) of one classifier item, or ``Hold``."""
    ok = isinstance(x, dict) and set(x) <= {"line", "span", "numbers_named", "keep"}
    line, span = (x.get("line"), x.get("span")) if isinstance(x, dict) else (None, None)
    if not ok or not isinstance(line, int) or isinstance(line, bool) or not 1 <= line <= len(own):
        raise Hold(UNREAD, f"an ask is not {{span, numbers_named, keep}} on an own line: {str(x)[:120]}")
    named = x.get("numbers_named", [])
    if not isinstance(span, str) or not _WORD.search(span) or not isinstance(x.get("keep"), bool):
        raise Hold(UNREAD, f"line {line}'s ask has no span of words or no keep: {str(x)[:120]}")
    if not isinstance(named, list):
        raise Hold(UNREAD, f"line {line}'s ask has numbers_named that is not a list")
    span = span.strip()
    if span not in own[line - 1]:
        raise Hold(UNREAD, f"line {line}'s ask is not verbatim in that line: {span[:120]!r}")
    return line, span, x["keep"], [str(n) for n in named]


def _range(own: list[str], place: int, span: str) -> tuple[int, int]:
    """The character range in ``"\\n".join(own)`` of the span's words at word
    ``place`` (the one place :func:`_places` found), back over a "#" the first
    word follows ("#22" is one mention starting at the "#")."""
    toks = _tokens(own)
    starts = [sum(len(x) + 1 for x in own[:n]) for n in range(len(own))]
    first, last = toks[place], toks[place + len(_WORD.findall(span)) - 1]
    a, b = starts[first[0]] + first[1], starts[last[0]] + last[2]
    text = "\n".join(own)
    while a and text[a - 1] == "#":
        a -= 1
    return a, b


def _numbers(a: int, b: int, mentions: list[tuple[int, int, tuple[str, ...]]]) -> tuple[str, ...]:
    """The response numbers of every mention inside ``[a, b)``."""
    return tuple(dict.fromkeys(n for s, e, nums in mentions if a <= s and e <= b for n in nums))


def _clauses(text: str, a: int, b: int, mentions: list[tuple[int, int, tuple[str, ...]]]) -> list[tuple[int, int]]:
    """``[a, b)`` cut into clauses at :data:`_CUT`, never at a cut inside a
    number mention ("Nos. 4 and 7", "No. 3"); clauses with no word dropped."""
    out, start = [], a
    for m in _CUT.finditer(text, a, b):
        if any(s <= m.start() < e for s, e, _n in mentions):
            continue
        out.append((start, m.start()))
        start = m.end()
    out.append((start, b))
    return [(x, y) for x, y in out if _WORD.search(text[x:y])]


def _simple(clause: str, mentions: list[tuple[int, int, tuple[str, ...]]]) -> str | None:
    """None when ``clause`` is one simple ask on the responses (module
    docstring), else the hold code of the first check it fails."""
    clause = clause.translate(_STRAIGHT)
    for code, pattern in ((KEEP, _KEEP), (REFERENCE, _REFERENCE), (OUTSIDE, _OUTSIDE), (COMPOUND, _JOIN)):
        if pattern.search(clause):
            return code
    if not mentions:
        return NO_RESPONSE
    if len(mentions) > 1 or len(_VERB.findall(clause)) > 1:
        return COMPOUND
    return None


def verified(raw: Any, own: list[str], known: frozenset[str] = frozenset()) -> list[Ask]:
    """The frozen ask list from the classifier's (or a hand answer key's)
    ``raw``, every check of the module docstring passed; else ``Hold``.
    ``known``: the dotted response numbers the filed document has."""
    if not isinstance(raw, list) or not raw:
        raise Hold(UNREAD, "the email's asks were read as none")
    if len(raw) > MAX_ASKS:
        raise Hold(UNREAD, f"{len(raw)} asks; at most {MAX_ASKS} are finished")
    words = [t[3] for t in _tokens(own)]
    taken: set[int] = set()
    items = []
    for x in raw:
        line, span, keep, named = _item(x, own)
        at = _places(words, span)
        if len(at) != 1:
            raise Hold(UNREAD, f"line {line}'s ask is placed {len(at)} times in the email: {span[:120]!r}")
        mine = set(range(at[0], at[0] + len(_WORD.findall(span))))
        if mine & taken:
            raise Hold(UNREAD, f"line {line}'s ask shares words with another: {span[:120]!r}")
        taken |= mine
        items.append((at[0], line, span, keep, named))
    text = "\n".join(own)
    left = ins_mod.uncovered(text, [s for _p, _l, s, _k, _n in items], known)
    if left:
        raise Hold(UNREAD, "; ".join(left)[:300])
    mentions = num.mentions(text, known=known)
    out = []
    for k, (place, line, span, keep, _named) in enumerate(sorted(items), start=1):
        if keep:
            raise Hold(KEEP, f"the email asks to leave something as it is: {span[:160]!r}")
        a, b = _range(own, place, span)
        for x, y in _clauses(text, a, b, mentions):
            code = _simple(text[x:y], [m for m in mentions if x <= m[0] and m[1] <= y])
            if code:
                raise Hold(code, f"not one simple ask on the responses ({code}): {text[x:y][:160]!r}")
        out.append(Ask(k, span, line, _numbers(a, b, mentions)))
    return out


def tied(asks: list[Ask], base_sha: str, request: str) -> dict[str, Any]:
    """The frozen list as ``inputs.json`` keeps it: tied to the base it was
    read against and to the email's own text (a later email re-reads)."""
    return {"base_sha256": base_sha, "request_sha256": request_sha(request), "list": [a.as_dict() for a in asks]}


def request_sha(request: str) -> str:
    import hashlib

    return hashlib.sha256(json.dumps(own_lines(request)).encode("utf-8")).hexdigest()


def frozen(kept: Any, base_sha: str, request: str) -> list[Ask] | None:
    """The frozen list when ``kept`` is tied to this base and this email; else None."""
    if not isinstance(kept, dict) or kept.get("base_sha256") != base_sha:
        return None
    if kept.get("request_sha256") != request_sha(request):
        return None
    got = thawed(kept.get("list"))
    return got or None


# ---- finish: coverage, the residue and the lines --------------------------------------------
def coverage(asks: list[Ask], served: list[int | None]) -> list[Reason]:
    """Every row names a frozen ask; every frozen ask has a row."""
    ids = {a.i for a in asks}
    why = []
    for i, a in enumerate(served):
        if a is None:
            why.append(Reason("ask_missing", i, "every row names the ask it serves"))
        elif a not in ids:
            why.append(Reason("ask_unknown", i, f"ask {a} is not one of the email's asks"))
    why += [
        Reason("ask_uncovered", None, f"ask {a.i} has no edit: {a.quote[:160]!r}") for a in asks if a.i not in served
    ]
    return why


def _cover(lines: list[str], asks: list[Ask]) -> list[set[int]]:
    """Per word of the own lines, the ask whose quote covers it (a quote placed once)."""
    toks = _tokens(lines)
    words = [t[3] for t in toks]
    by: list[set[int]] = [set() for _ in toks]
    for a in asks:
        at = _places(words, a.quote)
        if len(at) != 1:
            continue
        for k in range(at[0], at[0] + len(_WORD.findall(a.quote))):
            by[k].add(a.i)
    return by


def residue(lines: list[str], asks: list[Ask]) -> list[dict[str, Any]]:
    """Every run of own-text words no quote covers: {"line": n (1-based), "text"}."""
    toks, by = _tokens(lines), _cover(lines, asks)
    out: list[dict[str, Any]] = []
    run: list[int] = []

    def flush() -> None:
        if run:
            n = toks[run[0]][0]
            out.append({"line": n + 1, "text": lines[n][toks[run[0]][1] : toks[run[-1]][2]]})
            run.clear()

    for k, t in enumerate(toks):
        if by[k] and run:
            flush()
        if not by[k]:
            if run and toks[run[-1]][0] != t[0]:
                flush()
            run.append(k)
    flush()
    return out


def reassembles(lines: list[str], asks: list[Ask]) -> bool:
    """Every own-text word is covered by a quote or in the residue, once."""
    by = _cover(lines, asks)
    covered = sum(1 for b in by if b)
    left = sum(len(_WORD.findall(r["text"])) for r in residue(lines, asks))
    return covered + left == len(by)


def lines(own: list[str], asks: list[Ask], blocks_by_ask: dict[int, list[int]]) -> list[dict[str, Any]]:
    """Each own-text line, in order, with what answered it: ``edited`` (the
    blocks the rows of its asks touched) or ``not_asked`` (no ask's words)."""
    toks, by = _tokens(own), _cover(own, asks)
    out: list[dict[str, Any]] = []
    for n, text in enumerate(own):
        hit = set().union(*[by[k] for k, t in enumerate(toks) if t[0] == n] or [set()])
        edited = sorted({b for a in hit for b in blocks_by_ask.get(a, [])})
        out.append({"i": n + 1, "text": text, "status": "edited" if edited else "not_asked", "blocks": edited})
    return out


__all__ = [
    "KEEP",
    "NO_RESPONSE",
    "UNREAD",
    "Ask",
    "Hold",
    "classify",
    "coverage",
    "frozen",
    "lines",
    "own_lines",
    "own_text",
    "reassembles",
    "request_sha",
    "residue",
    "strip_history",
    "thawed",
    "tied",
    "verified",
]
