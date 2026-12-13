"""A propounded discovery request read by code, and code's own checks of the sets made for it.

Three faults of four real requests (2026-12-07) were decisions the drafter made that code can make:

- "Propound discovery to <one party>" named no kind of set and the job stopped to ask; a request to
  propound discovery that names no kind of set means all three (special interrogatories, requests for
  admission, requests for production). Which sets to make is read here from the request's words and told
  to the drafter; the drafter no longer chooses. Form interrogatories are filled by code on the court's form
  (documents/forms_step.py) where the firm's Document Library holds its own served sets (2026-12-13): a
  request that names them gets them, and one that names no set gets them beside the three only then.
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
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from packs.law_ca.documents.code_checks import paragraphs
from records_contract import matters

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
)

# -- the request's words --------------------------------------------------------------------------------

#: Interrogatories as a word grammar, not a list of phrases (2026-12-13: "form rogs" read as special
#: interrogatories, "Form/Special Interrogatories" lost the form). The noun is "interrogatories" or "rogs";
#: the words that govern it are "form" and "special" ("specially prepared"), alone or coordinated so that
#: they share the one noun ("form and special interrogatories", "Form/Special", "special & form rogs").
#: A compound names the form on its own: "FROGs", "f. rogs", the Judicial Council form's number "DISC-001".
#: The noun with no governing word is special interrogatories, as before.
_ROG_NOUN = r"interrogator(?:y|ies)|rogg?s?"
_ROG_MOD = r"form|special(?:ly)?(?:[\s-]+prepared)?"
_ROG_JOIN = r"\s*(?:/|&|\+|,?\s*\band\b|,?\s*\bor\b|,)\s*"
_ROGS = re.compile(
    rf"(?P<compound>\bf\.?\s?rogg?s?\b|\bdisc[\s-]?0*01\b)"
    rf"|\b(?:(?P<mods>(?:{_ROG_MOD})(?:{_ROG_JOIN}(?:{_ROG_MOD}))*)[\s-]+)?(?:{_ROG_NOUN})\b",
    re.I,
)
#: How a firm names each set in a request (interrogatories are read by ``_ROGS`` first).
_SET_WORDS = {
    SROGS: r"special(?:ly)?(?:[\s-]+prepared)?[\s-]+interrogator(?:y|ies)|s\.?\s?rogg?s?|rogg?s?|interrogator(?:y|ies)",
    RFAS: r"requests?\s+(?:for|to)\s+admi(?:t|ssions?)|rfas?|admissions",
    RFPS: (
        r"requests?\s+for\s+(?:the\s+)?production(?:\s+of\s+documents)?|rfps?|rpds?|rfpo?ds?|document\s+requests?"
        r"|requests?\s+for\s+documents|demands?\s+for\s+(?:inspection|production)"
    ),
}
_SET = re.compile("|".join(f"(?P<{k}>\\b(?:{w})\\b)" for k, w in _SET_WORDS.items()), re.I)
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


def _waived(text: str) -> bool:
    """Whether the request waives the limit: a waiver's words, not kept by a "not", "never" or "within"."""
    return any(not _KEEPS.search(text[max(0, m.start() - 40) : m.start()]) for m in _WAIVER.finditer(text))


@dataclass(frozen=True)
class Bounds:
    """A count the request states: its low end, its high end (either may be open) and its own words."""

    low: int | None
    high: int | None
    quote: str


@dataclass(frozen=True)
class Asked:
    """What code read from the request: the sets to make, their stated counts, and a waiver of the limit."""

    sets: tuple[str, ...]
    named: bool  # the request names a kind of Word set (else, with no form named either, the default sets)
    form: bool  # it names form interrogatories
    counts: dict[str, Bounds]
    untied: Bounds | None  # a count stated with no set word
    waived: bool
    #: It names no set, so it means the default sets, and the firm's library is not ready for the form: the
    #: form was not prepared, and the note says so (documents/forms_step.py).
    form_skipped: bool = False

    @property
    def word_sets(self) -> tuple[str, ...]:
        """The sets the drafter makes in Word: every set but the court's form."""
        return tuple(k for k in self.sets if k in WORD_SETS)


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
    for found in _SET.finditer(text):
        kind = next(k for k in _SET_WORDS if found.group(k))
        if _NOT_A_COUNT.match(text[found.end() :]):
            continue
        before = [m for m in _COUNT_BEFORE.finditer(text, 0, found.start() + 1) if m.end() == found.start()]
        after = _COUNT_AFTER.match(text[found.end() :])
        hit = before[-1] if before else after
        if hit is not None and kind not in out:
            out[kind] = _bounds(hit)
    return out


#: Words in the same clause just before a mention of the form that say it is not wanted: "but not form rogs",
#: "no form interrogatories needed", "we already did FROGs", "without the FROGs" (bug review of #4611).
_FORM_DENIED_BEFORE = re.compile(
    r"\b(?:not|no|never|without|except|excluding|skip(?:ping)?|minus|don'?t|do\s+not|already(?:\s+\w+){0,2})"
    r"(?:\s+(?:the|any|a|our|your|new|more|another))*\s*$",
    re.I,
)
#: Words just after it that say the same: "form rogs were already served", "FROGs are not needed".
_FORM_DENIED_AFTER = re.compile(
    r"^\s*(?:(?:were|was|are|is|have\s+been|has\s+been|went)\s+)?(?:already\s+)?"
    r"(?:served|sent|done|propounded|out\b|not\s+needed|aren'?t\s+needed|unnecessary|not\s+necessary)",
    re.I,
)
#: Where a clause starts, for the words before a mention: a sentence or clause mark, or "but".
_CLAUSE = re.compile(r"[.;:!?\n]|,\s*|\bbut\b", re.I)


def _form_denied(text: str, m: re.Match[str]) -> bool:
    """Whether the words around one mention of the form say it is not wanted (its own clause only)."""
    before = text[max(0, m.start() - 80) : m.start()]
    cut = [c.end() for c in _CLAUSE.finditer(before)]
    clause = before[cut[-1] :] if cut else before
    return bool(_FORM_DENIED_BEFORE.search(clause) or _FORM_DENIED_AFTER.match(text[m.end() : m.end() + 60]))


def _interrogatories(text: str) -> tuple[bool, str]:
    """Whether the words name form interrogatories, and the words with each interrogatories phrase read: a
    phrase that names special interrogatories (or no kind) stands as "special interrogatories", a phrase that
    names only the form is taken out (the form is read here, never as a Word set)."""
    form = False

    def one(m: re.Match[str]) -> str:
        nonlocal form
        mods = (m.group("mods") or "").lower()
        is_form = m.group("compound") is not None or re.search(r"\bform\b", mods) is not None
        if is_form and _form_denied(text, m):
            return " "  # the form, said not to be wanted: neither the form nor a set read from its words
        form = form or is_form
        special = m.group("compound") is None and (not mods or "special" in mods)
        return "special interrogatories" if special else " "

    rest = _ROGS.sub(one, text)
    return form, rest


def default_sets(forms_ready: bool) -> tuple[str, ...]:
    """What a request that names no kind of set means: the three Word sets, and the court's form beside them
    only when the firm's Document Library holds its own served form sets on the current form."""
    return (*DEFAULT_SETS, FROGS) if forms_ready else DEFAULT_SETS


#: A set type as a firm's answer to the kind's choice question may spell it ("form_interrogatories").
_CHOICE_WORDS = re.compile(r"\b(" + "|".join(SETS) + r")\b")


def read(text: str, forms_ready: bool = False) -> Asked:
    """The request's own words (and the firm's answers to an earlier question) as code reads them.
    ``forms_ready``: the firm's Document Library holds its own served form sets on the current form (the
    kind's library step reads it), so a request that names no set means the form too."""
    text = _CHOICE_WORDS.sub(lambda m: NAMES[m.group(1)], text)
    form, rest = _interrogatories(text)
    named = tuple(k for k in _SET_WORDS if any(f.group(k) for f in _SET.finditer(rest)))
    untied = next((_bounds(m) for m in _UNTIED.finditer(rest)), None)
    if named or form:
        sets, skipped = (*named, *((FROGS,) if form else ())), False
    else:
        sets, skipped = default_sets(forms_ready), not forms_ready
    return Asked(sets, bool(named), form, _counts(rest), untied, _waived(rest), skipped)


def words(ask: str, answers: dict[str, str]) -> str:
    """The words every step reads the sets from: the request's own new words (quoted history cut off, as the
    request planner reads them) and the firm's answers to the kind's questions. One home, so the plan and the
    draft never read the sets from different words (2026-12-13: an answered set_unclear was asked again)."""
    return " ".join([matters.new_text(str(ask or "")), *(str(a) for a in answers.values() if a)])


def answered(ask: str, answer: str | None, forms_ready: bool = False) -> Asked:
    """The sets of a request whose firm answered the kind's question of which sets to prepare: the sets its
    answer names replace the request's (version 4 asked it of a request for form interrogatories alone, saying
    they were not prepared, so its answer is the sets wanted); the request's own words with the answer when the
    answer names none. Counts and a waiver are read from both."""
    both = read(words(ask, {"answer": answer or ""}), forms_ready)
    said = read(str(answer or ""), forms_ready)
    if answer and (said.named or said.form):
        return replace(both, sets=said.sets, named=said.named, form=said.form, form_skipped=False)
    return both


def _said(ask: str, answers: dict[str, str], forms_ready: bool = False) -> Asked:
    return read(words(ask, answers), forms_ready)


def _stated(asked: Asked, kind: str) -> Bounds | None:
    """The count the request states for one set: its own, or a count with no set word when one set is made."""
    return asked.counts.get(kind) or (asked.untied if asked.word_sets == (kind,) else None)


def told(ask: str, answers: dict[str, str]) -> str:
    """What code decided from the request, as the drafter is told it."""
    asked = _said(ask, answers)
    word = asked.word_sets
    if not word:
        # The court's form alone makes no Word set: the job files the form with no draft (documents/job.py).
        return (
            "\nThe request asks only for form interrogatories, which code fills on the court's form: make no document."
        )
    lines = ["Code read the request and decided the following; do not decide these yourself."]
    why = "the request names them" if asked.named else "a request that names no kind of set means all three"
    lines.append(f"- Make these sets and no other ({why}): {'; '.join(NAMES[k] for k in word)}.")
    if asked.form:
        lines.append(
            "- The request also names form interrogatories: code fills them on the court's form, so make no "
            "document for them."
        )
    for kind in word:
        b = _stated(asked, kind)
        if b is not None:
            lines.append(
                f'- {NAMES[kind].capitalize()}: the request asks for "{b.quote}". That is the firm\'s word for '
                "this job and overrides any limit in rules.txt."
            )
    if asked.waived:
        lines.append("- The request waives the usual limit on the number of requests: no cap in rules.txt applies.")
    elif not any(_stated(asked, k) for k in word):
        lines.append("- The request states no count: the limits in rules.txt apply.")
    lines.append(
        f"- A set of special interrogatories or requests for admission with more than {STATUTORY_LIMIT} requests "
        "carries the declaration for additional discovery, in the firm's own form, stating that set's count."
    )
    return "\n" + "\n".join(lines)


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


def findings(
    ask: str,
    answers: dict[str, str],
    listed: list[dict[str, Any]],
    documents: list[dict[str, Any]],
    read_doc: Callable[[dict[str, Any]], bytes],
) -> list[dict[str, Any]]:
    """Code's own findings on the sets made: counts, the sets asked for, the declaration, fault admissions.

    A Word file code cannot read is the checker's to read, never a finding here.
    """
    asked = _said(ask, answers)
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
        out += set_findings(file, set_, _stated(asked, set_.kind) or fallback)
        out += placeholder_findings(file, paras) + left_out_findings(file, entry)
        if set_.kind == RFAS:
            out += _fault_findings(file, entry, set_)
        if set_.kind not in asked.sets:
            say = f"The request does not ask for {NAMES[set_.kind]}. Make only the sets it asks for."
            out.append(_finding(file, "set_not_asked", say))
    if every_read:
        for kind in asked.word_sets:
            if kind not in kinds:
                say = f"The request asks for {NAMES[kind]} and no document holds them. Make that set."
                out.append(_finding(None, "set_missing", say))
    return out
