"""The page check's pure rules: each paragraph of a visit's entry against the pages it cites (fabrication),
and the visit's pages against the entry (coverage). $0, no I/O.

Ported from the old route (the fabrication and coverage half of ``runners/jobs/jobs/stages/
visit_check_rules.py``), in its own reading of numbers and negations (``numbers.prep``'s and
``negation.spans``' `page`), which is looser than the fact list's. The parity test runs both on the same
made-up entries and pages until the old route is removed.

* ``fabrication(entry_paras, pages, alias, also, bare, reach)``: per paragraph, a citation of no page of the
  visit, or none at all (``citation``); a number on no cited page (``number`` when it is a date, an age, a
  dose or a labelled clinical value, else ``bare_number``), widened by code to the other kept pages printing
  it where it can be (``widen_to``); a negation whose object no cited page negates (``negation``); a
  positive finding the cited pages state only negated (``finding``); a number on a cited page that is a
  text layer of glyph codes (``unread_page``, reported only).
* ``misses(entry_text, sections)``: the clinical values, drug names and negated findings the pages state
  and the entry does not; grid lines, home-medication lists and packet scaffolding never count.
"""

from __future__ import annotations

import re
from typing import Any, Hashable, Iterable, Mapping

from packs.law_ca.chronology.facts import negation as N
from packs.law_ca.chronology.facts.numbers import (
    Key,
    cites_of,
    in_pool,
    key_pool,
    number_keys,
    prep,
    value_number,
    values,
)
from packs.law_ca.chronology.facts import terms as T

#: Spaces and punctuation between two digits: a table's columns fused in the page text.
_DIGIT_GAP = re.compile(r"(?<=\d)[\s.,:;/()\-]+(?=\d)")
_DATE_KEY = re.compile(r"\d{1,2}/\d{1,2}/\d{4}")
_PAIN = re.compile(r"(\d{1,2})/10")


def fused(text: str) -> str:
    """The page with the gaps between digit groups taken out."""
    return _DIGIT_GAP.sub("", prep(text, page=True))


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
    drugs = T.drugs()
    toks = re.findall(r"[a-z][a-z-]+|\d+(?:[.,/:]\d+)*", prep(para, page=True).lower())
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
    return any(k in (a, b) for a, b in _AGE.findall(prep(para, page=True))) or _dose(k, para)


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
                for k in number_keys(para, page=True)]  # fmt: skip
    for k in number_keys(para, page=True):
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
        findings = "\n".join(s for s in N.sentences(text) if N.counted_sentence(s))
        for s in N.sentences(para):
            if N.CODE.search(s):  # a code's description: its words are the code's
                continue
            for objs in N.objects(s):
                if not N.negated_in(objs, text, page=True):
                    out.append({"para": i, "kind": "negation", "item": " ".join(objs), "widen_to": None})
            for w in dict.fromkeys(w for seg, neg in N.parts(s, page=True) if not neg for w in N.content(seg)):
                if len(w) >= 4 and N.only_negated(w, findings):
                    out.append({"para": i, "kind": "finding", "item": w, "widen_to": None})
    return out


def unfixable(problems: list[dict]) -> list[dict]:
    return [p for p in problems if not p.get("widen_to")]


_HOME = re.compile(r"(?i)^\s*(?:(?:home|current|outpatient|active|prior to admission|pta|discharge home)\s+"
                   r"med(?:ication)?s?\b|med(?:ication)?s?\s+(?:prior to admission|at home|list|reconciliation)\b)")  # fmt: skip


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
        if in_home and (N.HEADING.match(line) or (line.isupper() and len(line.split()) <= 6)):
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
    for d in sorted(T.drugs()):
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
        for s in N.carried(N.sentences("\n".join(run))):
            if not N.counted_sentence(s):
                continue
            for objs in N.objects(s, backward=False):
                if N.is_clinical(objs) and objs not in out:
                    out.append(objs)
    return out


def covered(kind: str, what: Any, entry: str) -> bool:
    if kind == "value":
        return what in values(entry) or value_number(what) in key_pool(entry)
    if kind == "drug":
        return re.search(rf"(?<![a-z]){re.escape(what)}(?![a-z])", entry.lower()) is not None
    return N.negated_in(what, entry, page=True)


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


__all__ = ["clinical", "coverage", "fabrication", "items_of", "misses", "unfixable", "unreadable"]
