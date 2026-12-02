"""The attorney's own instructions in a revision email, read once per job and
checked by code before any of them changes a word (design A6, "request items").

"For No. 9 add a relevance objection" is an instruction about one response of
one document. One model call reads the email and returns items::

    {"items": [{"quote": "<his words, copied>", "numbers": ["9"],
                "set_type": "<only when his words name the set>",
                "action": "use_phrase" | "add_objection" | "remove_objection" | "remove_sentence" | "add_fact",
                "keys": ["<phrase book keys>"],
                "text": "<add_fact only: the sentence stating his fact>"}]}

Code keeps an item only when:

* the quote is in the email (words compared, ``checklist._quoted``);
* the response numbers code reads in the quote (``numbers.py``) are exactly the
  numbers returned, and each is a response of exactly ONE document in scope (of
  the set the quote or the item names, when one is named). A series the quote
  names ("the 8 series", "8.x", "all of 8") is every N.k response of the one
  set that has them and no response N; the model may return it either way. A
  quote that names two or more sets is split by code: each number goes to the
  nearest set named before it, one instruction per set, the same quote;
* the action is in the closed set, the book keys exist and are of the kind the
  action writes, and each key's short name is in the quote: his words chose
  the objection, the model only found its key;
* the quote does not say the opposite: a negator against an add, an add word
  against a removal;
* ``add_fact``: every figure and every capitalised name in the sentence is in
  his quote. That sentence is the one place a model's words reach a filed
  response, and only with nothing in it he did not say; the notes name it as
  per attorney.

And every response number the email names must sit inside a kept quote, so no
instruction he gave is dropped. Anything refused is asked once more, told what
failed; refused again, nothing is filed (``InstructionsRefused``).

EVERY CHANGE IS AN ITEM, IN HIS ORDER (2026-12-02). A revision email of 12-01
asked four changes over two sets: answers to fill in from the matter's
documents for a whole series, a condition to add from the records, a fact
stated with no response number, and two people to name from the file. No act
here writes any of those, so the model was made to force them into one or to
drop them ("leave out" what names no number): two were refused, the read was
refused twice, and the third was dropped with nothing able to notice. Now:

* the model lists every change he asks, in the order he wrote them, one per
  item, numbered or not; ``other`` is in its closed list for a change no act
  writes;
* code keeps such a change as ``Left`` (never refused, never asked again): an
  ``other``, a change in which code reads no response number, a stated fact
  for more than one response. Its numbers count as accounted for;
* a read with any ``Left`` raises ``InstructionsLeft``, naming each in order.
  When code can make the rest, they are filed and every ``Left`` is SMD's
  (``book_run``: the reason ``revise_item_left`` names each, numbered or not,
  for SMD's list, and each numbered one reads "left as filed" in the notes);
  when it can make none, nothing is filed. Never a revision that files some
  changes and leaves the rest unnamed to SMD;
* what is kept is in the email's order per document, so two changes to one
  response apply in the order he wrote them.

An email whose own words are empty makes no call.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

from ..rulebook.book import fold
from ..rulebook.types import Instruction
from ..verify.items import parse_json
from . import numbers as num, set_units as su
from .checklist import _quoted, _words

Ask = Callable[[str, str, str, int], str]
STAGE = "revise-request"
MAX_TOKENS = 4_000
SOURCE = "email"
#: The closed set of what an instruction may ask. ``add_fact`` is applied by
#: this package (``facts``); the rest go to the firm-rules stage as Instructions.
ACTS = ("use_phrase", "add_objection", "remove_objection", "remove_sentence", "add_fact")
#: A change the email asks that no act above writes (answers written from the
#: matter's documents, a rewritten answer, a set not in scope): kept as ``Left``.
OTHER = "other"
#: What the model may answer: the acts, and ``other``.
MODEL_ACTS = (*ACTS, OTHER)
#: Why a change is left for SMD's finisher, as the stop names it.
LEFT_WHY = {
    "no_standard_change": "no standard change writes it",
    "no_response_named": "code reads no response it names",
    "fact_spans_responses": "it states a fact for more than one response",
}
#: The book kind each act's keys must be.
KEY_KIND = {"use_phrase": "disposition", "add_objection": "objection", "remove_objection": "objection"}
_NEGATOR = re.compile(r"(?i)\b(?:not|don'?t|doesn'?t|never|no longer|without|instead of|rather than)\b")
_ADD = re.compile(r"(?i)\b(?:add|include|insert|assert|put in)\b")
_REMOVE = re.compile(r"(?i)\b(?:remove|delete|drop|take out|strike|withdraw|cut|omit)\b")
_FIGURE = re.compile(r"\$?\d[\d,./-]*")
_CAPITAL = re.compile(r"\b[A-Z][A-Za-z'’-]+\b")
#: Capitalised words a sentence about a response may carry without his saying
#: them: role words and the sentence's own grammar.
_PLAIN = {
    "responding", "party", "plaintiff", "plaintiffs", "defendant", "defendants", "the", "a", "an", "client", "he",
    "she", "they", "it", "no", "yes", "on", "in", "at", "as", "this", "that", "his", "her", "their", "request",
    "response", "interrogatory", "exhibit", "i", "we", "our",
}  # fmt: skip
FACT_MAX = 500


@dataclass(frozen=True)
class Fact:
    """A fact the attorney stated for one response, written by ``facts.py``."""

    unit: str
    number: str
    text: str
    quote: str


@dataclass(frozen=True)
class Left:
    """A change the email asks that code cannot write (``LEFT_WHY``)."""

    quote: str
    numbers: tuple[str, ...]
    why: str


@dataclass(frozen=True)
class Read:
    """Per document key, its instructions; the attorney's stated facts; and the
    changes code cannot write, in the email's order."""

    instructions: dict[str, tuple[Instruction, ...]]
    facts: tuple[Fact, ...] = ()
    left: tuple[Left, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "instructions": {k: [vars(i) | {"numbers": list(i.numbers), "keys": list(i.keys),
                                            "grounds": list(i.grounds)} for i in v]
                             for k, v in self.instructions.items()},
            "facts": [vars(f) for f in self.facts],
            "left": [vars(x) | {"numbers": list(x.numbers)} for x in self.left],
        }  # fmt: skip

    @staticmethod
    def from_dict(raw: dict[str, Any]) -> "Read":
        ins = {
            k: tuple(
                Instruction(
                    **{
                        **i,
                        "numbers": tuple(i["numbers"]),
                        "keys": tuple(i["keys"]),
                        "grounds": tuple(i.get("grounds") or ()),
                    }
                )
                for i in v
            )
            for k, v in (raw.get("instructions") or {}).items()
        }
        left = tuple(Left(x["quote"], tuple(x["numbers"]), x["why"]) for x in raw.get("left") or [])
        return Read(ins, tuple(Fact(**f) for f in raw.get("facts") or []), left)


@dataclass(frozen=True)
class Doc:
    """A document in scope: its key, set type and response numbers."""

    key: str
    set_type: str
    numbers: tuple[str, ...]


class InstructionsRefused(ValueError):
    """``answers``: the model's raw answer to each ask, kept so the refusal can
    be replayed at $0 (``instructions_replay``)."""

    def __init__(self, problems: list[str], answers: list[str] | None = None) -> None:
        super().__init__("; ".join(problems)[:480])
        self.problems = problems
        self.answers = list(answers or [])


class InstructionsLeft(InstructionsRefused):
    """Every change checked, and some no act writes: nothing is filed, and each
    is named in the email's order for SMD's finisher."""

    def __init__(self, read: "Read", answers: list[str] | None = None) -> None:
        super().__init__([_left_line(n, x) for n, x in enumerate(read.left, 1)], answers)
        self.read = read


def _left_line(n: int, x: Left) -> str:
    on = f" (responses {', '.join(x.numbers)})" if x.numbers else ""
    return f"change {n} ({x.quote[:60]!r}){on}: {LEFT_WHY.get(x.why, x.why)}"


SYSTEM = (
    "You read a law firm attorney's email asking for changes to discovery responses the firm already filed, and "
    "list each instruction he gives about a numbered response. You never write the firm's wording. Return ONLY a "
    'JSON object {"items": [...]}, each {"quote": <his words for this instruction, copied exactly from the email, '
    'including the response number(s)>, "numbers": [<each response number his quote names, as a string; a range such as 7-9 is each number in it>], '
    '"set_type": <only when his words name the set: one of special_interrogatories, form_interrogatories, '
    'requests_for_production, requests_for_admission; else "">, "action": one of use_phrase (use the firm\'s '
    "standard disposition wording), add_objection, remove_objection, remove_sentence, add_fact (he states a fact "
    'the response must say), "keys": [<for use_phrase and add_objection: the key of each phrase-book entry his '
    'words ask for, from the list given>], "grounds": [<add_objection only: each objection ground he asks for that no '
    'phrase-book entry covers, in his own words as the quote says it>], "text": <add_fact only: one sentence stating his fact, using only his '
    "words, names and figures>}. List EVERY change he asks for, in the order he wrote them, one change per item, "
    "never two in one: a change that names no response number is still an item, with numbers []. Use action "
    '"other" for a change none of the other actions makes (answers to write from the matter\'s documents, a '
    "rewritten answer, people or facts to take from the file, a set not listed); its quote and numbers as "
    "above. Leave out only standing rules for future documents, greetings, thanks, signatures and quoted "
    "earlier emails."
)


def user(request_text: str, docs: list[Doc], book: Any, problems: list[str] | None = None) -> str:
    lines = ["THE ATTORNEY'S EMAIL:", request_text.strip(), "", "THE DOCUMENTS IT MAY CHANGE:"]
    lines += [f"- {d.set_type}: responses {', '.join(d.numbers)}" for d in docs]
    lines.append("\nTHE FIRM'S PHRASE BOOK (key, kind, its short names):")
    for e in book.entries.values() if book is not None else ():
        lines.append(f"- {e.key} ({e.kind}): {', '.join(e.names) or e.key}")
    if problems:
        lines.append("\nYOUR LAST ANSWER WAS REFUSED BY CODE FOR:\n" + "\n".join(f"- {p}" for p in problems))
    return "\n".join(lines) + "\n"


def _named_set(quote: str) -> set[str]:
    return su.named_set_types(quote)


def _home(nums: tuple[str, ...], docs: list[Doc], set_type: str) -> tuple[Doc | None, str]:
    """The one document every number belongs to, or (None, why)."""
    pool = [d for d in docs if not set_type or d.set_type == set_type]
    homes: set[str] = set()
    for n in nums:
        hits = [d for d in pool if n in d.numbers]
        if len(hits) != 1:
            where = "no document in scope" if not hits else f"{len(hits)} documents (say which set)"
            return None, f"response {n} is in {where}"
        homes.add(hits[0].key)
    if len(homes) != 1:
        return None, "its numbers are in different documents (one instruction per set)"
    return next(d for d in pool if d.key in homes), ""


def _series(head: str, pool: list[Doc]) -> tuple[tuple[str, ...], str]:
    """Every ``head``.k response of the one document in ``pool`` that has them
    and no response ``head``, or ((), why)."""
    homes = [d for d in pool if head not in d.numbers and any(x.startswith(f"{head}.") for x in d.numbers)]
    if len(homes) != 1:
        where = "no document in scope" if not homes else f"{len(homes)} documents (say which set)"
        return (), f"the {head} series is in {where}"
    return tuple(x for x in homes[0].numbers if x.startswith(f"{head}.")), ""


def _expand(nums: tuple[str, ...], docs: list[Doc], set_type: str) -> tuple[dict[str, tuple[str, ...]], str]:
    """Each number read, as the responses it names: itself, or a series' N.k."""
    pool = [d for d in docs if not set_type or d.set_type == set_type]
    each: dict[str, tuple[str, ...]] = {}
    for n in nums:
        head = num.series_head(n)
        if head is None:
            each[n] = (n,)
            continue
        got, why = _series(head, pool)
        if why:
            return {}, why
        each[n] = got
    return each, ""


def _norm(n: str, read: tuple[str, ...]) -> str:
    """A number the model returned, as code reads it: "8.x" or "8.*" is the
    series, and so is a bare "8" when the quote names the 8 series and no 8."""
    m = re.fullmatch(r"(\d{1,3})\.[xX*]", n)
    if m:
        return m.group(1) + num.SERIES
    return n + num.SERIES if n + num.SERIES in read and n not in read else n


def _same(model: tuple[str, ...], each: dict[str, tuple[str, ...]]) -> bool:
    """The model's numbers are the quote's: each read number itself, or a
    series as all of its responses; nothing else."""
    got = set(model)
    allowed = set(each) | {x for v in each.values() for x in v}
    return got <= allowed and all(r in got or set(v) <= got for r, v in each.items())


def _marks(quote: str, request_text: str) -> list[tuple[int, tuple[str, ...]]]:
    """Where the quote names numbers, read with what the email named before it:
    a bare dotted number after the email named a series or a dotted one."""
    spans = _spans(quote, request_text)
    dotted = bool(spans) and num.dotted_before(request_text, spans[0][0])
    return [(at, nums) for at, _e, nums in num.mentions(quote, dotted)]


def _set_type(it: dict[str, Any], quote: str) -> tuple[str, str]:
    """The set the item is for: the one the quote names, else the item's own."""
    st, named = str(it.get("set_type") or ""), _named_set(quote)
    if st and st not in su.NAMED:
        return "", f"set_type {st!r} is not a set type"
    if len(named) == 1:
        st = st or next(iter(named))
        if st not in named:
            return "", f"the quote names {sorted(named)}, the item {st}"
    return st, ""


def _groups(quote: str, marks: list[tuple[int, tuple[str, ...]]], st: str) -> list[tuple[str, tuple[str, ...]]]:
    """(set type, numbers read) per set the quote sends numbers to. One group,
    unless the quote names two or more sets and every number follows one of
    them: then each number goes to the nearest set named before it."""
    read = tuple(dict.fromkeys(n for _at, nums in marks for n in nums))
    named = _named_set(quote)
    at = sorted((m.start(), kind) for kind in named for m in su.NAMED[kind].finditer(quote))
    if len(named) < 2 or not at:
        return [(st, read)]
    groups: dict[str, list[str]] = {}
    for start, nums in marks:
        before = [kind for p, kind in at if p < start]
        if not before:
            return [(st, read)]  # a number before any set is named: not split
        groups.setdefault(before[-1], []).extend(nums)
    return [(kind, tuple(dict.fromkeys(v))) for kind, v in groups.items()]


def _placed(
    nums: tuple[str, ...], read: tuple[str, ...], groups: list[tuple[str, tuple[str, ...]]], docs: list[Doc]
) -> tuple[list[tuple[Doc, tuple[str, ...]]], str]:
    """Each group's one document and its numbers, series expanded; or ([], why)."""
    each: dict[str, tuple[str, ...]] = {}
    for gst, gnums in groups:
        got, why = _expand(gnums, docs, gst)
        if why:
            return [], why
        each.update(got)
    if not _same(tuple(_norm(x, read) for x in nums), each):
        return [], f"the quote names responses {list(read)}, the item {list(nums)}"
    out = []
    for gst, gnums in groups:
        flat = tuple(dict.fromkeys(x for g in gnums for x in each[g]))
        home, why = _home(flat, docs, gst)
        if home is None:
            return [], why
        out.append((home, flat))
    return out, ""


def _grounds_ok(act: str, grounds: tuple[str, ...], quote: str, book: Any) -> str:
    if grounds and act != "add_objection":
        return "grounds are given only for an objection"
    entries = book.entries.values() if book is not None else ()
    for g in grounds:
        if not g or f" {_words(g)} " not in f" {_words(quote)} ":
            return f"ground {g!r} is not named in the quote"
        for e in entries:
            if e.kind == "objection" and _words(g) in {_words(n) for n in (*e.names, e.key.replace("_", " "))}:
                return f"ground {g!r} is the phrase-book entry {e.key!r}; give its key"
    return ""


def _keys_ok(act: str, keys: tuple[str, ...], quote: str, book: Any, grounds: tuple[str, ...] = ()) -> str:
    if act in ("remove_sentence", "add_fact"):
        return "keys are given only for a phrase or an objection" if keys else ""
    if act == "use_phrase" and not keys:
        return f"{act} names at least one phrase-book key"
    if act == "add_objection" and not keys and not grounds:
        return f"{act} names at least one phrase-book key or ground"
    for k in keys:
        e = (book.entries if book is not None else {}).get(k)
        if e is None:
            return f"key {k!r} is not in the firm's phrase book"
        if e.kind != KEY_KIND[act]:
            return f"key {k!r} is a {e.kind}, not a {KEY_KIND[act]}"
        names = [*e.names, e.key.replace("_", " ")]
        if not any(_words(n) and f" {_words(n)} " in f" {_words(quote)} " for n in names):
            return f"key {k!r}: none of its names ({', '.join(e.names) or e.key}) is in the quote"
    return ""


def _sense_ok(act: str, quote: str) -> str:
    if act == "add_fact":
        return ""  # his fact may itself be a negative ("did not have UM coverage")
    if act in ("add_objection", "use_phrase"):
        if _NEGATOR.search(quote):
            return "the quote says not to; an add is refused"
    elif _ADD.search(quote) and not _REMOVE.search(quote):
        return "the quote asks to add, not to remove"
    return ""


def _fact_ok(text: str, quote: str) -> str:
    if not text or len(text) > FACT_MAX or "{{" in text or "}}" in text or not text.rstrip().endswith("."):
        return f"add_fact carries one sentence of at most {FACT_MAX} characters, ending in a period"
    said = f" {_words(quote)} "
    for f in _FIGURE.findall(text):
        if f" {_words(f)} " not in said:
            return f"the figure {f!r} is not in the attorney's words"
    for i, m in enumerate(_CAPITAL.finditer(text)):
        w = m.group(0)
        if (i == 0 and m.start() == 0) or w.casefold() in _PLAIN:
            continue
        if f" {_words(w)} " not in said:
            return f"the name {w!r} is not in the attorney's words"
    return ""


def _item(n: int, it: Any, request_text: str, docs: list[Doc], book: Any) -> tuple[list[tuple[str, Any]], str]:
    """([(its document's key, an Instruction or a Fact)], "") or ([], why it was
    refused). More than one only when the quote names two sets (``_groups``). A
    change code cannot write is ``[("", Left)]``, never a refusal."""
    if not isinstance(it, dict):
        return [], f"item {n} is an object"
    quote = " ".join(str(it.get("quote") or "").split())
    act, where = it.get("action"), f"item {n} ({quote[:60]!r})"
    if not quote or not _quoted(quote, request_text):
        return [], f"{where}: the quote is not copied from the email"
    if act not in MODEL_ACTS:
        return [], f"{where}: action is one of {list(MODEL_ACTS)}"
    got = it.get("numbers")
    if not isinstance(got, list) or not all(isinstance(x, (str, int)) and not isinstance(x, bool) for x in got):
        return [], f"{where}: numbers is a list of response numbers"
    nums, marks = tuple(str(x).strip() for x in got), _marks(quote, request_text)
    read = tuple(dict.fromkeys(x for _at, ns in marks for x in ns))
    if act == OTHER or not read:
        return [("", Left(quote, read, "no_standard_change" if act == OTHER else "no_response_named"))], ""
    if not nums:
        return [], f"{where}: the quote names responses {list(read)}, the item {list(nums)}"
    st, why = _set_type(it, quote)
    placed, why = ([], why) if why else _placed(nums, read, _groups(quote, marks, st), docs)
    if why:
        return [], f"{where}: {why}"
    keys = tuple(str(k) for k in it.get("keys") or [])
    raw_g = it.get("grounds") or []
    grounds = tuple(fold(str(g)) for g in raw_g) if isinstance(raw_g, list) else ()
    bad = (
        _keys_ok(str(act), keys, quote, book, grounds)
        or _grounds_ok(str(act), grounds, quote, book)
        or _sense_ok(str(act), quote)
    )
    if bad:
        return [], f"{where}: {bad}"
    if act == "add_fact":
        text = " ".join(str(it.get("text") or "").split())
        bad = _fact_ok(text, quote)
        if bad:
            return [], f"{where}: {bad}"
        if not (len(placed) == 1 and len(placed[0][1]) == 1):
            return [("", Left(quote, read, "fact_spans_responses"))], ""
        home, flat = placed[0]
        return [(home.key, Fact(home.key, flat[0], text, quote))], ""
    return [(h.key, Instruction(SOURCE, quote, flat, h.set_type, str(act), keys, grounds)) for h, flat in placed], ""


def _spans(quote: str, text: str) -> list[tuple[int, int]]:
    """Where ``quote``'s words stand in ``text``, as character spans."""
    words = [(m.start(), m.end(), m.group(0).lower()) for m in re.finditer(r"\w+", text)]
    want = _words(quote).split()
    out = []
    for i in range(len(words) - len(want) + 1):
        if want and [w[2] for w in words[i : i + len(want)]] == want:
            start = words[i][0]
            # "#22" is one mention starting at the "#"; a quote's words start at the digits.
            while start and text[start - 1] == "#":
                start -= 1
            out.append((start, words[i + len(want) - 1][1]))
    return out


def uncovered(request_text: str, quotes: list[str]) -> list[str]:
    """Each place the email names a response number outside every kept quote."""
    spans = [s for q in quotes for s in _spans(q, request_text)]
    out = []
    for s, e, nums in num.mentions(request_text):
        if not any(a <= s and e <= b for a, b in spans):
            out.append(f"the email names response(s) {', '.join(nums)} in words no instruction kept")
    return out


def check(raw: Any, request_text: str, docs: list[Doc], book: Any) -> tuple[Read, list[str]]:
    got = raw.get("items") if isinstance(raw, dict) else None
    if not isinstance(got, list):
        return Read({}), ['the answer is an object {"items": [...]}']
    kept: dict[str, list[Instruction]] = {}
    facts: list[Fact] = []
    left: list[Left] = []
    quotes: list[str] = []
    problems: list[str] = []
    for n, it in enumerate(got, 1):
        got_some, why = _item(n, it, request_text, docs, book)
        if why:
            problems.append(why)
            continue
        for key, val in got_some:
            quotes.append(val.quote)
            if isinstance(val, Left):
                left.append(val)
            elif isinstance(val, Fact):
                facts.append(val)
            else:
                kept.setdefault(key, []).append(val)
    problems += uncovered(request_text, quotes)

    def order(xs: list[Any]) -> tuple[Any, ...]:  # the email's order, as he wrote them
        return tuple(sorted(xs, key=lambda x: _at(x.quote, request_text)))

    return Read({k: order(v) for k, v in kept.items()}, order(facts), order(left)), problems


def _at(quote: str, text: str) -> int:
    spans = _spans(quote, text)
    return spans[0][0] if spans else len(text)


def read(request_text: str, docs: list[Doc], book: Any, ask: Ask) -> Read:
    """The email's instructions; ``InstructionsRefused`` after the one retry,
    ``InstructionsLeft`` when a change is one code cannot write. No call when
    the email has no words of its own."""
    if not request_text.strip():
        return Read({})
    problems: list[str] | None = None
    answers: list[str] = []
    for _ in range(2):
        answers.append(ask(STAGE, SYSTEM, user(request_text, docs, book, problems), MAX_TOKENS))
        got, problems = check(parse_json(answers[-1]), request_text, docs, book)
        if not problems:
            if got.left:
                raise InstructionsLeft(got, answers)
            return got
    raise InstructionsRefused(problems or ["no answer"], answers)


def plan_chars(request_text: str, docs: list[Doc], book: Any) -> int:
    """The call and its retry, priced before any; 0 when no call is made."""
    if not request_text.strip():
        return 0
    return 2 * (len(SYSTEM) + len(user(request_text, docs, book)) + 5 * MAX_TOKENS)


__all__ = [
    "ACTS",
    "Doc",
    "Fact",
    "InstructionsLeft",
    "InstructionsRefused",
    "LEFT_WHY",
    "Left",
    "MODEL_ACTS",
    "OTHER",
    "Read",
    "check",
    "plan_chars",
    "read",
    "uncovered",
]
