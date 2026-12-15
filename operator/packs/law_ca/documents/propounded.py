"""A propounded discovery request read by code, and code's own checks of the sets made for it.

Three faults of four real requests (2026-12-07) were decisions the drafter made that code can make:

- "Propound discovery to <one party>" named no kind of set and the job stopped to ask; a request to
  propound discovery that names no kind of set means all three (special interrogatories, requests for
  admission, requests for production). Which sets each party gets is decided once, on the order step
  (documents/sets_decided.py), and the drafter is told the order's lines (``told``); the drafter no longer
  chooses, and nothing here reads sets from words but a job with no order (``_legacy_sets``). Form
  interrogatories are filled by code on the court's form (documents/forms_step.py).
- A request that asked for 125 to 150, or waived the limit, got the firm's recorded caps. The count or
  range a request states, and a waiver of the limit, are read here and override a recorded cap; the made
  count is read from the Word file itself, never from the drafter's own count. A set of special
  interrogatories or requests for admission with more than 35 requests carries a declaration for
  additional discovery (Code Civ. Proc. sections 2030.050 and 2033.050), and code confirms it is there.
- Admissions about fault asked an insurance carrier to admit its own negligence. Admissions about fault
  ask about the conduct of the tortfeasor the pleadings name, whoever responds; code confirms each such
  admission names the tortfeasor by a word result.json gives for them.

Who the set goes to stays the drafter's to read from the pleadings (code cannot read a caption's roles).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from packs.law_ca.documents import parts_order, role_example
from packs.law_ca.documents.code_checks import paragraphs
from records_contract import matters, set_names

SROGS, RFAS, RFPS = "special_interrogatories", "requests_for_admission", "requests_for_production"
#: Form interrogatories: the court's own form (DISC-001), filled by code on the firm's own served copy
#: (documents/forms_step.py), never drafted in Word (2026-12-13).
FROGS = "form_interrogatories"
#: The sets the drafter makes as Word documents, in the order a request is told them.
WORD_SETS = (SROGS, RFAS, RFPS)
#: Every set this kind makes: the Word sets and the court's form (the order's allowed set types).
SETS = (*WORD_SETS, FROGS)
#: What a request that names no kind of set means: the three Word sets, and the form beside them only where
#: the firm's Document Library is ready for it (``default_sets``). Kept apart from the allowed types (SETS).
DEFAULT_SETS = WORD_SETS
NAMES = {
    SROGS: "special interrogatories",
    RFAS: "requests for admission",
    RFPS: "requests for production",
    FROGS: "form interrogatories",
}
#: Above this many requests in one set, these sets carry a declaration for additional discovery.
STATUTORY_LIMIT = 35
NEEDS_DECLARATION = (SROGS, RFAS)
#: A paper to be served carries a placeholder where a fact belongs ("NOT IN RECORD", "[INSERT DATE]"): held
#: after its one revision, never filed (2026-12-08: one reached a set to be served on the old route).
PLACEHOLDER = "placeholder_in_paper"
#: A request the drafter left out because the matter's file does not hold what it needs: noted, never held.
LEFT_OUT = "request_left_out"
#: The placeholders a drafter writes where it has no fact. A highlighted blank in the firm's own form is not
#: one: these are words standing in for a fact.
_PLACEHOLDER = re.compile(
    r"\bNOT\s+IN\s+(?:THE\s+)?(?:RECORD|FILE)\b|\[\s*(?:INSERT|TBD|TO\s+BE\s+(?:ADDED|DETERMINED)|FILL)[^\]]*\]"
    r"|\bTBD\b|\bX{2}/X{2}/X{2,4}\b",
    re.I,
)
#: The same words, for another kind's own check (the demand's: packs/law_ca/demand/checks.py).
PLACEHOLDER_WORDS = _PLACEHOLDER
#: Code's own findings on a propounded set; each has its sentence in the kind's notes.toml.
CODES = (
    "count_short",
    "count_over",
    "set_missing",
    "set_not_asked",
    "declaration_missing",
    "declaration_count_wrong",
    "numbering_broken",
    "fault_misdirected",
    PLACEHOLDER,
    LEFT_OUT,
    role_example.ROLE_EXAMPLE_UNCONFIRMED,
    parts_order.PARTS_OUT_OF_ORDER,
)

# -- the request's words: the counts it states and a waiver of the limit ----------------------------------
#
# Which sets each party gets is never read here: it is decided once, on the order step, by
# documents/sets_decided.py, and the order's lines carry it (design of #4611). Set names are read by the one
# grammar (records_contract/set_names.py), here only to tie a stated count to its set.

_QUALIFIER = (
    r"(?P<q>at\s+least|no\s+(?:fewer|less)\s+than|not\s+(?:fewer|less)\s+than|a\s+minimum\s+of|minimum\s+of"
    r"|no\s+more\s+than|not\s+more\s+than|up\s+to|at\s+most|a\s+maximum\s+of|maximum\s+of|between"
    r"|a\s+total\s+of|about|approximately|around|roughly)?\s*"
)
_NUMBER = r"(?P<a>\d{1,4})(?:\s*(?:to|-|–|—|through|and)\s*(?P<b>\d{1,4}))?"
#: A number tied to the set word that follows it ("125 to 150 special interrogatories"). A number with
#: "more" or "additional" is an increment, not the set's count, and "35 limit" is a limit, not a count.
_COUNT_BEFORE = re.compile(rf"{_QUALIFIER}{_NUMBER}\s+(?:(?:total|new|separate)\s+)?", re.I)
_COUNT_AFTER = re.compile(rf"^\s*[:(\[,]\s*{_QUALIFIER}{_NUMBER}\b", re.I)
_NOT_A_COUNT = re.compile(r"^\s+(?:limit|cap|maximum|rule)\b", re.I)
#: A count with no set word: "125 to 150 requests".
_UNTIED = re.compile(rf"{_QUALIFIER}{_NUMBER}\s+(?:total\s+)?(?:requests|questions|items)\b(?!\s+(?:for|to)\b)", re.I)
_LOW = ("at least", "no fewer", "not fewer", "no less", "not less", "a minimum", "minimum")
_HIGH = ("no more", "not more", "up to", "at most", "a maximum", "maximum")
_WAIVER = re.compile(
    r"declaration\W+(?:\w+\W+){0,4}?(?:additional|further)\s+discovery|20(?:30|33)\.050"
    r"|exceed(?:s|ing)?\s+(?:the\s+)?(?:\d+\s*)?(?:[\w-]+\s+){0,3}?(?:limit|cap|maximum)"
    r"|(?:over|beyond|above|past)\s+(?:the\s+)?(?:\d+\s*)?(?:limit|cap)"
    r"|\bno\s+(?:limit|cap)\b|without\s+(?:a\s+|any\s+)?(?:limit|cap)|(?:limit|cap)\s+(?:is\s+)?waived",
    re.I,
)
#: Words just before a match that keep the limit instead: "do not exceed the 35 limit", "don't go over the
#: limit", "never going beyond the limit", "stay within the cap" (review 1, 2026-12-07: each read as waived).
_KEEPS = re.compile(r"(?:\bnot|n't|\bnever|\bwithin|\bunder)\W+(?:\w+\W+){0,2}$", re.I)
#: A set type as a firm's answer to the version 5 choice question spelled it ("form_interrogatories").
_CHOICE_WORDS = re.compile(r"\b(" + "|".join(SETS) + r")\b")


def _waived(text: str) -> bool:
    """Whether the request waives the limit: a waiver's words, not kept by a "not", "never" or "within"."""
    return any(not _KEEPS.search(text[max(0, m.start() - 40) : m.start()]) for m in _WAIVER.finditer(text))


def spelled(text: str) -> str:
    """The words with a set type an earlier answer spelled as its code written as its name."""
    return _CHOICE_WORDS.sub(lambda m: NAMES[m.group(1)], str(text or ""))


@dataclass(frozen=True)
class Bounds:
    """A count the request states: its low end, its high end (either may be open) and its own words."""

    low: int | None
    high: int | None
    quote: str


@dataclass(frozen=True)
class Said:
    """What code reads from the firm's words beside the sets: the count stated per set, a count stated with no
    set word, and a waiver of the limit."""

    counts: dict[str, Bounds]
    untied: Bounds | None
    waived: bool


def _bounds(m: re.Match[str]) -> Bounds:
    q = " ".join((m.group("q") or "").lower().split())
    a, b = int(m.group("a")), int(m.group("b")) if m.group("b") else None
    quote = " ".join(m.group(0).strip(" :([,").split())
    if b is not None:
        return Bounds(min(a, b), max(a, b), quote)
    if q.startswith(_LOW):
        return Bounds(a, None, quote)
    if q.startswith(_HIGH):
        return Bounds(None, a, quote)
    return Bounds(a, a, quote)


def _counts(text: str) -> dict[str, Bounds]:
    out: dict[str, Bounds] = {}
    for start, end, kind in ((m.start, m.end, m.set_type) for m in set_names.mentions(text)):
        if kind not in WORD_SETS or _NOT_A_COUNT.match(text[end:]):
            continue
        before = [m for m in _COUNT_BEFORE.finditer(text, 0, start + 1) if m.end() == start]
        after = _COUNT_AFTER.match(text[end:])
        hit = before[-1] if before else after
        if hit is not None and kind not in out:
            out[kind] = _bounds(hit)
    return out


def default_sets(forms_ready: bool) -> tuple[str, ...]:
    """What a request that names no kind of set means: the three Word sets, and the court's form beside them
    only when the firm's Document Library holds its own served form sets on the current form."""
    return (*DEFAULT_SETS, FROGS) if forms_ready else DEFAULT_SETS


def read(text: str) -> Said:
    """The counts the firm's words state, per set and with no set word, and whether they waive the limit."""
    text = set_names.norm(spelled(text))
    return Said(_counts(text), next((_bounds(m) for m in _UNTIED.finditer(text)), None), _waived(text))


def words(ask: str, answers: dict[str, str]) -> str:
    """The words the counts are read from: the request's own new words (quoted history cut off, as the request
    planner reads them) and the firm's answers to the kind's questions."""
    return " ".join([matters.new_text(str(ask or "")), *(str(a) for a in answers.values() if a)])


def _legacy_sets(text: str, forms_ready: bool = False) -> tuple[tuple[str, ...], bool]:
    """A job with no order (a revision, or a job past its draft on a version before the plan) reads its sets
    from its words as before: (the sets it names, True), else (the default sets, False)."""
    found = set_names.types(set_names.norm(spelled(text)))
    named = tuple(k for k in SETS if k in found)
    return (named, True) if named else (default_sets(forms_ready), False)


def _stated(said: Said, kind: str, word: tuple[str, ...]) -> Bounds | None:
    """The count the request states for one set: its own, or a count with no set word when one set is made."""
    return said.counts.get(kind) or (said.untied if word == (kind,) else None)


#: Why the drafter makes the Word sets it is told, by the sources of the order's lines (sets_decided).
_ALL_THREE = "a request that names no kind of set means all three"
_USUAL_LESS = "a request that names no kind of set means the usual three, less the ones it leaves out"
_NAMED = "the request names them"
_ANSWERED = "the request and the firm's answer to our question name them"
_FORM_NAMED = (
    "- The request also names form interrogatories: code fills them on the court's form, so make no document for them."
)
_FORM_DEFAULT = "- Code also fills form interrogatories on the court's form: make no document for them."


def _decided(ask: str, answers: dict[str, str], lines: Sequence[Any]) -> tuple[tuple[str, ...], str, str]:
    """(the Word sets, why, the form's sentence or ""), from the order's lines; a job with no order from its words
    (``_legacy_sets``)."""
    if not lines:
        sets, named = _legacy_sets(words(ask, answers))
        word = tuple(k for k in WORD_SETS if k in sets)
        return word, _NAMED if named else _ALL_THREE, _FORM_NAMED if FROGS in sets else ""
    word = tuple(k for k in WORD_SETS if any(ln.set_type == k for ln in lines))
    sources = {ln.source for ln in lines if ln.set_type in WORD_SETS}
    forms = {ln.source for ln in lines if ln.set_type == FROGS}
    if sources == {None}:
        sources = {"named" if _legacy_sets(words(ask, answers))[1] else "general"}
    if sources == {"general"}:
        why = _ALL_THREE if word == WORD_SETS else _USUAL_LESS
    else:
        why = _ANSWERED if "answer" in sources else _NAMED
    form = "" if not forms else _FORM_DEFAULT if forms == {"default"} else _FORM_NAMED
    return word, why, form


def told(ask: str, answers: dict[str, str], lines: Sequence[Any] = ()) -> str:
    """What code decided, as the drafter is told it: the Word sets the order's lines hold and why (their
    source), and the counts and waiver the firm's words state. ``lines``: the order's lines (planned.Line)."""
    said = read(words(ask, answers))
    word, why, form = _decided(ask, answers, lines)
    if not word:
        # The plan below says which Word sets, if any, it makes.
        return (
            "\nCode fills the form interrogatories on the court's form. Make exactly the Word sets the plan below "
            "lists for each party, and no other; if it lists none, make no document."
        )
    out = ["Code read the request and decided the following; do not decide these yourself."]
    out.append(f"- Make these sets and no other ({why}): {'; '.join(NAMES[k] for k in word)}.")
    if form:
        out.append(form)
    for kind in word:
        b = _stated(said, kind, word)
        if b is not None:
            out.append(
                f'- {NAMES[kind].capitalize()}: the request asks for "{b.quote}". That is the firm\'s word for '
                "this job and overrides any limit in rules.txt."
            )
    if said.waived:
        out.append("- The request waives the usual limit on the number of requests: no cap in rules.txt applies.")
    elif not any(_stated(said, k, word) for k in word):
        out.append("- The request states no count: the limits in rules.txt apply.")
    out.append(
        f"- A set of special interrogatories or requests for admission with more than {STATUTORY_LIMIT} requests "
        "carries the declaration for additional discovery, in the firm's own form, stating that set's count."
    )
    return "\n" + "\n".join(out)


# -- the sets made ---------------------------------------------------------------------------------------

_LABEL_WORDS = {
    SROGS: r"(?:SPECIAL\s+)?INTERROGATOR(?:Y|IES)",
    RFAS: r"REQUESTS?\s+FOR\s+ADMISSIONS?",
    RFPS: (
        r"REQUESTS?\s+FOR\s+(?:THE\s+)?PRODUCTION(?:\s+OF\s+DOCUMENTS)?|DEMANDS?\s+FOR\s+(?:INSPECTION|PRODUCTION)"
        r"|CATEGORY"
    ),
}
#: A request's label paragraph: its words, its number, then nothing or a mark before its text. A sentence
#: that only begins with them ("Special Interrogatory No. 41 asked the date") is not a label.
_LABELS = {
    k: re.compile(rf"^\W*(?:{w})\s+NO\.?\s*(\d+)\s*(?:[:.)\-–]\s*(.*)|$)", re.I) for k, w in _LABEL_WORDS.items()
}
_DECLARATION = re.compile(r"^\W*DECLARATION\b.*(?:ADDITIONAL\s+DISCOVERY|20(?:30|33)\.050)", re.I)
#: A count a declaration states: "40 specially prepared interrogatories", "forty (40) interrogatories",
#: "a total of 45 requests for admission". Never a section number (2030.050).
_STATED = re.compile(r"(?<![\d.])(\d{1,4})\)?\s+(?:[a-z-]+\s+){0,3}?(?:interrogator|requests?\b|admissions?\b)", re.I)
_FAULT = re.compile(r"\b(?:negligen\w*|fault|liab(?:le|ility)|careless\w*|reckless\w*)\b", re.I)
_PRONOUNS = ("you", "your", "yours", "responding party")


@dataclass(frozen=True)
class Made:
    """One made set as code reads it from its Word file.

    ``labels`` is every request label's number in the order the file has them, repeats included: the set's
    count is how many there are, never how many distinct numbers (a set numbered 1 to 30 and again 1 to 10
    is 40 requests, review 1, 2026-12-07). ``stated``: the counts its declaration states.
    """

    kind: str
    requests: dict[int, str]  # number -> the request's text (the first of a repeated number)
    declared: bool
    labels: tuple[int, ...] = ()
    stated: tuple[int, ...] = ()

    @property
    def count(self) -> int:
        return len(self.labels)

    @property
    def in_order(self) -> bool:
        """Numbered one after another with no gap or repeat (a later set may start past 1)."""
        return list(self.labels) == list(range(self.labels[0], self.labels[0] + len(self.labels)))

    @property
    def running(self) -> int:
        """The requests of this kind served so far: a later set numbered on from the earlier counts them all."""
        return self.labels[-1] if self.labels and self.in_order else self.count


def _read_labels(paras: list[str], label: re.Pattern[str]) -> tuple[list[int], dict[int, str]]:
    numbers: list[int] = []
    requests: dict[int, str] = {}
    for i, p in enumerate(paras):
        m = label.match(p.strip())
        if m is None:
            continue
        text = (m.group(2) or "").strip()
        if not text:  # the label stands alone: its text is the next paragraph that is not a label
            text = next((q.strip() for q in paras[i + 1 :] if q.strip()), "")
            text = "" if any(lb.match(text) for lb in _LABELS.values()) else text
        numbers.append(int(m.group(1)))
        requests.setdefault(int(m.group(1)), text)
    return numbers, requests


def _declaration(paras: list[str]) -> tuple[bool, tuple[int, ...]]:
    """Whether the file carries a declaration for additional discovery, and every count it states."""
    at = next((i for i, p in enumerate(paras) if _DECLARATION.match(p.strip())), None)
    if at is None:
        return False, ()
    return True, tuple(int(m.group(1)) for p in paras[at + 1 :] for m in _STATED.finditer(p))


def made(paras: list[str]) -> Made | None:
    """The set a Word file holds (the kind with the most labelled requests), or None when it holds none."""
    best: tuple[str, list[int], dict[int, str]] | None = None
    for kind, label in _LABELS.items():
        numbers, requests = _read_labels(paras, label)
        if numbers and (best is None or len(numbers) > len(best[1])):
            best = (kind, numbers, requests)
    if best is None:
        return None
    declared, stated = _declaration(paras)
    return Made(best[0], best[2], declared, tuple(best[1]), stated)


def _finding(file: str | None, code: str, say: str, request: str | None = None) -> dict[str, Any]:
    return {"file": file, "request": request, "code": code, "rule": None, "say": say}


def set_findings(file: str, set_: Made, stated: Bounds | None) -> list[dict[str, Any]]:
    """Code's findings on one made set: its count against the request, its numbering, and its declaration."""
    out = _count_findings(file, set_, stated)
    if not set_.in_order:
        say = (
            f"The requests are numbered {', '.join(map(str, set_.labels[:12]))}{'...' if set_.count > 12 else ''}: "
            "number them one after another with no gap or repeat."
        )
        out.append(_finding(file, "numbering_broken", say))
    if set_.declared and not {set_.count, set_.running} & set(set_.stated):
        said = f"states {', '.join(map(str, set_.stated))}" if set_.stated else "states no count"
        say = (
            f"The declaration for additional discovery {said}, and this set has {set_.count} "
            f"{NAMES[set_.kind]}{f' ({set_.running} in all)' if set_.running != set_.count else ''}. "
            "State the set's count."
        )
        out.append(_finding(file, "declaration_count_wrong", say))
    return out


def _count_findings(file: str, set_: Made, stated: Bounds | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    kind, count = set_.kind, set_.count
    plural = NAMES[kind]
    if stated is not None and stated.low is not None and count < stated.low:
        say = f'The request asks for "{stated.quote}" and this set has {count} {plural}. Write it to that count.'
        out.append(_finding(file, "count_short", say))
    if stated is not None and stated.high is not None and count > stated.high:
        say = f'The request asks for "{stated.quote}" and this set has {count} {plural}. Write it to that count.'
        out.append(_finding(file, "count_over", say))
    if kind in NEEDS_DECLARATION and set_.running > STATUTORY_LIMIT and not set_.declared:
        total = f" ({set_.running} in all)" if set_.running != count else ""
        say = (
            f"This set has {count} {plural}{total}, more than {STATUTORY_LIMIT}, and no declaration for "
            "additional discovery. Attach the firm's declaration stating this set's count."
        )
        out.append(_finding(file, "declaration_missing", say))
    return out


def placeholder_findings(file: str, paras: list[str]) -> list[dict[str, Any]]:
    """Each paragraph of a paper to be served that holds a placeholder where a fact belongs."""
    out = []
    for p in paras:
        m = _PLACEHOLDER.search(p)
        if m:
            say = (
                f"{p.strip()[:160]!r} holds the placeholder {m.group(0)!r}. A paper to be served never carries one: "
                "fill it from the matter's file, or leave that request out and list it in this set's "
                '"left_out" in result.json.'
            )
            out.append(_finding(file, PLACEHOLDER, say))
    return out


def left_out_findings(file: str, entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Each request the drafter says it left out (result.json ``left_out``), for the attorney's note."""
    raw = entry.get("left_out")
    said = [str(x).strip() for x in raw if str(x).strip()] if isinstance(raw, list) else []
    return [_finding(file, LEFT_OUT, f"Left out: {x[:200]}") for x in said]


def _words(entry: dict[str, Any]) -> list[str]:
    """The words the set uses for the tortfeasor; "you" only when the responding party is the tortfeasor."""
    raw = entry.get("tortfeasor_words")
    words = [str(w).strip() for w in raw if str(w).strip()] if isinstance(raw, list) else []
    name = str(entry.get("tortfeasor") or "").strip()
    words += [name] if name else []
    same = name and " ".join(name.casefold().split()) == " ".join(
        str(entry.get("responding_party") or "").casefold().split()
    )
    return [w for w in words if same or w.casefold() not in _PRONOUNS]


def _fault_findings(file: str, entry: dict[str, Any], set_: Made) -> list[dict[str, Any]]:
    """Each admission about fault that does not name the tortfeasor by a word result.json gives for them."""
    words = [re.compile(rf"(?<!\w){re.escape(w)}(?!\w)", re.I) for w in _words(entry)]
    say = (
        "This admission is about fault but does not name the tortfeasor the pleadings name. Admissions about "
        "fault ask about the tortfeasor's conduct, whoever responds."
    )
    return [
        _finding(file, "fault_misdirected", say, str(n))
        for n, text in sorted(set_.requests.items())
        if _FAULT.search(text) and not any(w.search(text) for w in words)
    ]


def _not_asked(file: str, set_: Made, line: Any) -> dict[str, Any]:
    want = (
        f"Its line of the plan is {NAMES[line.set_type]}" if line is not None else "The request does not ask for them"
    )
    return _finding(
        file, "set_not_asked", f"This document holds {NAMES[set_.kind]}. {want}. Make only the sets asked for."
    )


def _from_example(
    file: str, entry: dict[str, Any], line: Any, paras: list[str], examples: Mapping[str, str]
) -> list[dict[str, Any]]:
    """The firm's example a set says it was made from (result.json ``example``): made from one showing its party in
    its verified role, or a note says it came from the general example (role_example.py, never a hold); and its
    parts in that example's order, else held for the one fix round (parts_order.py)."""
    out = []
    if line is not None and line.roles:
        made = [{"party": line.party, "set_type": line.set_type, "example": entry.get("example"),
                 "example_role_quote": entry.get("example_role_quote")}]  # fmt: skip
        for got in role_example.check(made, examples, {line.party: line.roles}):
            out.append({**_finding(file, got["code"], got["line"]), "detail": got["line"]})
    example = examples.get(str(entry.get("example") or ""))
    if example is not None and parts_order.check("\n".join(paras), example):
        say = (
            "The set's parts (the declaration for additional discovery, the verification, the proof of service) are "
            "not in the order the firm's example has them: put them in that order."
        )
        out.append(_finding(file, parts_order.PARTS_OUT_OF_ORDER, say))
    return out


def findings(
    ask: str,
    answers: dict[str, str],
    lines: Sequence[Any],
    listed: list[dict[str, Any]],
    documents: list[dict[str, Any]],
    read_doc: Callable[[dict[str, Any]], bytes],
    examples: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Code's own findings on the sets made: counts, the set each document holds against its own line of the
    order, the declaration, fault admissions, and the firm's example each says it was made from (``examples``:
    each example's file name -> its text; ``_from_example``). ``lines``: the order's lines (planned.Line); a line
    with no document is planned.py's finding. A job with no order reads its sets from its words (``_legacy_sets``).

    A Word file code cannot read is the checker's to read, never a finding here.
    """
    said = read(words(ask, answers))
    plan = {ln.n: ln for ln in lines}
    sets = tuple(ln.set_type for ln in lines) if lines else _legacy_sets(words(ask, answers))[0]
    word = tuple(k for k in WORD_SETS if k in sets)
    by_name = {str(d.get("name")): d for d in documents}
    out: list[dict[str, Any]] = []
    kinds: set[str] = set()
    every_read = True
    for entry in listed:
        file, doc = entry["file"], by_name.get(entry["file"])
        paras = paragraphs(read_doc(doc)) if doc is not None else None
        set_ = made(paras) if paras is not None else None
        if paras is None or set_ is None:
            every_read = False
            continue
        kinds.add(set_.kind)
        asked_count = entry.get("count_asked")
        fallback = Bounds(asked_count, None, str(asked_count)) if type(asked_count) is int else None
        out += set_findings(file, set_, _stated(said, set_.kind, word) or fallback)
        out += placeholder_findings(file, paras) + left_out_findings(file, entry)
        if set_.kind == RFAS:
            out += _fault_findings(file, entry, set_)
        line = plan.get(entry.get("line")) if lines else None
        out += _from_example(file, entry, line, paras, examples or {})
        if (line is not None and line.set_type != set_.kind) or (not lines and set_.kind not in sets):
            out.append(_not_asked(file, set_, line))
    if every_read and not lines:
        for kind in word:
            if kind not in kinds:
                say = f"The request asks for {NAMES[kind]} and no document holds them. Make that set."
                out.append(_finding(None, "set_missing", say))
    return out
