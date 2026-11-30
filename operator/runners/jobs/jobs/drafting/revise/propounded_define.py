"""A propounded set's Definitions, read and added to by code (``propounded.py``
holds the other ops).

A set's Definitions are titled by a heading ("## DEFINITIONS") or, in a set
filed from the firm's own file, by a bold paragraph ("**DEFINITIONS**"); one
region finder (``defs_region``) serves both reading a definition and putting
the set's uses of a new term in capitals, so the two never disagree about
where the Definitions end. A definition is a paragraph opening with its term
in capitals in quotes, numbered ("1. "INCIDENT" means") or not ("“IDENTIFY,”
means", the comma inside the closing quote): a new one takes its neighbours'
form, number and all, and goes in alphabetically when the set's definitions
are in alphabetical order, else after the last; its term drops the email's
"(S)" when no definition of the set carries one (``term_form``). New words
the model writes keep its own case: only the job's newly defined terms are put
in capitals (``capitalize``).

The term is the model's spelling of the email's word: code takes it when it is
the email's own, or a correction within two letters of one of the email's
words that the set's own text uses (``term_ok``, ``spelled_in``), so a
misspelled "ACCOMODATION(S)" is defined as "ACCOMMODATION(S)" and never as a
word no one wrote.
"""

from __future__ import annotations

import re

from .. import render, sets

#: One definition's opening: indent, number, the markup and quotes around its
#: term, the comma or period inside the closing quote.
_DEF_LINE = re.compile(
    r"(?m)^([ \t]*)(?:(\d+)(\.[ \t]+))?(\*\*|__)?([\"“])([A-Z][A-Z0-9&'./() -]*[A-Z0-9)])([,.]?)([\"”])(\*\*|__)?"
)
_BOLD_DEFS = re.compile(r"(?im)^\*\*\s*DEFINITIONS\b[^\n]*\*\*[ \t]*$")
#: The end of a bold-titled Definitions: the next bold-only paragraph (a title or a label) or heading.
_BOLD_END = re.compile(r"(?m)^(?:\*\*[^\n]*\*\*[ \t]*$|#{1,6}\s)")
_PLURAL = re.compile(r"\((?:E?S)\)$")
#: A case name ("Example v. Sample") or an italic span: never put in capitals.
_CASE = re.compile(
    r"\b[A-Z][\w.'&-]*(?:\s+[A-Z][\w.'&-]*)*\s+v\.?\s+[A-Z][\w.'&-]*(?:\s+[A-Z][\w.'&-]*)*"
    r"|(?<![*\w])\*(?!\*)[^*\n]+(?<!\*)\*(?![*\w])|(?<!\w)_[^_\n]+_(?!\w)"
)
_SIGNATURE = re.compile(r"(?m)^\W*Dated:")


def _bold_defs(md: str) -> tuple[int, str] | None:
    m = _BOLD_DEFS.search(md)
    if not m:
        return None
    end = _BOLD_END.search(md, m.end())
    return m.end(), md[m.end() : end.start() if end else len(md)]


def defs_region(md: str) -> tuple[int, int] | None:
    """The Definitions body (start, end), heading- or bold-titled; None for none."""
    got = sets._defs_section(md) or _bold_defs(md)
    return None if got is None else (got[0], got[0] + len(got[1]))


def _key(term: str) -> str:
    return " ".join(term.split())


def defs(md: str) -> tuple[int, int, list[re.Match[str]]] | None:
    """The Definitions body (start, end) and each definition's opening, in
    order (match offsets are into ``md``)."""
    span = defs_region(md)
    if span is None:
        return None
    return span[0], span[1], list(_DEF_LINE.finditer(md, span[0], span[1]))


def defined(md: str) -> list[str]:
    got = defs(md)
    return [_key(m.group(6)) for m in got[2]] if got else []


def base(term: str) -> str:
    """The term with its "(S)" plural mark off: what its uses are matched on."""
    return _PLURAL.sub("", _key(term).upper()).strip()


def _words(s: str) -> list[str]:
    return [w.casefold() for w in re.findall(r"[A-Za-z][A-Za-z'-]*", re.sub(r"\((?:e?s)\)", "", s, flags=re.I))]


def _distance(a: str, b: str) -> int:
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, cb in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (ca != cb))
    return row[-1]


def near_term(term: str, mds: list[str]) -> str | None:
    """``term`` in the sets' own spelling, or None: when no set uses it as
    written and each of its words no set uses is one edit from exactly one word
    the sets use outside their Definitions (case aside; a word and its plural in
    "s" count once, the nearer kept). Zero or several candidates: None."""
    if not _words(base(term)) or any(spelled_in(term, md) for md in mds):
        return None
    have: set[str] = set()
    for md in mds:
        span = defs_region(md)
        have |= set(_words(md if span is None else md[: span[0]] + md[span[1] :]))
    out = term
    for w in _words(base(term)):
        if w in have or w + "s" in have:
            continue
        near = {h: _distance(w, h) for h in have if len(h) >= 4 and _distance(w, h) <= 1}
        near = {h: d for h, d in near.items() if not (h.endswith("s") and near.get(h[:-1], 9) <= d)}
        near = {h: d for h, d in near.items() if not (h + "s" in near and near[h + "s"] < d)}
        if len(near) != 1:
            return None
        (fix,) = near
        out = re.sub(rf"(?i)(?<![A-Za-z]){re.escape(w)}(?![A-Za-z'-])", fix.upper(), out, count=1)
    return out


def term_ok(term: str, email: str) -> bool:
    """The term is the email's own word, or each of its words is within two
    letters of one of the email's (case aside, a plural "(S)" allowed)."""
    have = set(_words(email))
    mine = _words(term)
    return bool(mine) and all(w in have or (len(w) >= 5 and any(_distance(w, h) <= 2 for h in have)) for w in mine)


def spelled_in(term: str, md: str) -> bool:
    """The term's words are used in the set's own text outside its Definitions:
    the correction is a real word of this set, not one the model made up."""
    span = defs_region(md)
    text = md if span is None else md[: span[0]] + md[span[1] :]
    have = set(_words(text))
    return all(w in have or w + "s" in have for w in _words(base(term)))


def definition_ok(term: str, text: str) -> str | None:
    """The definition as code writes it (one paragraph opening with the quoted
    term in capitals); None when the model's text does not open with it."""
    t = " ".join((text or "").split())
    m = re.match(r"^[\"“]\s*([^\"”]+?)\s*[,.]?\s*[\"”]\s*[,.]?\s*(\S.*)$", t)
    if not m or base(m.group(1).rstrip(",.")) != base(term) or len(t) > 1500:
        return None
    return f'"{_key(term).upper()}" {m.group(2)}'


def _opening(row: re.Match[str], term: str, number: int | None, plural: str | None = None) -> str:
    """A new definition's opening in its neighbour's form; with ``plural``,
    both forms quoted ("“X” or “XS,” means"), the comma after the last."""
    num = f"{number}{row.group(3)}" if number is not None else ""
    mark, close = row.group(4) or "", row.group(9) or ""
    q, c = row.group(5), row.group(8)
    first = f"{mark}{q}{term}{c}{close} or " if plural else ""
    return f"{row.group(1)}{num}{first}{mark}{q}{plural or term}{row.group(7)}{c}{close}"


def term_form(md: str, term: str) -> tuple[str, str | None]:
    """The new term in the set's own plural form, as (term, its plural to
    quote beside it or None): the email's "(S)" kept when the set writes a
    plural mark on a definition, or has none to follow; when its definitions
    are written plain, SMD's form, "“ACCOMMODATION” or “ACCOMMODATIONS”"."""
    term = _key(term).upper()
    rows = defined(md)
    mark = _PLURAL.search(term)
    if not mark or not rows or any(_PLURAL.search(r) for r in rows):
        return term, None
    return base(term), base(term) + mark.group(0)[1:-1]


def _alphabetical(rows: list[re.Match[str]]) -> bool:
    keys = [_key(r.group(6)).replace("(", "").casefold() for r in rows]
    return keys == sorted(keys)


def define(md: str, term: str, text: str, plural: str | None = None) -> tuple[str, str | None]:
    """The definition placed alphabetically among the set's definitions when
    they are in alphabetical order, else after the last one, in their form (numbered, and the ones after it numbered on, only when they
    are numbered): (the document, None) or (the document unchanged, why)."""
    term = _key(term).upper()
    got = defs(md)
    if got is None or not got[2]:
        return md, f'the definition of "{term}" was not added: the set has no Definitions code can read'
    _start, end, rows = got
    if any(_key(r.group(6)) == term for r in rows):
        return md, f'"{term}" is already defined in it; left as written'
    numbered = {r.group(2) is not None for r in rows}
    if len(numbered) > 1:
        return md, f'the definition of "{term}" was not added: some of its definitions are numbered and some not'
    nums = [int(r.group(2)) for r in rows] if numbered == {True} else []
    if nums and nums != list(range(nums[0], nums[0] + len(nums))):
        return md, f'the definition of "{term}" was not added: its definitions are not numbered in order'
    rest = re.sub(r"^\"[^\"]*\"\s*", "", definition_ok(term, text) or text)
    rest = re.sub(r"^or\s+[\"“][^\"”]*[\"”]\s*[,.]?\s*", "", rest) if plural else rest  # the model's plural
    order = term.replace("(", "").casefold()
    at = len(rows)
    if _alphabetical(rows):
        at = next((i for i, r in enumerate(rows) if _key(r.group(6)).replace("(", "").casefold() > order), len(rows))
    row = rows[min(at, len(rows) - 1)]
    out = md
    for i in range(len(rows) - 1, at - 1, -1) if nums else []:  # from the end, so earlier offsets hold
        out = out[: rows[i].start(2)] + str(nums[i] + 1) + out[rows[i].end(2) :]
    para = f"{_opening(row, term, nums[0] + at if nums else None, plural).lstrip()} {rest}"
    if at < len(rows):
        p = rows[at].start()
        out = out[:p] + row.group(1) + para + "\n\n" + out[p:]
    else:  # after the whole last definition, its (a) and (b) included: the Definitions' end
        cut = len(out[:end].rstrip())
        out = out[:cut] + "\n\n" + row.group(1) + para + out[cut:]
    return out, None


def _protected(seg: str, others: list[str]) -> list[tuple[int, int]]:
    spans = [(m.start(), m.end()) for m in _CASE.finditer(seg)]
    for t in others:
        spans += [(m.start(), m.end()) for m in sets._term_pattern(base(t)).finditer(seg)]
    return spans


def _caps(seg: str, terms: list[str], others: list[str]) -> str:
    keep = _protected(seg, others)

    def up(m: re.Match[str]) -> str:
        inside = any(a < m.end() and m.start() < b for a, b in keep)
        return m.group(0) if inside else m.group(0).upper()

    for t in terms:
        seg = sets._term_pattern(base(t)).sub(up, seg)
    return seg


def capitalize(md: str, terms: list[str]) -> str:
    """Every use of ``terms`` (and their plurals) in capitals: in the other
    definitions, the requests to the signature, and the declaration's
    sentences; never inside a quotation (a definition's own quoted term), a
    case name or another defined term that holds the word."""
    span = defs_region(md)
    if span is None or not terms:
        return md
    at = span[0]
    sig = _SIGNATURE.search(md, span[1])
    end = sig.start() if sig else len(md)
    terms = sorted({base(t) for t in terms}, key=len, reverse=True)
    others = [t for t in defined(md) if base(t) not in terms and any(w in base(t) for w in terms)]

    def caps(seg: str) -> str:
        return sets._outside(seg, lambda x: _caps(x, terms, others))

    out = md[:at] + caps(md[at:end])
    a, b = declaration_span(md, end) or (len(md), len(md))
    return out + md[end:a] + caps(md[a:b]) + md[b:]


def declaration_span(md: str, after: int) -> tuple[int, int] | None:
    """The declaration for additional discovery after ``after``: its title
    line to the proof of service or the end; None when there is none."""
    pos, start = 0, None
    for ln in md.splitlines(keepends=True):
        if start is None and pos >= after and render.DECL_LINE.search(ln) and len(ln.strip()) <= 160:
            start = pos
        elif start is not None and render.POS_LINE.search(ln):
            return start, pos
        pos += len(ln)
    return (start, len(md)) if start is not None else None


__all__ = [
    "base",
    "capitalize",
    "declaration_span",
    "define",
    "defined",
    "definition_ok",
    "defs",
    "defs_region",
    "spelled_in",
    "term_form",
    "near_term",
    "term_ok",
]
