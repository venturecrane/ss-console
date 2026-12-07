"""The pure checks of `visit_check` ($0, no I/O): values, negations, citations,
fabrication and coverage (plan chron-visit-first, step 4).

Salvaged from ``visit_once_check``: ``prep`` puts dates, times and thousands in
one spelling so a value is compared, never its spelling; ``number_keys`` and
``key_pool`` are the values a text states outside its citations.

* ``fabrication(entry_paras, pages)``: per paragraph, a number on no cited
  page (``widen_to`` the other kept pages printing its labelled clinical
  value, else the first kept page whose numbers hold it; in a residual entry a
  full date, and only a date, widens to the nearest page of the cited page's own
  file and residual request, ``near``), a negation whose object words share no negated sentence on a
  cited page (a word the sentence's label or the heading before it names counts: "Eyes: negative
  for itching" states "no eye itching"), a positive finding the cited pages state only negated (an
  instruction or a code's description on the page is no finding), and a citation of a page not
  given. An entry sentence holding a code's description is read for numbers only.
* ``coverage(entry_text, sections)``: the clinical values, drug names and
  negated findings the sections state and the entry does not; grid lines and
  home-medication lists are never items.

How a negation is read (cue, scope, object key, which ones coverage counts,
wrapped lines, OCR spaces) is ``visit_check_negation``. ``prep`` also drops
phone and fax numbers, closes up a slash between numbers ("6 /10" = "6/10"), reads a
score "6 of 10" as "6/10", spells a spinal level one way ("C6-7" = "C67" = "C6 7")
and mends "y ear"; a clock time matches on a 12-hour dial (``same_time``); one
bracket may hold several citations split at ";".

A number on no page holds (``number``) only when it is a labelled clinical
value (a vital, a pain score, a lab or a dose, ``values.clinical_values``)
or a date. Any other (a count, minutes, a code, a grade, a time) is
``bare_number``, reported. Before a number is "on no page", each page is
read again with the spaces and punctuation between digit groups taken out
(``fused``), so a number whose table column ran into the next one in the
page text (minutes into a code, "5/5" into "4/5") is still found, at a
digit boundary on one side. A held value is never looked for so: a changed
vital or dose digit must still fail.

A paragraph whose every cited page is a text layer of glyph codes (few
words, most letters scattered outside words; the writer read it from the page
image) cannot be judged by code: each of its numbers is ``unread_page``,
reported, never held.

Not seen, by design: a change of wording with no number, negation, value or
drug in it. That rests on the single request reading every print.
"""

from __future__ import annotations

import re
from typing import Any, Hashable, Iterable, Mapping

from ..medchron.update.values import clinical_values, fact_number_list, fact_numbers, norm_number
from ..medchron.visits.signals import date_spans
from . import visit_check_negation as N
from .visit_check_negation import NEGATION as NEGATION, content as content, stem as stem

Key = tuple[Hashable, int]

# ---- values in one spelling (salvaged from visit_once_check) ----------------------
_MONTH_NAMES = (("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"), ("may",),
                ("jun", "june"), ("jul", "july"), ("aug", "august"), ("sep", "sept", "september"),
                ("oct", "october"), ("nov", "november"), ("dec", "december"))  # fmt: skip
MONTHS = {m: i for i, names in enumerate(_MONTH_NAMES, 1) for m in names}
_MON = "|".join(sorted(MONTHS, key=len, reverse=True))
_MDY_NAME = re.compile(rf"\b({_MON})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I)
_DMY_NAME = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MON})\.?,?\s+(\d{{4}})\b", re.I)
_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_DASHED = re.compile(r"\b(\d{1,2})-(\d{1,2})-(\d{2}|\d{4})\b")
_THOUSANDS = re.compile(r"(?<![\d.,/:])(\d{1,3})((?:,\d{3})+)(?![\d,])")
CITES = re.compile(r"\((?:Exhibit \d+[^()]*|FILE:[^()]*)\)")
FILE_CITE = re.compile(r"\(FILE:\s*((?:(?!,\s*p\.).)+?)((?:,\s*p\.\s*[0-9,\s\-]+)+)\)")
EX_CITE = re.compile(r"\(Exhibit (\d+)(?:\s*-\s*p\.\s*([0-9,\s\-]+?))?\s*\)")
TRAILING_CITES = re.compile(r"(?:\s*" + CITES.pattern + r")+\.?\s*$")

#: The negation cues read in a sentence (any cue, forward or backward, ``visit_check_negation``).
NEG_CUE = re.compile(r"(?i)(?<![\w/])(?:ruled? out|rules out|r/o|negative for|free of|"
                     + "|".join(sorted(NEGATION, key=len, reverse=True)) + r")(?![\w/])")  # fmt: skip
#: A phone or fax number: never a clinical number.
_PHONE = re.compile(r"(?i)(?<![\d/.])(?:\+?1[\s.-]?)?(?:\(\d{3}\)\s*\d{3}[\s.-]?\d{4}|\d{3}[.-]\d{3}[.-]\d{4})(?![\d/])|"
                    r"\b(?:phone|fax|tel|ph|cell)\b\W{0,4}\d{10}\b")  # fmt: skip
#: A spinal level in any spelling ("C6-7", "C6-C7", "C67", "C6 7", "L5-S1"): one spelling.
_LEVEL = re.compile(r"(?<![A-Za-z0-9])([CTL])(\d{1,2})\s?[-\u2013/]?\s?([CTLS]?)(\d{1,2})(?!\d)", re.I)
#: Run first: "C67" (two single digits run together) before the spaced spellings.
_LEVEL_RUN = re.compile(r"(?<![A-Za-z0-9])([CTL])(\d)()(\d)(?![\d.])", re.I)
_NEXT = {"C": "T", "T": "L", "L": "S"}
_LAST = {"C": 7, "T": 12, "L": 5}
#: OCR's space inside a word a number sits beside ("67 y ear old").
_OCR_YEAR = re.compile(r"(?i)\b(y)\s+(ears?)\b")


def _level(m: re.Match[str]) -> str:
    a, b = m.group(1).upper(), (m.group(3) or m.group(1)).upper()
    n1, n2 = int(m.group(2)), int(m.group(4))
    if (b == a and n2 == n1 + 1) or (b == _NEXT.get(a) and n1 == _LAST.get(a) and n2 == 1):
        return f"{a}{n1}-{b}{n2}"
    return m.group(0)


#: Spaces around a slash between two numbers ("6 /10", "128 / 84"): one value, printed loosely.
_SLASH = re.compile(r"(?<=\d)[ \t]*/[ \t]*(?=\d)")
#: A score out of ten in words ("6 of 10", "6 out of 10"): the same value as "6/10".
_OUT_OF_TEN = re.compile(r"(?i)\b(\d{1,2})\s+(?:out\s+)?of\s+10\b(?![./]?\d)")
#: A comma between two numbers with no space, not a thousands separator ("68,21", "Sep 5,2024").
_BARE_COMMA = re.compile(r"(?<=\d),(?=\d)(?!\d{3}(?!\d))")
#: Two table cells printed with no space between them (2026-12-05): a date's year run into the next
#: date ("Oct 09, 2024Sep 05, 2024", "10/09/202409/05/2024"), or a score out of ten run into the next
#: ("-3/107/10"). Read as one number, a true value is "on no page"; set apart, each is itself.
_GLUED_YEAR = re.compile(
    r"(\b\d{1,2}/\d{1,2}/\d{4}(?=\d)|\b[A-Z][a-z]{2,8}\.? \d{1,2}, \d{4}(?=\d)|\d{4}(?=[A-Z][a-z]{2,8}\.? \d))"
)
_GLUED_TEN = re.compile(r"(?<=\d/10)(?=\d{1,2}/10(?:\b|\d{1,2}/10))")


def unglue(t: str) -> str:
    """Adjacent table cells set apart (``_GLUED_YEAR``, ``_GLUED_TEN``): two dates, a date and the
    number printed after it, and two or more n/10 scores in a run."""
    return _GLUED_TEN.sub(" ", _GLUED_YEAR.sub(r"\1 ", t))


def _dates(t: str) -> str:
    """Every date the cut reads (``visits.signals``), in one spelling (m/d/yyyy), a time
    glued to its year set apart."""
    out, at = [], 0
    for a, b, iso in date_spans(t):
        if a >= at:
            y, m, d = iso.split("-")
            out += [t[at:a], f"{int(m)}/{int(d)}/{y}", " " * t[b : b + 1].isdigit()]
            at = b
    return "".join([*out, t[at:]])


def prep(text: str, *, v1: bool = False) -> str:
    """Citations out; dates in one spelling (m/d/yyyy); thousands separators out. Not `v1`
    (the spelling ``facts_check`` keeps): a slash between numbers closed up, a score "of 10"
    as "/10", a bare comma between numbers spaced, glued table cells set apart, and every date the cut reads."""
    t = CITES.sub(" ", text or "")
    t = _PHONE.sub(" ", t)
    if not v1:
        t = _dates(_BARE_COMMA.sub(", ", _OUT_OF_TEN.sub(r"\1/10", unglue(_SLASH.sub("/", t)))))
    t = _LEVEL.sub(_level, _LEVEL_RUN.sub(_level, _OCR_YEAR.sub(r"\1\2", t)))
    t = _MDY_NAME.sub(lambda m: f"{MONTHS[m.group(1).lower()]}/{int(m.group(2))}/{m.group(3)}", t)
    t = _DMY_NAME.sub(lambda m: f"{MONTHS[m.group(2).lower()]}/{int(m.group(1))}/{m.group(3)}", t)
    t = _ISO.sub(lambda m: f"{int(m.group(2))}/{int(m.group(3))}/{m.group(1)}", t)
    t = _DASHED.sub(lambda m: f"{int(m.group(1))}/{int(m.group(2))}/{m.group(3)}", t)
    return _THOUSANDS.sub(lambda m: m.group(1) + m.group(2).replace(",", ""), t)


def key_of(tok: str) -> str:
    """A time keys as ``t HH:MM`` (AM/PM resolved when stated), never as a number."""
    m = re.fullmatch(r"t24 (\d{2}):(\d{2}(?::\d{2})?)", tok)
    if m:
        return f"t {int(m.group(1)):02d}:{m.group(2)}"
    m = re.fullmatch(r"t12 (\d{1,2}):(\d{2}(?::\d{2})?)([ap])m", tok)
    if m:
        return f"t {int(m.group(1)) % 12 + (12 if m.group(3) == 'p' else 0):02d}:{m.group(2)}"
    m = re.fullmatch(r"t\? (\d{1,2}):(\d{2}(?::\d{2})?)", tok)
    return f"t {int(m.group(1)):02d}:{m.group(2)}" if m else tok


def number_keys(text: str, *, v1: bool = False) -> list[str]:
    """The values `text` states outside its citations, one key each (``prep``'s `v1`)."""
    return sorted({key_of(t) for t in fact_numbers(prep(text, v1=v1))})


def key_pool(text: str) -> set[str]:
    return {key_of(t) for t in fact_number_list(prep(text))}


def same_time(k: str) -> set[str]:
    """A value's spellings as a clock time on a 12-hour dial: "t 20:15", "t 08:15",
    "8:15 pm" and a bare "2015" or "0815" are one time; any other value is itself."""
    m = re.fullmatch(r"t (\d{2}):(\d{2}(?::\d{2})?)", k) or re.fullmatch(r"(\d{1,2})(\d{2})", k)
    if not m or int(m.group(1)) > 23 or int(m.group(2)[:2]) > 59:
        return {k}
    return {k, f"t12 {int(m.group(1)) % 12}:{m.group(2)}"}


def in_pool(k: str, pool: set[str]) -> bool:
    return k in pool or bool(same_time(k) & {x for p in pool for x in same_time(p)})


def values(text: str) -> set[str]:
    return clinical_values(prep(text))


def value_number(cv: str) -> str:
    """The number of a clinical value (``bp 142/88`` -> 142/88, ``10 mg`` -> 10)."""
    return next((norm_number(t) for t in cv.split() if any(c.isdigit() for c in t)), "")


# ---- words, sentences and negations (the rules: ``visit_check_negation``) ----------
def sentences(text: str) -> list[str]:
    """Sentences, wrapped printed lines joined first (``N.join_wrapped``)."""
    t = N.join_wrapped(CITES.sub(" ", text or ""))
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", t) if s.strip()]


def negated_objects(sentence: str, backward: bool = True) -> list[tuple[str, ...]]:
    """The key words of each negated item of the sentence (``N.spans``)."""
    return N.objects(sentence, backward)


#: A sentence's label ("Eyes: negative for itching"): the place its findings belong to.
_LABEL = re.compile(r"^\s*([A-Za-z][A-Za-z /&()-]{0,40}):")


def _place(sents: list[str], j: int) -> str:
    """Sentence `j`'s label, and the heading line just before it ("EYES:")."""
    m = _LABEL.match(sents[j])
    heading = sents[j - 1] if j and _HEADING.match(sents[j - 1]) else ""
    return f"{m.group(1) if m else ''} {heading}"


def negated_in(objs: tuple[str, ...], text: str, *, v1: bool = False) -> bool:
    """One sentence of `text` (a dangling cue carried) negates every key word of `objs`, or
    (not `v1`, the reading ``facts_check`` keeps) negates some of them and names the rest in
    its label or the heading just before it ("No eye itching" is "Eyes: negative for redness
    and itching")."""
    sents = N.carried(sentences(text))
    if v1:
        return any(N.states(objs, N.negated_text(s, v1=True)) for s in sents)
    for j, s in enumerate(sents):
        neg = N.negated_text(s)
        inside = tuple(w for w in objs if N.states((w,), neg))
        rest = tuple(w for w in objs if w not in inside)
        if inside and (not rest or N.states(rest, _place(sents, j))):
            return True
    return not objs and bool(sents)


def parts(sentence: str, *, v1: bool = False) -> list[tuple[str, bool]]:
    """The sentence as (text, inside a negation's scope) segments (``N.spans``' `v1`)."""
    out, at = [], 0
    for a, b in N.spans(sentence, v1=v1):
        out += [(sentence[at:a], False), (sentence[a:b], True)]
        at = b
    return [*out, (sentence[at:], False)]


def only_negated(word: str, text: str) -> bool:
    """`text` states `word`, and every time inside a negation's scope."""
    seen = False
    for s in N.carried(sentences(text)):
        for seg, neg in parts(s):
            if word in content(seg):
                if not neg:
                    return False
                seen = True
    return seen


# ---- citations ------------------------------------------------------------------------
def expand(spec: str, cap: int = 500) -> list[int]:
    out: list[int] = []
    for part in (spec or "").split(","):
        a, _, b = part.strip().partition("-")
        try:
            lo, hi = int(a), int(b or a)
        except ValueError:
            continue
        out.extend(range(lo, min(hi, lo + cap) + 1))
    return out


def file_name(raw: str) -> str:
    return re.sub(r"\s*\[fileId [^\]]*\]", "", raw).strip()


def cites_of(text: str, alias: dict[str, Hashable] | None = None) -> set[Key]:
    """(file, page) of every citation; a FILE name maps through `alias` (name -> exhibit).
    One bracket may hold several, split at ";" ("(Exhibit 1 - p. 2; Exhibit 3 - p. 4)")."""
    out: set[Key] = set()
    for m in CITES.finditer(text or ""):
        for piece in m.group(0)[1:-1].split(";"):
            one = f"({piece.strip()})"
            for name, spec in FILE_CITE.findall(one):
                k = file_name(name)
                k2: Hashable = (alias or {}).get(k, k)
                out |= {(k2, p) for g in re.split(r",\s*p\.\s*", spec) for p in expand(g.strip(", p."))}
            for ex, spec in EX_CITE.findall(one):
                out |= {(int(ex), p) for p in expand(spec)}
    return out


def page_spec(pages: list[int]) -> str:
    """Sorted pages in the house form: a run of consecutive pages as one range ("3-5, 9")."""
    runs: list[list[int]] = []
    for p in pages:
        if runs and p == runs[-1][-1] + 1:
            runs[-1].append(p)
        else:
            runs.append([p])
    return ", ".join(f"{r[0]}-{r[-1]}" if len(r) > 1 else str(r[0]) for r in runs)


def cite_text(pages: Iterable[Key]) -> str:
    """``(Exhibit 4 - p. 3-5, 15)`` per exhibit; ``(FILE: name, p. 2)`` for a file with no number."""
    by: dict[Hashable, list[int]] = {}
    for k, p in sorted(set(pages), key=lambda kp: (str(type(kp[0])), str(kp[0]), kp[1])):
        by.setdefault(k, []).append(p)
    return " ".join(f"(Exhibit {k} - p. {page_spec(ps)})" if isinstance(k, int)
                    else f"(FILE: {k}, p. {page_spec(ps)})" for k, ps in by.items())  # fmt: skip


# ---- fabrication ---------------------------------------------------------------------
#: Spaces and punctuation between two digits: a table's columns fused in the page text.
_DIGIT_GAP = re.compile(r"(?<=\d)[\s.,:;/()\-]+(?=\d)")
_DATE_KEY = re.compile(r"\d{1,2}/\d{1,2}/\d{4}")
_PAIN = re.compile(r"(\d{1,2})/10")


def fused(text: str) -> str:
    """The page with the gaps between digit groups taken out."""
    return _DIGIT_GAP.sub("", prep(text))


def in_fused(k: str, text: str) -> bool:
    """The number's digits (two or more) open or close a longer run of the fused
    page: its own column, with the next or the last one run into it."""
    digits = re.sub(r"\D", "", k.removeprefix("t "))
    if len(digits) < 2:
        return False
    return any(
        len(r) > len(digits) and (r.startswith(digits) or r.endswith(digits)) for r in re.findall(r"\d+", fused(text))
    )


#: An age ("45-year-old", "age 45", "45 y/o"): a derived one is a fabrication (risk 7).
_AGE = re.compile(r"(?i)\b(\d{1,3})(?:\s*-?\s*(?:years?|yrs?)(?:\s*-?\s*old)?|\s*y/?o)\b|\bage[d:]?\s+(\d{1,3})\b")


def _dose(k: str, para: str) -> bool:
    """`k` within three words after a drug name (a dose written without its unit)."""
    drugs = _drugs()
    toks = re.findall(r"[a-z][a-z-]+|\d+(?:[.,/:]\d+)*", prep(para).lower())
    return any(t == k and any(w in drugs for w in toks[max(0, j - 3) : j]) for j, t in enumerate(toks))


def clinical(k: str, para: str) -> bool:
    """A date, an age, a dose, or a labelled clinical value the paragraph states (a pain score n/10 too)."""
    if _DATE_KEY.fullmatch(k):
        return True
    cvs = values(para)
    if any(value_number(cv) == k or cv.split(" ", 1)[-1] == k for cv in cvs):
        return True
    m = _PAIN.fullmatch(k)
    if m and f"pain {m.group(1)}" in cvs:
        return True
    return any(k in (a, b) for a, b in _AGE.findall(prep(para))) or _dose(k, para)


def _on(k: str, text: str, held: bool) -> bool:
    """`k` on the page: a held value (a date, a labelled clinical value) as
    printed; any other number in the fused page too."""
    return in_pool(k, key_pool(text)) or (not held and in_fused(k, text))


_WORD = re.compile(r"[A-Za-z]{4,}")


def unreadable(text: str) -> bool:
    """A page's text layer that is glyph codes, not words: under 40 words of
    four or more letters, at least 500 letters and digits, and under half of
    its letters inside those words (a glyph print scatters thousands of
    letters among a handful of words; a real page's letters sit in words)."""
    text = text or ""
    words = _WORD.findall(text)
    letters = sum(c.isalpha() for c in text)
    digits = sum(c.isdigit() for c in text)
    return len(words) < 40 and letters + digits >= 500 and sum(map(len, words)) < 0.5 * letters


def near(cited: list[Key], reach: Mapping[Key, Iterable[Key]] | None) -> list[Key]:
    """The pages a held value off its cited pages may widen to in a residual entry: the
    other pages of the cited pages' own file that the writer was given with them
    (``VisitPages.reach``, one request's pages), nearest a cited page first."""
    own = {c[0] for c in cited}
    got = {pk for c in cited for pk in (reach or {}).get(c, ()) if pk not in cited and pk[0] in own}

    def gap(pk: Key) -> tuple[int, int]:
        return min(abs(pk[1] - c[1]) for c in cited if c[0] == pk[0]), pk[1]

    return sorted(got, key=gap)


def _number_problems(
    i: int,
    para: str,
    cited: list[Key],
    pages: dict[Key, str],
    bare: bool = True,
    reach: Mapping[Key, Iterable[Key]] | None = None,
) -> list[dict[str, Any]]:
    pool = set().union(*(key_pool(pages[k]) for k in cited)) if cited else set()
    text = "\n".join(pages[k] for k in cited)
    out = []
    if cited and all(unreadable(pages[k]) for k in cited):
        # Every cited page is a text layer of glyph codes (a Type 3 font print)
        # that the writer read from the page image. Code cannot judge a number
        # there, so it is reported, never held.
        return [{"para": i, "kind": "unread_page", "item": k.removeprefix("t "), "widen_to": None}
                for k in number_keys(para)]  # fmt: skip
    for k in number_keys(para):
        held = clinical(k, para)
        if in_pool(k, pool) or (not held and in_fused(k, text)):
            continue
        pain = _PAIN.fullmatch(k)
        cvs = [cv for cv in values(para) if value_number(cv) == k or (pain and cv == f"pain {pain.group(1)}")]
        others = sorted((pk for pk in pages if pk not in cited), key=str)
        # A labelled value widens to every kept page printing it; a bare number
        # to the first kept page whose numbers hold it when `bare` (by code, no repair).
        widen = [pk for pk in others if any(cv in values(pages[pk]) for cv in cvs)] if cvs else []
        if bare:
            widen = widen or next(([pk] for pk in others if _on(k, pages[pk], held)), [])
        elif _DATE_KEY.fullmatch(k) and not widen:
            # A residual entry's full date (2026-12-07): the page it cites prints it misread in
            # the text layer and another page of the same residual request prints it, read by
            # the same rule as the cited pages (as printed, never fused). Dates only: an age or
            # a dose without its unit is one short number, which a nearby page prints by chance
            # (a pulse, a clock time), so those still hold on their cited page.
            widen = next(([pk] for pk in near(cited, reach) if pk in pages and _on(k, pages[pk], True)), [])
        out.append(
            {
                "para": i,
                "kind": "number" if held else "bare_number",
                "item": k.removeprefix("t "),
                "widen_to": widen or None,
            }
        )
    return out


def fabrication(
    entry_paras: list[str],
    pages: dict[Any, str],
    alias: dict[str, Hashable] | None = None,
    also: Iterable[Any] = (),
    bare: bool = True,
    reach: Mapping[Any, Iterable[Any]] | None = None,
) -> list[dict]:
    """One dict per problem: ``{"para", "kind", "item", "widen_to"}``. `pages` is
    {(file, page): text} of the visit's KEPT pages; `also` the visit's other
    pages a citation may name (set-aside prints, addenda), carrying no text.
    `bare` False (a residual entry, whose pages are every packet's): a bare
    number off its cited pages goes to the repair, never a widened citation; a
    held one (a date, an age, a dose) widens to the nearest page of the cited
    page's own file and request (`reach`, ``near``) that prints it."""
    allowed = set(pages) | set(also)
    out: list[dict[str, Any]] = []
    for i, para in enumerate(entry_paras):
        cites = cites_of(para, alias)
        if not cites:
            out.append({"para": i, "kind": "citation", "item": "uncited", "widen_to": None})
        for k in sorted(cites - allowed, key=str):
            out.append({"para": i, "kind": "citation", "item": f"{k[0]} p. {k[1]}", "widen_to": None})
        cited = [k for k in cites if k in pages]
        text = "\n".join(pages[k] for k in cited)
        out += _number_problems(i, para, cited, pages, bare, reach)
        findings = "\n".join(s for s in sentences(text) if N.counted_sentence(s))
        for s in sentences(para):
            if N.CODE.search(s):  # a code's description: its words are the code's
                continue
            for objs in negated_objects(s):
                if not negated_in(objs, text):
                    out.append({"para": i, "kind": "negation", "item": " ".join(objs), "widen_to": None})
            for w in dict.fromkeys(w for seg, neg in parts(s) if not neg for w in content(seg)):
                if len(w) >= 4 and only_negated(w, findings):
                    out.append({"para": i, "kind": "finding", "item": w, "widen_to": None})
    return out


def unfixable(problems: list[dict]) -> list[dict]:
    return [p for p in problems if not p.get("widen_to")]


# ---- coverage ------------------------------------------------------------------------
_HOME = re.compile(r"(?i)^\s*(?:(?:home|current|outpatient|active|prior to admission|pta|discharge home)\s+"
                   r"med(?:ication)?s?\b|med(?:ication)?s?\s+(?:prior to admission|at home|list|reconciliation)\b)")  # fmt: skip
_HEADING = re.compile(r"^\s*[A-Za-z][A-Za-z /&()-]{1,60}:\s*$")


def _drugs() -> frozenset[str]:
    from ..medchron.audit.anchors import DRUG_ALLOWLIST

    return frozenset(DRUG_ALLOWLIST)


def grid_line(line: str) -> bool:
    """A flowsheet or treatment-log row: columns, or more numbers than words."""
    nums = len(re.findall(r"\d+(?:[./:]\d+)*%?", line))
    alpha = len(re.findall(r"[A-Za-z]{2,}", line))
    return line.count("|") >= 2 or line.count("\t") >= 2 or (nums >= 4 and alpha < nums)


def scaffold(line: str) -> bool:
    s = line.strip()
    return s.startswith("=== FILE:") or bool(re.fullmatch(r"\[p\.\d+\]", s)) or (s.startswith("[") and s.endswith("]"))


def countable_lines(text: str) -> list[str]:
    """The lines coverage reads: no grid line, no home-medication list, no packet scaffolding."""
    out, in_home = [], False
    for line in (text or "").splitlines():
        if not line.strip():
            in_home = False
            continue
        if _HOME.match(line):
            in_home = True
            continue
        if in_home and (_HEADING.match(line) or (line.isupper() and len(line.split()) <= 6)):
            in_home = False
        if in_home or scaffold(line) or grid_line(line):
            continue
        out.append(line)
    return out


def items_of(text: str, regions: bool = False) -> dict[str, tuple[str, Any]]:
    """label -> (kind, what an entry must state) for the countable lines of `text`.
    `regions`: negations under a consent, financial or education heading are no
    items (coverage reads with it; ``listing`` asks whether a page states any care)."""
    out: dict[str, tuple[str, Any]] = {}
    body = "\n".join(countable_lines(text))
    for cv in sorted(values(body)):
        out.setdefault(f"value {cv}", ("value", cv))
    low = body.lower()
    for d in sorted(_drugs()):
        if re.search(rf"(?<![a-z]){re.escape(d)}(?![a-z])", low):
            out.setdefault(f"drug {d}", ("drug", d))
    for objs in clinical_negations(text, regions):
        out.setdefault(f"negated {' '.join(objs)}", ("negated", objs))
    return out


def clinical_negations(text: str, regions: bool = True) -> list[tuple[str, ...]]:
    """The negated findings coverage counts (``visit_check_negation``): a forward
    cue's clinical object, in a sentence that is no instruction or signer's
    statement, on a countable line under no consent, financial or education heading."""
    out: list[tuple[str, ...]] = []
    lines = countable_lines(text)
    for run in N.clinical_lines(lines) if regions else [lines]:
        for s in N.carried(sentences("\n".join(run))):
            if not N.counted_sentence(s):
                continue
            for objs in negated_objects(s, backward=False):
                if N.is_clinical(objs) and objs not in out:
                    out.append(objs)
    return out


def covered(kind: str, what: Any, entry: str) -> bool:
    if kind == "value":
        return what in values(entry) or value_number(what) in key_pool(entry)
    if kind == "drug":
        return re.search(rf"(?<![a-z]){re.escape(what)}(?![a-z])", entry.lower()) is not None
    return negated_in(what, entry)


def misses(entry_text: str, sections: Iterable[Any]) -> list[tuple[str, str]]:
    """(kind, label) of each item the sections state and the entry does not."""
    seen: dict[str, tuple[str, Any]] = {}
    for s in sections:
        for label, item in items_of(s if isinstance(s, str) else s.text, regions=True).items():
            seen.setdefault(label, item)
    return [(k, label) for label, (k, what) in seen.items() if not covered(k, what, entry_text)]


def coverage(entry_text: str, sections: Iterable[Any]) -> list[str]:
    """Items (clinical values, drug names, negated findings) the kept sections
    state and the entry does not; grid lines and home-medication lists never."""
    return [label for _, label in misses(entry_text, sections)]
