"""The request planner's rules about parties, each a grammar of the legal vocabulary (PR #4611, design D).

records_contract/order.py checks the planner's read and builds the order; these are the rules it calls for
what a pleading's words mean about a party. None depends on a name, a matter or a document: party names always
come from the read and the matter's own records, and every word list here is the law's vocabulary.

* ``doe``: a Doe defendant ("DOES 1 through 50, inclusive", "ROE 3", "MOES 1-10") is never planned, never needs
  an exclusion, never a reply line and never counted in a stated count; a person named Doe ("JANE DOE",
  "DOE, JANE") is an ordinary party, and so is a Doe amendment's true name ("DOE 1 (now known as ACME TOWING)").
* ``roles``: each defendant's roles, a list of ``{"value", "file_id", "page", "quote"}`` from the closed list
  ``ROLES``. A role is kept only when its quote is on its cited page (or runs across one page break, ``spans``)
  and holds a word of that role (``ROLE_WORDS``) that sits with that party's name ("ROE was operating a vehicle
  owned by PARK": ROE drove, PARK owned). Any other is dropped and counted, never a failed check. A v3 read's
  single ``role`` is read as a one-item list.
* ``unsure_of`` and ``holds``: the read's doubts typed by what they are about (``ABOUT``); only a doubt about who
  the parties are (``party``) or one the read could not type (``other``) holds the request.
* ``dismissal``: what a dismissal the read cites shows, in three states. ``dismissed`` on positive evidence of
  a dismissal made: a filed mark on the paper (a stamp's words, a clerk's "Dismissal entered ... on" with its date
  filled in), a court's order dismissing the party, or a letter or email saying it was filed. ``dismissal_unfiled``
  only on positive evidence it is not filed yet (a letter or email saying signed and will be, or has not been,
  filed; a dismissal its own clause makes conditional). ``dismissal_filing_unknown`` otherwise: no filed mark
  found is never proof of unfiled (an e-filed form's stamp is often only an image). A negated sentence ("we will
  not dismiss PARK") is no dismissal.
* ``unfiled_planned``: a party a dismissal shows signed and not filed, or whose dismissal's filing is unknown, is
  left out on a general ask ("every defendant") and planned when the request names that party (``order.only``),
  with the state's note (``NOTES``), never claiming filed or unfiled where the papers do not show it.
* ``spans``: a quote on its cited page, or running from it across one page break onto the next (a caption cut at
  the bottom of page 1), never across two.

Standard library only.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from records_contract import set_names

# -- quotes across a page break ------------------------------------------------------------------------------


def _norm(text: Any) -> str:
    return set_names.norm(str(text or ""))


def spans(pages: list[str] | None, page: Any, quote: Any) -> bool:
    """Whether ``quote`` is printed on page ``page`` (from 1), or starts there and runs across one page break
    onto the next page. A quote found only on the next page, or one needing two breaks, is not."""
    if pages is None or type(page) is not int or not 1 <= page <= len(pages) or not isinstance(quote, str):
        return False
    want = _norm(quote)
    if not want:
        return False
    here = _norm(pages[page - 1])
    if want in here:
        return True
    if page == len(pages):
        return False
    joined = f"{here} {_norm(pages[page])}"
    at = joined.find(want)
    # It must begin on the cited page: a start past the cited page's text is the next page's quote alone.
    return 0 <= at < len(here)


_PARTY_WORD = re.compile(r"(?<![a-z])(?:plaintiffs?|defendants?|petitioners?|respondents?)(?![a-z])")


def caption_thin(page: Any) -> bool:
    """Whether a pleading's first page has a text layer naming neither side ("plaintiff", "defendant",
    "petitioner", "respondent"): its caption box is an image, so the page is read like a scan, its text the
    layer and the reading. A blank page is a scan already, not thin."""
    text = _norm(page)
    return bool(text) and not _PARTY_WORD.search(text)


#: A page whose text layer holds fewer words than this has no usable layer: it is read like a scan, its text
#: the layer and the reading. The court lanes' floor (jobs/matter/readable ``litigation_no_text``) is 25
#: characters, so a layer of 4 to 10 words (a scanned pleading's printed court header and footer over an
#: image body) passed as text and was never asked of a page store or a reader. The jobs runner's own page
#: figures set the line: a full typed page carries 2,000 non-space characters or more (readable
#: ``DRAWN_TEXT_CHARS``), about 330 words; its THIN line is 200 characters, about 33 words. Twenty words is 6% of a
#: full page, above the header-and-footer band of a scan and under the chronology's thin line. A real short page
#: (a signature block) caught by it loses nothing: its layer is kept and a reading only added.
THIN_LAYER_WORDS = 20
#: A word: two letters or more. Pleading-paper margin numbers and other digits are not words.
_LAYER_WORD = re.compile(r"[a-z]{2,}")


def layer_words(page: Any) -> int:
    """How many words a page's text layer holds (``_LAYER_WORD``)."""
    return len(_LAYER_WORD.findall(_norm(page)))


def layer_thin(page: Any) -> bool:
    """Whether a page has a text layer too thin to be its words (fewer than ``THIN_LAYER_WORDS``): read like a
    scan, on any page. A page with no layer at all is a scan already, not thin."""
    text = _norm(page)
    return bool(text) and layer_words(text) < THIN_LAYER_WORDS


def cite_spans(pages_by_file: dict[str, list[str]], cite: Any) -> bool:
    """``spans`` for a cite ``{"file_id", "page", "quote"}`` against the files code read itself."""
    if not isinstance(cite, dict):
        return False
    return spans(pages_by_file.get(str(cite.get("file_id"))), cite.get("page"), cite.get("quote"))


# -- Doe defendants ------------------------------------------------------------------------------------------

#: A fictitiously named defendant: DOE/DOES/ROE/ROES/MOE/MOES with a number or a range ("1 through 50", "1-10",
#: "1 to 25"), "inclusive" and "Defendants" allowed after it, and nothing else. A name with anything more ("JANE
#: DOE", "DOE 1 (now known as ACME TOWING)") is not a Doe designation.
#: A Doe's number: digits, or a number word ("ONE through FIFTY"). A roman numeral ("I through X") only inside a
#: range: alone it would read a person's initials ("DOE, VIC", "MOE LI") as a number.
_WORD_NUM = (
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
    r"seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred)"
    r"(?:[\s-]+(?:one|two|three|four|five|six|seven|eight|nine|hundred))?"
)
_NUM = rf"(?:\d+|{_WORD_NUM})"
_ROMAN = r"(?=[ivxlc])(?:c{0,3}(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3}))"
_DESIGNATION = r"(?:does?|roes?|moes?)"
_RANGE = r"\s*(?:-|through|thru|to|and)\s*"
#: A fictitiously named defendant: DOE/DOES/ROE/ROES/MOE/MOES with a number or a range ("1 through 50", "1-10",
#: "ONE through FIFTY", "DOE 1 through DOE 50", "I through X"), "inclusive" and "Defendants" allowed after it, and
#: nothing else. No comma between the designation and its number: "DOE, JANE" and "ROE, C." are persons. A name
#: with anything more ("JANE DOE", "DOE 1 (now known as ACME TOWING)") is not a Doe designation.
_DOE = re.compile(
    rf"^(?:and\s+)?{_DESIGNATION}\s+(?:{_NUM}(?:{_RANGE}(?:{_DESIGNATION}\s+)?{_NUM})?"
    rf"|{_ROMAN}{_RANGE}(?:{_DESIGNATION}\s+)?{_ROMAN})"
    r"(?:\s*,?\s*inclusive)?(?:\s*,?\s*defendants?)?\s*[.,;]?$"
)


def doe(name: Any) -> bool:
    """Whether a name as printed is only a Doe designation ("DOES 1 through 50, inclusive", "ROE 3", "MOES 1-10").
    A person named Doe ("JANE DOE", "DOE, JANE") and a Doe amendment's true name ("DOE 1 (now known as ACME
    TOWING)") are not."""
    return isinstance(name, str) and bool(_DOE.match(_norm(name)))


def does(names: Iterable[Any]) -> list[str]:
    """The Doe designations among ``names``, in order, each once (as printed)."""
    out: list[str] = []
    for n in names:
        if doe(n) and n not in out:
            out.append(str(n))
    return out


def named(names: Iterable[Any]) -> list[Any]:
    """``names`` less every Doe designation: the parties a check counts, plans and accounts for."""
    return [n for n in names if not doe(n)]


#: The one note line the reply's note carries when the caption names Doe defendants.
DOE_NOTE = "No set was made for the unnamed Doe defendants."


# -- roles ---------------------------------------------------------------------------------------------------

DRIVER, OWNER, EMPLOYER = "driver", "owner", "employer"
#: The closed list of roles a planned party may carry. "Entity" is not a role: it is a kind (person or company).
ROLES = (DRIVER, OWNER, EMPLOYER)
#: The words a role's quote must hold, as the law states each role (the vocabulary, never a party's words).
ROLE_WORDS = {
    OWNER: r"own(?:s|ed|er|ers|ing|ership)?|registered\s+owners?",
    DRIVER: r"dr(?:ive|ives|iver|ivers|iving|iven|ove)|operat(?:e|es|ed|ing|or|ors)",
    # "employment" only inside "course and scope of employment": said of the actor, whose employer is named
    # after it.
    EMPLOYER: r"employ(?:s|ed|er|ers|ing)?|course\s+and\s+scope(?:\s+of\s+(?:his|her|their|its\s+)?\s*(?:employment|agency))?",
}
_ROLE_RE = {r: re.compile(rf"(?<![a-z0-9])(?:{w})(?![a-z0-9])") for r, w in ROLE_WORDS.items()}
#: Passive forms whose party is the one named after "by" ("a vehicle owned by PARK").
_PASSIVE = re.compile(r"^(?:owned|driven|operated|employed)$")
_BY = re.compile(r"^\s*,?\s*(?:by|of)\s+(?:defendants?\s+)?")
#: "course and scope" says the actor's employer is the party named after it ("within the course and scope of
#: employment with ROE HAULING").
_SCOPE = "course and scope"

_FILLER = frozenset("the of a an and inc llc l c corp corporation co company ltd lp llp pc".split())


def _words(name: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", str(name).lower()) if w not in _FILLER]


def _mentions(quote: str, names: list[str]) -> list[tuple[int, int, str]]:
    """Where each party is mentioned in ``quote`` (normalised): its full name (or "SURNAME, GIVEN" given name
    first), longest first so one name inside another is not read twice; then, for a party not found, any word
    of its name no other party shares ("Defendant PARK"). ``(start, end, name)`` in order."""
    taken: list[tuple[int, int, str]] = []

    def free(a: int, b: int) -> bool:
        return all(b <= s or a >= e for s, e, _ in taken)

    spellings: list[tuple[str, str]] = []
    for n in names:
        spellings.append((_norm(n), n))
        parts = [p.strip() for p in str(n).split(",")]
        if len(parts) == 2 and all(parts):
            spellings.append((_norm(f"{parts[1]} {parts[0]}"), n))
    for spelled, n in sorted(spellings, key=lambda s: len(s[0]), reverse=True):
        if not spelled:
            continue
        for m in re.finditer(rf"(?<![a-z0-9]){re.escape(spelled)}(?![a-z0-9])", quote):
            if free(m.start(), m.end()):
                taken.append((m.start(), m.end(), n))
    found = {n for _, _, n in taken}
    for n in names:
        if n in found:
            continue
        others = {w for o in names if o != n for w in _words(o)}
        for w in (w for w in _words(n) if w not in others and len(w) > 1):
            for m in re.finditer(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", quote):
                if free(m.start(), m.end()):
                    taken.append((m.start(), m.end(), n))
    return sorted(taken)


def _whose(at: int, end: int, word: str, quote: str, marks: list[tuple[int, int, str]]) -> str | None:
    """The party a role word at ``at`` sits with: after "by" a passive form's ("owned by PARK"); after "course
    and scope" the next party named; else the party whose mention the word follows (the subject of its clause),
    or, with none before it, the first named after it ("the owner, LEE PARK,")."""
    after = [m for m in marks if m[0] >= end]
    if _PASSIVE.match(word) and after:
        gap = quote[end : after[0][0]]
        if _BY.match(gap) and len(gap.split()) <= 4:
            return after[0][2]
    if word.startswith(_SCOPE):
        return after[0][2] if after else None
    before = [m for m in marks if m[1] <= at]
    if before:
        return before[-1][2]
    return after[0][2] if after else None


def role_holds(role: Any, name: str, quote: Any, names: Iterable[str]) -> bool:
    """Whether ``quote`` holds a word of ``role`` (``ROLE_WORDS``) that sits with ``name`` among the read's
    parties ``names`` (``_whose``)."""
    if role not in _ROLE_RE or not isinstance(quote, str):
        return False
    text = _norm(quote)
    everyone = list(dict.fromkeys([name, *[n for n in names if isinstance(n, str)]]))
    marks = _mentions(text, everyone)
    for m in _ROLE_RE[role].finditer(text):
        word = " ".join(m.group(0).split())
        if _whose(m.start(), m.end(), word, text, marks) == name:
            return True
    return False


def given_roles(d: dict[str, Any]) -> list[Any]:
    """A defendant's roles as the read gave them: ``roles`` (v4, a list), or a v3 read's single ``role`` as a
    one-item list; [] for none."""
    raw = d.get("roles")
    if isinstance(raw, list):
        return list(raw)
    one = d.get("role")
    return [] if one is None else [one]


def roles(d: dict[str, Any], pages_by_file: dict[str, list[str]], names: Iterable[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:  # fmt: skip
    """A defendant's roles kept and dropped. Kept: each ``{"value", "file_id", "page", "quote"}`` whose value is
    on ``ROLES``, whose quote is on its cited page (``spans``) and holds a word of that role sitting with this
    party's name (``role_holds``), once per value. Dropped: every other, as ``{"value", "why"}`` with ``why``
    one of "not_a_role", "quote_not_found", "role_word_missing"; never a failed check."""
    kept: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    everyone = [n for n in names if isinstance(n, str)]
    for r in given_roles(d):
        value = r.get("value") if isinstance(r, dict) else r
        shown = value if isinstance(value, str) else repr(value)
        if not isinstance(r, dict) or value not in ROLES:
            dropped.append({"value": shown, "why": "not_a_role"})
        elif not cite_spans(pages_by_file, r):
            dropped.append({"value": shown, "why": "quote_not_found"})
        elif not role_holds(value, str(d.get("name")), r.get("quote"), everyone):
            dropped.append({"value": shown, "why": "role_word_missing"})
        elif all(k["value"] != value for k in kept):
            kept.append({k: r[k] for k in ("value", "file_id", "page", "quote")})
    return kept, dropped


def role_phrase(values: Iterable[str]) -> str:
    """A party's verified roles as the drafter's brief says them: "the owner and employer"; "" for none."""
    got = [v for v in dict.fromkeys(values) if v in ROLES]
    if not got:
        return ""
    if len(got) == 1:
        return f"the {got[0]}"
    return "the " + ", ".join(got[:-1]) + f" and {got[-1]}"


# -- typed doubts --------------------------------------------------------------------------------------------

#: What a doubt in the read's ``unsure`` may be about.
ABOUT = ("party", "role", "doe", "dismissal", "caption", "other")
#: The doubts that hold the request: who the parties are, or a doubt the read could not type.
HOLDING = ("party", "other")


def unsure_of(raw: Any) -> list[dict[str, str]]:
    """The read's doubts, each ``{"about", "text"}``: a plain string, an entry with no ``about`` or one off
    ``ABOUT``, is ``other``. A list that is not a list is one doubt of its own."""
    if raw is None:
        return []
    items = raw if isinstance(raw, list) else [raw]
    out = []
    for x in items:
        if isinstance(x, dict):
            about = str(x.get("about") or "").strip().lower()
            out.append({"about": about if about in ABOUT else "other", "text": str(x.get("text") or "")})
        elif isinstance(x, str) and not x.strip():
            continue
        else:
            out.append({"about": "other", "text": str(x)})
    return out


def holds(raw: Any) -> bool:
    """Whether the read's doubts hold the request: any about who the parties are, or any it could not type."""
    return any(u["about"] in HOLDING for u in unsure_of(raw))


# -- dismissals ----------------------------------------------------------------------------------------------

DISMISSED, UNFILED, FILED_UNKNOWN = "dismissed", "dismissal_unfiled", "dismissal_filing_unknown"
_DISMISS = re.compile(r"(?<![a-z0-9])dismiss(?:al|als|ed|es|ing)?(?![a-z0-9])")
#: A date as a clerk or a stamp writes it: 10/01/2026, 10-1-26, October 1, 2026, 1 Oct 2026.
_DATE = (
    r"(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?"
    r"\s+\d{4}|\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{4})"
)
#: A court's mark that a paper was filed, as a stamp or the court prints it: an endorsed or electronically filed
#: stamp, a conformed copy, "FILED" with the court or a date beside it.
_STAMP = re.compile(
    rf"(?<![a-z0-9])(?:endorsed(?:\s*-?\s*filed)?|electronically\s+filed|e-?filed|conformed(?:\s+copy)?|"
    rf"filed\s*:?\s*(?:superior\s+court|clerk|{_DATE}))(?![a-z0-9])"
)
#: The clerk's line of a request for dismissal, counted only when the clerk filled in its date: "Dismissal entered
#: as requested on (date): 10/01/2026". The printed blank line is never a mark.
_ENTERED = re.compile(rf"(?<![a-z0-9])entered(?:\s+as\s+requested)?(?:\s+on)?\s*(?:\(date\))?\s*:?\s*{_DATE}")
#: A court's order that the action against a party is dismissed: a dismissal made, filed or not.
_ORDERED = re.compile(
    r"(?<![a-z0-9])(?:court\s+orders|it\s+is\s+(?:hereby\s+)?ordered|so\s+ordered|ordered\s+that)(?![a-z0-9])"
)
#: Words that, before a dismissal word in its clause, say no dismissal is made ("we will not dismiss").
_NEGATOR = re.compile(
    r"(?<![a-z0-9])(?:not|no|never|neither|nor|without|won't|wont|don't|dont|doesn't|didn't|isn't|aren't|"
    r"wasn't|cannot|can't|declined?|refuse[sd]?|refusing|rather\s+than|instead\s+of)(?![a-z0-9])"
)
#: A dismissal yet to be made, in the clause that dismisses: a modal or future before the dismissal word, or a
#: condition after it ("will be dismissed if he signs"). Words in another clause ("After hearing, the Court
#: ORDERS ...") are not its condition.
_YET = re.compile(
    r"(?<![a-z0-9])(?:will|would|shall|should|to\s+be|going\s+to|plan|intend|expect|agree[sd]?\s+to)(?![a-z0-9])"
)
_IF = re.compile(
    r"(?<![a-z0-9])(?:if|unless|once|upon|provided|when|after|until|contingent|subject\s+to|in\s+exchange)(?![a-z0-9])"
)
#: Words that say a dismissal was filed (a letter or an email's own account): "the conformed dismissal, filed
#: today", "has been filed", "was entered".
_SAYS_FILED = re.compile(
    r"(?<![a-z0-9])(?:conformed|(?:has|have|had|was|were)\s+(?:been\s+)?(?:filed|entered)|filed\s+(?:today|yesterday|on|it|the|this))(?![a-z0-9])"
)
#: Words that say a signed dismissal is not filed yet: "will file it", "not yet filed", "to be filed".
_SAYS_UNFILED = re.compile(
    r"(?<![a-z0-9])(?:will\s+(?:be\s+)?file[d]?|(?:not|yet\s+to\s+be|to\s+be)\s+(?:yet\s+)?filed|has\s+not\s+been\s+filed|"
    r"hasn't\s+been\s+filed|once\s+(?:it\s+is\s+)?filed|before\s+(?:we\s+)?fil(?:e|ing)|plan\s+to\s+file|going\s+to\s+file)(?![a-z0-9])"
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Za-z(\"'])|\n{2,}")
_CLAUSE = re.compile(r";|,\s*(?:but|however|although|though|while)\b|\bbut\b|\bhowever\b")
_PART = re.compile(r"[,;:]|\bbut\b|\bhowever\b")


def _sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE.split(" ".join(str(text or "").split())) if s.strip()]


def _clause_before(sentence: str, at: int) -> str:
    """The words of ``sentence`` from the start of the clause holding offset ``at`` up to it."""
    head = sentence[:at]
    cuts = [m.end() for m in _CLAUSE.finditer(head)]
    return head[cuts[-1] :] if cuts else head


def _dismissal_sentences(text: str, name: str) -> list[str]:
    """The sentences of ``text`` holding a dismissal word, nearest the party's name first (the name in the same
    sentence), all lower case and normalised."""
    sents = [_norm(s) for s in _sentences(text)]
    hits = [s for s in sents if _DISMISS.search(s)]
    spelled = [_norm(n) for n in (name, *_reversed(name))]
    with_name = [s for s in hits if any(sp and sp in s for sp in spelled) or _word_hit(s, name)]
    return with_name or hits


def _reversed(name: str) -> list[str]:
    parts = [p.strip() for p in str(name).split(",")]
    return [f"{parts[1]} {parts[0]}"] if len(parts) == 2 and all(parts) else []


def _word_hit(text: str, name: str) -> bool:
    words = _words(name)
    return bool(words) and all(re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", text) for w in words)


def negated(sentence: str) -> bool:
    """Whether every dismissal word in ``sentence`` is governed by a negator in its own clause ("we will not
    dismiss PARK"; "no dismissal has been filed")."""
    s = _norm(sentence)
    found = list(_DISMISS.finditer(s))
    return bool(found) and all(_NEGATOR.search(_clause_before(s, m.start())) for m in found)


def ordered(sentence: str) -> bool:
    """Whether a sentence is a court's order that dismisses ("the Court ORDERS that the action against X is
    dismissed")."""
    s = _norm(sentence)
    return bool(_ORDERED.search(s)) and bool(_DISMISS.search(s))


def conditional(sentence: str) -> bool:
    """Whether the clause of a sentence that dismisses speaks of a dismissal yet to be made: a modal or future
    before the dismissal word ("will be dismissed"), or a condition after it ("dismissed if he signs"). A court's
    order's own "shall be dismissed" is an order, not a promise."""
    s = _norm(sentence)
    for m in _DISMISS.finditer(s):
        cuts = [p.end() for p in _PART.finditer(s, 0, m.start())]
        start = cuts[-1] if cuts else 0
        nxt = _PART.search(s, m.end())
        before, after = s[start : m.start()], s[m.end() : nxt.start() if nxt else len(s)]
        if (_YET.search(before) and not ordered(s)) or _IF.search(after):
            return True
    return False


def _in_file(quote: str, pages: list[str]) -> int | None:
    """The page (from 1) ``quote`` is printed on, or starts on across one page break; None when it is not."""
    for n in range(1, len(pages) + 1):
        if spans(pages, n, quote):
            return n
    return None


def _clean(found: re.Match[str], text: str) -> bool:
    """A filed mark not negated nor yet to come in its own clause ("not yet filed", "will be filed")."""
    head = text[: found.start()]
    cuts = [m.end() for m in re.finditer(r"[.;:()\n]|,\s*(?:but|however)\b", head)]
    # Only the few words just before the mark, in its own part: a form's printed "(To be completed by clerk)"
    # elsewhere on the page is not the mark's.
    before = " ".join(head[cuts[-1] if cuts else 0 :].split()[-5:])
    return (
        not _NEGATOR.search(before)
        and not _YET.search(before)
        and not re.search(r"(?<![a-z0-9])yet(?![a-z0-9])", before)
    )


def _stamped(text: str) -> bool:
    """A court's filed mark in ``text`` (normalised): a stamp, or the clerk's dismissal line with its date."""
    return any(_clean(m, text) for m in _STAMP.finditer(text)) or bool(_ENTERED.search(text))


def _filed_mark(cite: dict[str, Any], pages: list[str]) -> bool:
    """A filed mark on a paper: the read's ``filed_quote`` printed in the file and holding a mark (a clerk's
    "Dismissal entered ... on" only with the date filled in after it, read from the page), or a mark code finds
    on any page of the file itself."""
    quote = cite.get("filed_quote")
    if isinstance(quote, str) and _norm(quote):
        n = _in_file(quote, pages)
        if n is not None:
            here = _norm(" ".join(pages[n - 1 : n + 1]))
            q = _norm(quote)
            at = here.find(q)
            window = here[at : at + len(q) + 40] if at >= 0 else q
            if _stamped(q) or _stamped(window):
                return True
    return any(_stamped(_norm(p)) for p in pages)


def _account(text: str) -> str | None:
    """What a letter's or an email's own words say of a dismissal's filing: ``DISMISSED`` (it says filed),
    ``UNFILED`` (it says signed and will be, or has not been, filed), or None (it says neither)."""
    s = _norm(text)
    if _SAYS_UNFILED.search(s):
        return UNFILED
    if any(_clean(m, s) for m in _SAYS_FILED.finditer(s)):
        return DISMISSED
    return None


def filed_mark_in(page: Any) -> bool:
    """Whether a page's text holds a court's filed mark (a stamp's words, a clerk's dismissal line with its
    date)."""
    return _stamped(_norm(page))


def unstamped_dismissal(page: Any) -> bool:
    """A dismissal paper's page whose text layer holds a dismissal word and no filed mark: its stamp may be only
    an image, so the page is read like a scan (its text the layer and the reading)."""
    text = _norm(page)
    return bool(text) and bool(_DISMISS.search(text)) and not _stamped(text)


def dismissal(cite: Any, pages_by_file: dict[str, list[str]], name: str, email_ids: Iterable[str] = ()) -> str | None:  # fmt: skip
    """What a dismissal the read cites for ``name`` shows, in three states (None when it shows no dismissal of
    that party: the quote is not on its page, holds no dismissal word or not the party's name, or is negated):

    * ``DISMISSED`` on positive evidence of a dismissal made: a filed mark on the paper (a stamp's words, a
      clerk's "Dismissal entered ... on" with its date filled in, an endorsed or conformed copy), a court's order
      that the action against the party is dismissed, or a letter or email saying it was filed;
    * ``UNFILED`` only on positive evidence it is not filed yet: a letter or email saying it is signed and will
      be or has not been filed, or a dismissal the clause itself makes conditional;
    * ``FILED_UNKNOWN`` otherwise: a request for dismissal in the file whose filing the papers do not show (an
      e-filed form whose stamp is only an image). Never claimed filed or unfiled.

    ``cite``: ``{"file_id", "page", "quote", "filed_quote"?}``; ``email_ids``: the file ids that are saved emails
    (correspondence: its own words say what was filed)."""
    if not cite_spans(pages_by_file, cite):
        return None
    pages = pages_by_file[str(cite["file_id"])]
    page = pages[int(cite["page"]) - 1]
    quote = _norm(cite.get("quote"))
    if not _DISMISS.search(quote):
        return None
    # The party's name must be in the quote, or in the dismissal sentence of the cited page the quote is in.
    sentences = [s for s in _dismissal_sentences(page, name) if quote in s or s in quote]
    in_quote = any(sp and sp in quote for sp in (_norm(name), *map(_norm, _reversed(name)))) or _word_hit(quote, name)
    if not in_quote and not any(_word_hit(s, name) for s in sentences):
        return None
    told = sentences or [quote]
    if all(negated(s) for s in told):
        return None
    if str(cite["file_id"]) in {str(e) for e in email_ids}:
        said = next((a for a in (_account(s) for s in told) if a), None) or _account(page)
        if said is not None:
            return said
        return UNFILED if any(conditional(s) for s in told) else FILED_UNKNOWN
    # A filed mark first: a paper the court filed shows a dismissal made, whatever its wording ("shall be
    # dismissed", "after hearing"). A court's order dismissing the party is made too. Only then can the wording
    # of the clause that dismisses show one yet to come; anything else is unknown, never unfiled.
    if _filed_mark(cite, pages) or any(ordered(s) for s in told):
        return DISMISSED
    if conditional(quote) or _says_unfiled_beside(page):
        return UNFILED
    return FILED_UNKNOWN


def _says_unfiled_beside(page: str) -> bool:
    """A letter's own words, in a sentence that dismisses or the one after it, that the dismissal is signed and
    not filed yet ("Attached is the dismissal, signed by both sides. We will file it once ...")."""
    sents = [_norm(s) for s in _sentences(page)]
    near = {i + d for i, s in enumerate(sents) if _DISMISS.search(s) for d in (0, 1) if i + d < len(sents)}
    return any(_account(sents[i]) == UNFILED for i in sorted(near))


def unfiled_planned(name: str, scope_parties: Any, defendants: Iterable[str]) -> bool:
    """Whether a party a dismissal shows signed and not filed is planned (with a note): only when the request
    names that party itself, a scope name picking exactly that one party (records_contract.order ``only``). A
    general ask ("every defendant", "all defendants still in the action") leaves it out."""
    from records_contract import order  # order calls this module: imported here, not at load

    if not isinstance(scope_parties, list):
        return False
    everyone = [n for n in defendants if isinstance(n, str)]
    return any(order.only(s, everyone) == name for s in scope_parties if isinstance(s, str))


#: The note line for a party planned though a dismissal of it appears signed and not filed.
UNFILED_NOTE = "A dismissal of {name} appears signed and not yet filed; a set was made because your request names them."
#: The note line for a party planned though a request for dismissal of it is in the file, its filing unknown.
FILED_UNKNOWN_NOTE = "A request for dismissal of {name} appears in the file; whether it was filed could not be confirmed from the papers."
#: The note line for each dismissal state that plans a party the request names.
NOTES = {UNFILED: UNFILED_NOTE, FILED_UNKNOWN: FILED_UNKNOWN_NOTE}


__all__ = [
    "ABOUT",
    "DISMISSED",
    "FILED_UNKNOWN",
    "FILED_UNKNOWN_NOTE",
    "NOTES",
    "DOE_NOTE",
    "DRIVER",
    "EMPLOYER",
    "HOLDING",
    "OWNER",
    "ROLES",
    "ROLE_WORDS",
    "UNFILED",
    "UNFILED_NOTE",
    "THIN_LAYER_WORDS",
    "caption_thin",
    "layer_thin",
    "layer_words",
    "cite_spans",
    "conditional",
    "dismissal",
    "doe",
    "filed_mark_in",
    "does",
    "given_roles",
    "holds",
    "named",
    "negated",
    "ordered",
    "role_holds",
    "role_phrase",
    "roles",
    "spans",
    "unfiled_planned",
    "unstamped_dismissal",
    "unsure_of",
]
