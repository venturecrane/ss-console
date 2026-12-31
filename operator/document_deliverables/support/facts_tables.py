"""The table rows the facts checker reads (facts_question.py), and the count that proves no sentence of a filed Word
file is left unasked (:func:`conserve`).

A ROW (verify_tables ``rows``) is asked as one line, its VALUE cells said under their column headings (``h: v; ...``,
or ``a | b (columns: ...)`` where the row is not plain), so a value is judged with its row's label and its column's
heading and placed on the pages the lead's claims and bills cite for it. A PROSE cell (one that splits into more than
one sentence, or holds more than :data:`PROSE_WORDS` words) is no value: each of its sentences is its own line, part
``table <t> row <r>, <column>`` (or ``cell <c>`` where the column has no heading), shown with the row's value line as
its context, and placed as a body sentence is. A heading row's value cells are the headings (said in every row's line);
its prose cells are lines like any other. Nothing is cut: a cell's text is whole.

A row's line is part ``table <t> row <r>`` (the table and row numbered from 1 in the body, the heading row 1), its
paragraph the row's first read paragraph, so a finding, its ``say`` and its line of facts-check.txt name the table
and row. A row is read only when one of its paragraphs is read (changed from the base, not the firm's own text).

CONSERVATION (:func:`conserve`): every sentence of every paragraph read (body, table cells, footnotes, endnotes: what
verify_statements reads) is in a line the checker is asked about, or counted: ``filtered`` for one without two
letters (the readers' own filter, verify_statements ``statements``), ``dropped`` for any other, which the checking
agent notes (``checker_unasked``) and the dry run prints. A sentence a row line or a prose cell does not hold is asked
on its own. No name, heading or kind of table is typed in.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from packs.law_ca.documents.revise import changes
from document_deliverables.support import result_sweep as rs
from document_deliverables.support import verify_statements as vs
from document_deliverables.support import verify_tables

#: A cell of more words than this is prose, not a value: a label or a value is a few words, a line at most.
PROSE_WORDS = 12
_ROW = re.compile(r"table \d+ row \d+")
_LETTERS = re.compile(r"[A-Za-z]{2}")


def is_row(st: vs.Statement) -> bool:
    """Whether the statement is a row's value line (not a prose cell's sentence, not a body sentence)."""
    return bool(_ROW.fullmatch(st.part))


def row_key(st: vs.Statement) -> str:
    """``table <t> row <r>`` for a row line or a cell sentence of the row; "" for a body sentence."""
    m = _ROW.match(st.part)
    return m.group(0) if m else ""


def _clean(sentence: str) -> str:
    return " ".join(rs._AUTHORITY.sub(" ", sentence).split())


def _sentences(text: str) -> list[str]:
    return [t for s in changes.sentences(text) if (t := _clean(s))]


def _readable(paras: Sequence[rs.Paragraph], firm: set[str]) -> dict[int, rs.Paragraph]:
    return {p.n: p for p in paras if p.part == "body" and vs.flat(p.text) and vs.flat(p.text) not in firm}


def _row_lines(name: str, row: Any, read: dict[int, rs.Paragraph], every: dict[int, rs.Paragraph]
               ) -> list[vs.Statement]:  # fmt: skip
    if not any(n in read for n in row.paragraphs):
        return []
    values: list[tuple[str, str]] = []
    prose: list[tuple[str, list[tuple[int, int, str]]]] = []
    for c, (head, ns) in enumerate(row.cells, 1):
        text = " ".join(" ".join(every[n].text.split()) for n in ns if n in every)
        said = [(n, i, t) for n in ns if n in read for i, t in enumerate(_sentences(read[n].text), 1)]
        if len(_sentences(text)) > 1 or len(text.split()) > PROSE_WORDS:
            prose.append((head or f"cell {c}", said))
        elif text:
            values.append((head, _clean(text)))
    if row.plain and not row.heading:
        line = "; ".join(f"{h}: {v}" if h else v for h, v in values)
    else:
        line = " | ".join(v for _h, v in values)
        cols = [h for h in row.heads if h] if not row.heading else []
        line += f" (columns: {' | '.join(cols)})" if cols and line else ""
    key = f"table {row.table} row {row.row}"
    first = next(n for n in row.paragraphs if n in read)
    out = []
    if line and not row.heading and _LETTERS.search(line):
        out.append(vs.Statement(name, key, first, 1, line, "", vs.valued(line)))
    for col, said in prose:
        for n, i, text in said:
            if _LETTERS.search(text):
                out.append(vs.Statement(name, f"{key}, {col}", n, i, text, line, vs.valued(text)))
    return out


#: The parts the readers leave out (verify_statements ``READ_PARTS``) that the checker asks too: a header or footer
#: prints a caption, a case number or a name, and a text box prints whatever its writer put in it.
MORE_PARTS = frozenset({"header", "footer", "textbox"})


def _more(name: str, p: rs.Paragraph, firm: set[str], seen: set[str]) -> list[vs.Statement]:
    """A header's, footer's or text box's sentences, as verify_statements says a body's; a header repeated in the
    file's sections is asked once."""
    if not vs.flat(p.text) or vs.flat(p.text) in firm or vs.flat(p.text) in seen:
        return []
    seen.add(vs.flat(p.text))
    out, before = [], ""
    for i, sentence in enumerate(changes.sentences(p.text), 1):
        text = _clean(sentence)
        if _LETTERS.search(text):
            out.append(vs.Statement(name, p.part, p.n, i, text, before, vs.valued(text)))
            before = text
    return out


#: A firm text's first and last lines that are its letterhead and signature block.
LETTERHEAD_LINES, SIGNATURE_LINES = 8, 12
_KINDS = frozenset({"body", "footnote", "endnote", *MORE_PARTS})


def own_names(firm_texts: Sequence[str]) -> frozenset[str]:
    """The names that are the firm's own (as verify_statements ``keys`` judges a name): those EVERY one of the firm's
    texts handed to this check prints in its first :data:`LETTERHEAD_LINES` and last :data:`SIGNATURE_LINES` lines,
    so a name one example carried over from its own matter is never exempt; with fewer than two texts, none. The
    filed file's own headers and footers are never a source."""
    texts = [t for t in firm_texts if str(t or "").strip()]
    if len(texts) < 2:
        return frozenset()
    sets = []
    for t in texts:
        lines = [x for x in str(t).splitlines() if x.strip()]
        sets.append({v for x in lines[:LETTERHEAD_LINES] + lines[-SIGNATURE_LINES:] for k, v in vs.keys(x) if k == "w"})
    return frozenset(set.intersection(*sets))


def states_fact(text: str, own: frozenset[str]) -> bool:
    """The sentence states a fact of this matter: an amount, a date, a number or a code (verify_statements
    ``FACT_KINDS``), or a name the firm's own blocks do not print (:func:`own_names`)."""
    return any(k in vs.FACT_KINDS or (k == "w" and v not in own) for k, v in vs.keys(text))


def firm_split(paras: Sequence[rs.Paragraph], firm_texts: Sequence[str], own: frozenset[str]
               ) -> tuple[set[str], set[str]]:  # fmt: skip
    """(quiet, asked) of the file's paragraphs the firm's examples or base hold whole, flattened: ``quiet`` states no
    fact and is left out as firm text; ``asked`` states one (the example's fact carried over is the miss to find), and
    its sentences that state a fact are asked despite the match."""
    firm = vs._firm_paragraphs(firm_texts)
    quiet, asked = set(), set()
    for p in paras:
        if (flat := vs.flat(p.text)) and flat in firm:
            said = [_clean(x) for x in changes.sentences(p.text)]
            (asked if any(states_fact(x, own) for x in said) else quiet).add(flat)
    return quiet, asked


def statements(name: str, data: bytes, paras: Sequence[rs.Paragraph], firm_texts: Sequence[str],
               labels: dict[tuple[str, int], tuple[str, str]], every_para: Sequence[rs.Paragraph] = ()
               ) -> list[vs.Statement]:  # fmt: skip
    """The file's statements in order: a body sentence as verify_statements gives it, a table row's value line and
    its prose cells' sentences (module doc), a header's, footer's or text box's sentences, and any read sentence
    none of them holds, on its own. ``paras`` the paragraphs read; ``every_para`` all the file prints (a row's
    unchanged cells are its context), ``paras`` where not given."""
    own = own_names(firm_texts)
    firm, asked = firm_split(paras, firm_texts, own)
    firm_texts = sorted(firm)  # only the paragraphs that state no fact are left out (:func:`firm_split`)
    read = _readable(paras, firm)
    every = {p.n: p for p in (every_para or paras) if p.part == "body"}
    flat_of = {(p.part, p.n): vs.flat(p.text) for p in paras}
    of_row = {n: row for row in verify_tables.rows(data) for n in row.paragraphs}
    parts: list[list[vs.Statement] | tuple[Any, list[vs.Statement]]] = []
    done: set[tuple[int, int]] = set()
    seen: set[str] = set()
    for p in paras:
        row = of_row.get(p.n) if p.part == "body" else None
        if p.part in MORE_PARTS:
            parts.append(_more(name, p, firm, seen))
        elif row is None:
            parts.append(vs.statements([(name, p)], firm_texts, labels))
        elif (row.table, row.row) not in done:
            done.add((row.table, row.row))
            parts.append((row, _row_lines(name, row, read, every)))
    held = "\x00".join(vs.flat(st.text) for part in parts for st in (part[1] if isinstance(part, tuple) else part))
    out: list[vs.Statement] = []
    for part in parts:
        if not isinstance(part, tuple):
            out += part
            continue
        row, mine = part
        out += mine
        for n in [n for n in row.paragraphs if n in read]:  # a sentence no line holds is asked on its own
            raw = changes.sentences(read[n].text)
            out += [st for st in vs.statements([(name, read[n])], firm_texts, labels)
                    if vs.flat(_clean(raw[st.sentence - 1])) not in held]  # fmt: skip
    return [st for st in out if flat_of.get((st.part if st.part in _KINDS else "body", st.paragraph)) not in asked
            or states_fact(st.text, own)]  # fmt: skip


def _bump(d: dict[str, int], k: str) -> None:
    d[k] = d.get(k, 0) + 1


def conserve(every_para: Sequence[rs.Paragraph], paras: Sequence[rs.Paragraph], firm_texts: Sequence[str],
             lines: Sequence[vs.Statement]) -> dict[str, Any]:  # fmt: skip
    """Of every sentence the file prints (``every_para``, facts_parts ``paragraphs``), how many a line asked holds,
    and the rest by reason: ``excluded`` (``unchanged_from_base``, a revision's paragraph its base holds;
    ``firm_text``, a paragraph the firm's own examples or base hold whole that states no fact, or such a paragraph's
    sentence that states none (:func:`firm_split`); ``asked_despite_match`` counts the sentences asked though the
    firm's text holds their paragraph; the readers leave both kinds out),
    ``filtered`` (``no_letters``; ``authority_only``, a sentence that is legal authority alone, which the readers take
    out), ``dropped`` (any other, ``not_in_a_line``: the checking agent notes it, ``checker_unasked``)."""
    own = own_names(firm_texts)
    firm, asked = firm_split(paras, firm_texts, own)
    read = {(p.part, p.n) for p in paras}
    held = "\x00".join(vs.flat(st.text) for st in lines)
    got: dict[str, Any] = {"sentences": 0, "in_units": 0, "excluded": {}, "filtered": {}, "dropped": {},
                           "asked_despite_match": 0}  # fmt: skip
    for p in every_para:
        if not vs.flat(p.text):
            continue
        said = [s for s in changes.sentences(p.text) if s.strip()]
        got["sentences"] += len(said)
        if (p.part, p.n) not in read or vs.flat(p.text) in firm:
            for _s in said:
                _bump(got["excluded"], "unchanged_from_base" if (p.part, p.n) not in read else "firm_text")
            continue
        for sentence in said:
            clean = _clean(sentence)
            if clean and vs.flat(clean) in held:
                got["in_units"] += 1
                got["asked_despite_match"] += vs.flat(p.text) in asked
            elif vs.flat(p.text) in asked and not states_fact(clean, own):
                _bump(got["excluded"], "firm_text")
            elif not _LETTERS.search(clean):
                _bump(got["filtered"], "authority_only" if _LETTERS.search(sentence) else "no_letters")
            else:
                _bump(got["dropped"], "not_in_a_line")
    return got


#: A row's page is handed as the lines near the row's values and names: a window each side of every place the page
#: prints one, at most EXCERPT_MAX in all (about a quarter of a page): first the first place each of the row's amounts
#: is printed, then its other amounts, then its dates and names, each window narrowed to the room left; a page not
#: much longer than that is handed whole.
EXCERPT_RADIUS, EXCERPT_MAX = 250, 1_100
#: The narrowest window kept each side of a value when room runs short.
EXCERPT_NEAR = 60
EXCERPT_HEAD = "(an excerpt: the lines of this page near the row's values and names)"


def _spots(page: str, row: str) -> tuple[list[int], list[int], list[int]]:
    """(the first place the page prints each of the row's amounts, the other places it prints one, where one of its
    dates or names)."""
    from packs.law_ca.chronology import values
    from document_deliverables.support import verify_found

    low, first, money, other = page.lower(), [], [], []
    for c in rs.cents(row):
        at = [m.start() for m in vs._DOLLARS.finditer(page) if c in rs.cents(m.group(0) if "$" in m.group(0)
              else "$" + m.group(0))]  # fmt: skip
        at = sorted(set(at + [m.start() for m in verify_found._amount(c).finditer(page)]))
        first += at[:1]
        money += at[1:]
    dates = rs.dates(row)
    other += [a for a, _b, iso in values.date_spans(page) if iso in dates]
    for w in rs._words_of([row]) - rs.ordinary():
        if len(w) >= 4 and (i := low.find(w)) >= 0:
            other.append(i)
    taken = set(first)
    return sorted(taken), sorted(set(money) - taken), sorted(set(other) - taken - set(money))


def _union(spans: list[list[int]]) -> list[list[int]]:
    out: list[list[int]] = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def excerpt(page: str, row: str) -> str:
    """The lines of ``page`` near what ``row`` says, each window once, in page order: the window around the first
    place each of its amounts is printed first, then those around its other amounts, its dates and its names, each
    narrowed to the room left; the page whole when it is short or none of them is on it."""
    first, money, other = _spots(page, row)
    if len(page) <= EXCERPT_MAX * 1.2 or not (first or other):
        return page
    spans: list[list[int]] = []
    for i in [*first, *money, *other]:  # amounts before dates and names, each window narrowed to the room left
        room = EXCERPT_MAX - sum(b - a for a, b in spans)
        if room < 2 * EXCERPT_NEAR:
            break
        r = min(EXCERPT_RADIUS, room // 2)
        spans = _union([*spans, [max(0, i - r), min(len(page), i + r)]])
    return EXCERPT_HEAD + "\n" + "\n...\n".join(page[a:b].strip() for a, b in spans)


def count(units: Sequence[Any]) -> int:
    """How many table rows the units read (the dry run's ``table_rows``)."""
    return len({(u.context["file"], k) for u in units for st in u.context.get("lines", []) if (k := row_key(st))})


__all__ = [
    "firm_split",
    "own_names",
    "states_fact",
    "EXCERPT_HEAD",
    "EXCERPT_MAX",
    "PROSE_WORDS",
    "conserve",
    "count",
    "excerpt",
    "is_row",
    "row_key",
    "statements",
]
