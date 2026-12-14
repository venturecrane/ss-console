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
#: stamp, a conformed copy, "FILED" with the court (its county's name may stand before it: "FILED <county> COUNTY
#: SUPERIOR COURT"), the clerk or a date beside it.
_STAMP = re.compile(
    rf"(?<![a-z0-9])(?:endorsed(?:\s*-?\s*filed)?|electronically\s+filed|e-?filed|conformed(?:\s+copy)?|"
    rf"filed\s*:?\s*(?:(?:[a-z][a-z.'-]*\s+){{0,3}}?county\s+superior\s+court|superior\s+court|clerk|{_DATE}))"
    rf"(?![a-z0-9])"
)
#: The clerk's line of a request for dismissal, counted only when the clerk filled in its date: "Dismissal entered
#: as requested on (date): 10/01/2026". The printed blank line is never a mark.
_ENTERED = re.compile(rf"(?<![a-z0-9])entered(?:\s+as\s+requested)?(?:\s+on)?\s*(?:\(date\))?\s*:?\s*{_DATE}")
#: A signature or entry as printed: a date filled in, or an electronic signature ("/s/"). A blank line
#: ("Dated: ________") is never one.
_SIGNED = re.compile(rf"{_DATE}|/s/")
#: What a dismissal is, as both reads name it (the second read's ``act``): a clerk's request for dismissal, or a
#: court's order. ``none``: the cited words dismiss nobody as an act done.
REQUEST, ORDER, NO_ACT = "request_for_dismissal", "court_order", "none"
#: What read A says a correspondence's words say of a dismissal's filing (its ``effect``).
SAID_NOT_FILED = "filed_said_no"


def _stamped(text: str) -> bool:
    """A court's filed mark in ``text`` (normalised): a stamp's words, or the clerk's dismissal line with its date."""
    return bool(_STAMP.search(text)) or bool(_ENTERED.search(text))


def _in_file(quote: str, pages: list[str]) -> int | None:
    """The page (from 1) ``quote`` is printed on, or starts on across one page break; None when it is not."""
    for n in range(1, len(pages) + 1):
        if spans(pages, n, quote):
            return n
    return None


def _mark(quote: Any, pages: list[str]) -> bool:
    """A read's filed mark: printed verbatim in that file, and a stamp's words or the clerk's dated line."""
    return (
        isinstance(quote, str) and bool(_norm(quote)) and _in_file(quote, pages) is not None and _stamped(_norm(quote))
    )


def filed_mark_in(page: Any) -> bool:
    """Whether a page's text holds a court's filed mark (a stamp's words, a clerk's dismissal line with its
    date)."""
    return _stamped(_norm(page))


def unstamped_dismissal(page: Any) -> bool:
    """A dismissal paper's page whose text layer holds a dismissal word and no filed mark: its stamp may be only
    an image, so the page is read like a scan (its text the layer and the reading)."""
    text = _norm(page)
    return bool(text) and bool(_DISMISS.search(text)) and not _stamped(text)


def _names(quote: str, name: str) -> bool:
    """Whether a quote (normalised) holds the party's name, as printed, given name first, or every word of it."""
    return any(sp and sp in quote for sp in (_norm(name), *map(_norm, _reversed(name)))) or _word_hit(quote, name)


def _reversed(name: str) -> list[str]:
    parts = [p.strip() for p in str(name).split(",")]
    return [f"{parts[1]} {parts[0]}"] if len(parts) == 2 and all(parts) else []


def _word_hit(text: str, name: str) -> bool:
    words = _words(name)
    return bool(words) and all(re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", text) for w in words)


def _span(text: str, quote: str) -> tuple[int, int] | None:
    at = text.find(quote)
    return (at, at + len(quote)) if quote and at >= 0 else None


def _overlap(page_text: str, a: str, b: str) -> bool:
    """Whether the two reads' quotes stand on the same words of the page (normalised): one inside the other, or
    sharing a run of it."""
    sa, sb = _span(page_text, a), _span(page_text, b)
    return sa is not None and sb is not None and sa[0] < sb[1] and sb[0] < sa[1]


def _second_quote(second: dict[str, Any], pages: list[str], page: int, name: str) -> str | None:
    """The second read's dismissing sentence, normalised, when it is printed on the cited page or the next one and
    holds a dismissal word and the party's name; None otherwise."""
    quote = _norm(second.get("quote"))
    here = _norm(" ".join(pages[page - 1 : page + 1]))
    if not quote or quote not in here or not _DISMISS.search(quote) or not _names(quote, name):
        return None
    return quote


def _signed(cite: dict[str, Any], second: dict[str, Any], pages: list[str]) -> bool:
    """Both reads say the order is signed, each quoting the signing or entry words verbatim in the file, and each
    quote holds a filled date or an electronic signature (a blank "Dated: ____" line never does)."""
    quotes = (cite.get("signed_quote"), second.get("signed_quote"))
    return all(
        isinstance(q, str) and _in_file(q, pages) is not None and _SIGNED.search(_norm(q)) is not None for q in quotes
    )


def dismissal(
    cite: Any, pages_by_file: dict[str, list[str]], name: str, second: Any, email_ids: Iterable[str] = ()
) -> str | None:
    """What a dismissal read A cites for ``name`` shows, once a second read, blind to A's quote, has read the cited
    page and the next one (2026-12-13, the two-read design of #4611). Code checks only what code checks reliably:
    quotes verbatim, a dismissal word and the party's name in each, the two quotes on the same words, a filed mark
    verbatim in the file and in the stamp grammar, signing words with a date or "/s/". What the words mean (a
    motion denied, a promise, an unsigned proposed order) is the reads'.

    * None: no dismissal of that party. A's quote is not on its page, or holds no dismissal word or not the
      party's name; or the second read finds no sentence that dismisses the party as an act done (``act`` none
      or no quote: the claim is dropped, the party planned, no note).
    * ``DISMISSED``: both reads name the same act on the same words, and its filing is verified: a clerk's
      request for dismissal with a filed mark (the clerk's dated entry, a stamp); a court's order only when both
      reads also quote it signed, and a filed mark verifies. A stamp alone on an order is not enough.
    * ``UNFILED``: the same, unverified as filed, and read A says the words say it is not filed (``effect``
      ``filed_said_no``, a letter or an email's own words).
    * ``FILED_UNKNOWN``: anything less (no second read, a second read whose quote is not printed there or not on
      A's words, the reads naming different acts, no verified mark): planned with the "could not be confirmed"
      note, never claimed filed or unfiled.

    ``cite``: read A's entry ``{"file_id", "page", "quote", "filed_quote"?, "act"?, "effect"?, "signed_quote"?}``;
    ``second``: the second read ``{"quote", "act", "signed_quote", "filed_quote"}`` or None; ``email_ids``: the file
    ids that are saved emails (no court mark is ever read from one)."""
    if not cite_spans(pages_by_file, cite):
        return None
    pages = pages_by_file[str(cite["file_id"])]
    quote = _norm(cite.get("quote"))
    if not _DISMISS.search(quote) or not _names(quote, name):
        return None
    if not isinstance(second, dict):
        return FILED_UNKNOWN
    if second.get("act") == NO_ACT or not _norm(second.get("quote")):
        return None
    page = int(cite["page"])
    other = _second_quote(second, pages, page, name)
    here = _norm(" ".join(pages[page - 1 : page + 1]))
    act = second.get("act")
    if other is None or not _overlap(here, quote, other) or act not in (REQUEST, ORDER) or cite.get("act") != act:
        return FILED_UNKNOWN
    email = str(cite["file_id"]) in {str(e) for e in email_ids}
    marked = not email and any(_mark(q, pages) for q in (cite.get("filed_quote"), second.get("filed_quote")))
    if marked and (act == REQUEST or _signed(cite, second, pages)):
        return DISMISSED
    return UNFILED if cite.get("effect") == SAID_NOT_FILED else FILED_UNKNOWN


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
#: The note line for a party planned though a read claimed a dismissal of it that was not confirmed: it states only
#: what holds in every such case (one read's claim, a request or a court order, filed or not), never what was found.
FILED_UNKNOWN_NOTE = (
    "A possible dismissal of {name} was found in the file and could not be confirmed, so sets were prepared for {name}."
)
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
    "dismissal",
    "NO_ACT",
    "ORDER",
    "REQUEST",
    "SAID_NOT_FILED",
    "doe",
    "filed_mark_in",
    "does",
    "given_roles",
    "holds",
    "named",
    "role_holds",
    "role_phrase",
    "roles",
    "spans",
    "unfiled_planned",
    "unstamped_dismissal",
    "unsure_of",
]
