"""A propounded set's Definitions, read and added to by code (``propounded.py``
holds the other ops).

A set's Definitions are titled by a heading ("## DEFINITIONS") or, in a set
filed from the firm's own file, by a bold paragraph ("**DEFINITIONS**"); one
region finder (``defs_region``) serves both reading a definition and putting
the set's uses of a new term in capitals, so the two never disagree about
where the Definitions end. A definition is a paragraph opening with its term
in capitals in quotes, numbered ("1. "INCIDENT" means") or not ("“IDENTIFY,”
means", the comma inside the closing quote): a new one takes its neighbours'
form, number and all, and goes where the firm's own sets put one (``place``,
the paper writer's rule too): directly before the first definition whose text
uses the term, else alphabetically when the set's definitions are in that
order, else directly after the last definition's own paragraphs, never past
a title that follows them ("INSTRUCTIONS"). Its term drops the email's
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


def _plurals(w: str) -> tuple[str, ...]:
    """A word's plural a set may use: +s only, as the capitalizer writes it.
    "+es" and "y to ies" were tried and removed (review of 11-30): "+es" counts
    another word ("panes" for PAN, "cares" for CAR), and the capitalizer
    leaves an "ies" form in lower case, so the definition fits no use."""
    return (w + "s",)


def _used(w: str, have: set[str]) -> bool:
    return w in have or any(p in have for p in _plurals(w))


def _set_words(md: str) -> set[str]:
    span = defs_region(md)
    return set(_words(md if span is None else md[: span[0]] + md[span[1] :]))


def near_words(term: str, mds: list[str]) -> list[str]:
    """For a term no set uses: the words the sets do use (outside their
    Definitions) one edit from a word of it no set uses, case aside, in
    capitals. Named in the hold so SMD settles it; code never swaps one in."""
    have: set[str] = set()
    for md in mds:
        have |= _set_words(md)
    out: list[str] = []
    for w in _words(base(term)):
        if not _used(w, have):
            out += sorted(h.upper() for h in have if len(h) >= 3 and _distance(w, h) <= 1 and h.upper() not in out)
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
    have = _set_words(md)
    return all(_used(w, have) for w in _words(base(term)))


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


def _tails(word: str) -> tuple[str, ...]:
    """The plural endings a use of ``word`` may carry: ``_plurals`` (+s), and
    +es only after s, x, z, ch or sh ("WITNESSES"), where it is the plural
    and never another word ("cares" is not CAR, "panes" is not PAN)."""
    w = word.lower()
    sibilant = ("es",) if re.search(r"(?:s|x|z|ch|sh)$", w) else ()
    return (*(q[len(w) :] for q in _plurals(w)), *sibilant)


def _pattern(term: str, flags: int = 0) -> re.Pattern[str]:
    """``term`` (its base) as whole words, its plural only by ``_tails``."""
    words = base(term).split()
    tails = "|".join(re.escape(t.upper()) for t in _tails(words[-1]))
    body = r"\s+".join(re.escape(w) for w in words)
    return re.compile(rf"(?<![A-Za-z0-9]){body}(?:{tails})?(?![A-Za-z0-9])", flags)


def uses(term: str) -> re.Pattern[str]:
    """A use of the defined term as it is filed: the whole term in capitals,
    its plural only by ``_tails``. Read on a definition's text after the
    capitals step (``place``), so it is exactly the words ``capitalize``
    writes in capitals, never a word inside a longer one."""
    return _pattern(term)


def place(term: str, defs: list[tuple[str, str]]) -> int:
    """Where a new definition of ``term`` goes among ``defs`` (each a term and
    its own text after the quoted opening), as the firm's own sets put one:
    before the first definition whose text, as it will be filed (the capitals
    step run on it, ``_caps``), uses the term (``uses``): a term never shows in
    capitals before its definition. Else in alphabetical place when the
    definitions are alphabetical, else last. The one rule for both writers
    (``paper/ops.py`` too)."""
    key, pat = base(term), uses(term)
    others = [t for t, _x in defs if base(t) != key and key in base(t)]
    for k, (_t, text) in enumerate(defs):
        if pat.search(sets._outside(text, lambda x: _caps(x, [key], others))):
            return k
    keys = [base(t).replace("(", "").casefold() for t, _x in defs]
    if keys != sorted(keys):
        return len(defs)
    order = key.casefold()
    return next((k for k, key_ in enumerate(keys) if key_ > order), len(defs))


#: A part of the definition above it, whatever its case: "(a) ...", "A. ...", "1) ...", "iv. ...".
_PART = re.compile(r"^\(?(?:[A-Za-z]|\d{1,2}|[ivxIVX]{1,4})[.)]\s")


def part_line(text: str) -> bool:
    """A lettered or numbered part ("(A) ANY WRITING", "B. THE ADDRESS",
    "1) the name"): the definition's own, never a title."""
    return bool(_PART.match(re.sub(r"^[*_]+", "", text.strip())))


def section_line(text: str) -> bool:
    """A line whose WHOLE words, any part number ("II.", "B.", "1.") and
    marks aside, name a known section ("Instructions", "II. INSTRUCTIONS",
    "Preliminary Statement", "SPECIAL INTERROGATORIES" over the requests):
    it opens that section, bold or not
    (``paper/vocab.TITLES``). A line that only opens with one ("Declaration
    of the invented witness") is a definition's own."""
    from ..paper import vocab

    t = re.sub(r"[*_#]+", "", text).strip()
    t = _PART.sub("", t, count=1)
    names = {*(w for ws in vocab.TITLES.values() for w in ws), *vocab.LABELS}  # "SPECIAL INTERROGATORIES" too
    return 0 < len(t) < 80 and vocab.norm(t) in names


def _title(para: str) -> bool:
    """A paragraph that opens another section: a known section's name
    (``section_line``, any case, numbered or not), else, unless it is a part
    of the definition (``part_line``), a heading, a bold-only line or a
    request label. A plain line in capitals ("ANY HANDWRITING OR PRINTING")
    is the definition's own. The paper writer reads one the same way
    (``paper/ops._heading``)."""
    t = para.strip()
    if section_line(t):
        return True
    if part_line(t):
        return False
    return bool(re.match(r"#{1,6}\s|(\*\*|__)[^\n]*(\*\*|__)$", t) or sets._ANY_LABEL.match(t))


def _last_end(md: str, row: re.Match[str], end: int) -> int:
    """Where the last definition's own paragraphs end, its (a) and (b) included:
    the first title after it (or the Definitions' end), the space before it off."""
    at = row.end()
    for m in re.finditer(r"\n[ \t]*\n", md[at:end]):
        nxt = md[at + m.end() : end].split("\n\n", 1)[0]
        if nxt.strip() and _title(nxt):
            return len(md[: at + m.start()].rstrip())
    return len(md[:end].rstrip())


def define(md: str, term: str, text: str, plural: str | None = None) -> tuple[str, str | None]:
    """The definition placed where the firm's own sets put one (``place``), in
    the set's form (numbered, and the ones after it numbered on, only when they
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
    ends = [r.start() for r in rows[1:]] + [_last_end(md, rows[-1], end)]
    texts = [md[r.end() : e] for r, e in zip(rows, ends, strict=True)]
    at = place(term, [(_key(r.group(6)), t) for r, t in zip(rows, texts, strict=True)])
    row = rows[min(at, len(rows) - 1)]
    out = md
    for i in range(len(rows) - 1, at - 1, -1) if nums else []:  # from the end, so earlier offsets hold
        out = out[: rows[i].start(2)] + str(nums[i] + 1) + out[rows[i].end(2) :]
    para = f"{_opening(row, term, nums[0] + at if nums else None, plural).lstrip()} {rest}"
    if at < len(rows):
        p = rows[at].start()
        out = out[:p] + row.group(1) + para + "\n\n" + out[p:]
    else:  # after the whole last definition, its (a) and (b) included, never past a title after it
        cut = _last_end(out, rows[-1], end)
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
        seg = _pattern(t, re.I).sub(up, seg)  # the same words ``uses`` reads as a use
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
    "near_words",
    "part_line",
    "place",
    "section_line",
    "term_ok",
    "uses",
]
