"""The fact-list writer's write: one visit's entry from its merged rows, never
from its pages. Paid through the `ask` it is given; $0 itself.

WRITE. One request (``prompts/visit-write-system.md``) gets the rows and the
word ceiling (``facts_check.ceiling``: ``levers.visit_words_per_row`` words a
row) and returns paragraphs, each under a heading of the firm's menu and
naming the rows it states. Code writes the date and facility lines and every
citation, from the pages of the rows each paragraph names, so a citation can
only name a page a row was read from. Over ``SPLIT_AT`` rows the rows are cut
by heading group (``GROUPS``) into separate requests over disjoint rows, and
the paragraphs are joined in menu order.

THE ORDER (checkpoint 2026-12-04: a repair after the shorten re-inflated
entries past their ceiling, and rows dropped to fit it passed):

1. WRITE.
2. CHECK, by code, in two levels (``unstated``): a row is stated when
   ``facts_check.stated`` finds it in one sentence, OR one paragraph holds all
   its numbers, side, site and degree words and half its content words, a
   negated row's cue in the same sentence as its finding word (a row written
   over two sentences, or as one item of a list sentence, is stated). Every
   number of the entry, "three days" included, must be held by some row.
   Rows failing both levels, or stray numbers, go to ONE repair request,
   checked again.
3. APPEND, by code: a row still failing both levels after the repair is
   written by code as one plain sentence from its fact clause at the end of
   the paragraph its category sits in, so it shares that paragraph's citation
   (``code_appended``). No row is ever missing from an entry.
4. LENGTH, measured after the appends as the entry counts it
   (``facts_check.words``: headings and text, citations and the two header
   lines out). Over ``OVER`` times the ceiling: ONE request to write it
   shorter. The shorter answer is checked again; one that drops a row or adds
   a stray number is refused and the longer one kept. Still over, it is kept
   and counted, never held. The same one request is made when a row is stated
   a second time (``restated``): it is told to state each listed row once, in
   the paragraph that names it, under the same refusal rule.
5. NAME, by code (``attach``), on the final paragraphs: a row no paragraph
   names is named by the paragraph that states it, else appended, so every
   row's pages are cited; the stray numbers are counted again on them.

CITATIONS (``entry``): the paragraphs under one heading are joined, up to
``JOIN_WORDS`` words a paragraph, and each paragraph ends with ONE citation of
the pages all its rows were read from, a run of pages as a range, one bracket
per file ("(FILE: a.pdf, p. 3-5, 9) (FILE: b.pdf, p. 2)"). One bracket per
file, not one bracket for all: ``assemble.substitute`` numbers exhibits one
FILE bracket at a time and ``merge_falsify.CITE`` reads one exhibit a bracket.

A stray number still there is held under the number class by ``visit_check``
(``held_numbers``). A repeat across paragraphs is reported only.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from ...stages.visit_check_negation import content
from ...stages.visit_check_rules import CITES, cite_text, number_keys, sentences
from . import facts_check as FC
from .facts_merge import Row, digits

#: Rows per write request before the rows are split by heading group.
SPLIT_AT = 250
GROUPS = (
    ("history", "complaint"),
    ("exam", "vital"),
    ("result",),
    ("impression",),
    ("treatment", "medication", "plan"),
)
#: An answer over this many times its ceiling is asked once to be shorter.
OVER = 1.1
#: Paragraphs under one heading are joined into one cited paragraph up to this many words.
JOIN_WORDS = 400
LEVER = "visit_words_per_row"
Ask = Callable[[str, Callable[[Any, int], Any], str], Any]


@dataclass
class Para:
    heading: str
    text: str
    rows: list[str]


@dataclass
class Written:
    paras: list[Para] = field(default_factory=list)
    ceiling: int = 0
    words: int = 0
    over: int = 0
    shortened: int = 0
    repaired: int = 0
    missing: list[str] = field(default_factory=list)
    stray: list[str] = field(default_factory=list)
    calls: int = 0
    #: Rows code wrote itself after the repair still missed them.
    appended: list[str] = field(default_factory=list)
    #: A shorter answer refused because it dropped a row or added a number.
    refused: int = 0
    #: Rows a paragraph states without naming them, named there by code so it cites their pages.
    attached: list[str] = field(default_factory=list)
    #: Rows the answer stated a second time (``restated``), before the one shorter request.
    restated: list[str] = field(default_factory=list)


def groups(rows: list[Row], split_at: int | None = None) -> list[list[Row]]:
    """The rows as one request, or over `split_at` (``SPLIT_AT``) as one per heading group (disjoint, in order)."""
    if len(rows) <= (SPLIT_AT if split_at is None else split_at):
        return [rows] if rows else []
    out = [[r for r in rows if r.cat in g] for g in GROUPS]
    rest = [r for r in rows if not any(r.cat in g for g in GROUPS)]
    return [g for g in out + [rest] if g]


def request(task: str, rows: list[Row], at_most: int, **more: Any) -> str:
    body: dict[str, Any] = {"task": task, "at_most_words": at_most,
                            "rows": [{"id": r.id, "cat": r.cat, "fact": r.fact, "neg": r.neg} for r in rows]}  # fmt: skip
    for k, v in more.items():
        if v:
            body[k] = v
    return json.dumps(body, indent=1, ensure_ascii=False)


def validator(rows: list[Row], hd: Any) -> Callable[[Any, int], list[Para] | None]:
    """A write answer as paragraphs: each under a heading of the menu, with
    text, naming at least one row of the request (else it could not be cited)."""
    ids = {r.id for r in rows}

    def check(data: Any, _attempt: int) -> list[Para] | None:
        got = data.get("paragraphs") if isinstance(data, dict) else None
        if not isinstance(got, list) or (rows and not got):
            return None
        out = []
        for p in got:
            h = hd.canon_heading(str(p.get("heading") or "")) if isinstance(p, dict) else None
            text = " ".join(CITES.sub(" ", str(p.get("text") or "")).split()) if isinstance(p, dict) else ""
            named = [str(x) for x in p.get("rows") or [] if str(x) in ids] if isinstance(p, dict) else []
            if h is None or not text or not named:
                return None
            out.append(Para(h, text, list(dict.fromkeys(named))))
        return out

    return check


def body(paras: list[Para]) -> str:
    return "\n\n".join(p.text for p in paras)


def words(paras: list[Para]) -> int:
    """The paragraphs' words as the entry counts them (``facts_check.words``): the headings after the first and
    the text; the date line, the facility line with its first heading, and the citations out."""
    if not paras:
        return 0
    lines, cur = ["date", f"facility | {paras[0].heading}"], paras[0].heading
    for p in paras:
        if p.heading != cur:
            lines, cur = lines + [p.heading], p.heading
        lines.append(p.text)
    return FC.words("\n".join(lines))


def _words_of(text: str) -> set[str]:
    return set(re.findall(r"[a-z]+", text.lower()))


def in_paragraph(row: Row, para: str) -> bool:
    """`row` stated across one paragraph: every number of it in a sentence naming the row's own words
    (``facts_check.anchored``), every side, site and degree word of it in `para` and half its content words,
    with its polarity (``facts_check.polarity``: a negated row's key words inside one sentence's negation, a
    positive row's finding words not only negated)."""
    text = digits(CITES.sub(" ", para))
    if not FC.anchored(row, sentences(text)):
        return False
    if not _words_of(row.fact) & FC.MUST_MATCH <= _words_of(text):
        return False
    have, want = set(content(text)), set(content(digits(row.fact)))
    if not set(content(row.site)) <= have or 2 * len(want & have) < len(want):
        return False
    return FC.polarity(row, text)


def _covers(a: Row, b: Row) -> bool:
    """Every content word of `b`'s fact is one of `a`'s."""
    return set(content(digits(b.fact))) <= set(content(digits(a.fact)))


def restated(rows: list[Row], paras: list[Para]) -> list[str]:
    """The rows stated a second time: named by two paragraphs, or stated whole (one sentence holding every
    content word of it, ``facts_check.stated`` on that sentence) in a paragraph that does not name it. A
    paragraph naming a row of its own that holds those words is not a repeat: two rows the record states
    (an impression that repeats a finding) are each kept."""
    by_id = {r.id: r for r in rows}
    out = []
    for r in rows:
        want = set(content(digits(r.fact)))
        if sum(r.id in p.rows for p in paras) > 1:
            out.append(r.id)
            continue
        for p in paras:
            if not want or r.id in p.rows or any(_covers(by_id[x], r) for x in p.rows if x in by_id):
                continue
            text = digits(CITES.sub(" ", p.text))
            pool = set(number_keys(text))
            if any(want <= set(content(s)) and FC.stated(r, [s], pool) for s in sentences(text)):
                out.append(r.id)
                break
    return out


def unstated(rows: list[Row], paras: list[Para]) -> list[Row]:
    """The rows neither one sentence (``facts_check.stated``) nor one paragraph (``in_paragraph``) states."""
    return [r for r in FC.missing_rows(rows, body(paras)) if not any(in_paragraph(r, p.text) for p in paras)]


def appended(rows: list[Row], missing: list[Row], paras: list[Para], hd: Any) -> list[Para]:
    """`paras` with each missing row written by code as one sentence from its fact clause, at the end of the
    last paragraph its category sits in (else the menu's last heading's), naming the row there so the
    paragraph's one citation takes its pages."""
    cat_of = {r.id: r.cat for r in rows}
    out = [Para(p.heading, p.text, list(p.rows)) for p in paras]
    for r in missing:
        home = next((p for p in reversed(out) if any(cat_of.get(x) == r.cat for x in p.rows)), None)
        home = home or next((p for p in reversed(out) if p.heading == hd.canon[-1]), None)
        if home is None:
            home = Para(hd.canon[-1], "", [])
            out.append(home)
        text = " ".join(r.fact.split()).rstrip(".;, ")
        home.text = f"{home.text} {text[:1].upper()}{text[1:]}.".strip()
        home.rows.append(r.id)
    order = {h: i for i, h in enumerate(hd.canon)}
    return sorted(out, key=lambda p: order.get(p.heading, len(order)))


def attach(rows: list[Row], paras: list[Para], hd: Any) -> tuple[list[Para], list[str], list[str]]:
    """(paragraphs, rows attached, rows appended): each row no paragraph names is named by the paragraph that
    states it (``unstated``), else written by code (``appended``), so every row's pages are cited."""
    out = [Para(p.heading, p.text, list(p.rows)) for p in paras]
    named = {rid for p in out for rid in p.rows}
    attached, gone = [], []
    for r in rows:
        if r.id in named:
            continue
        home = next((p for p in out if not unstated([r], [p])), None)
        if home is None:
            gone.append(r)
        else:
            home.rows.append(r.id)
            attached.append(r.id)
    return (appended(rows, gone, out, hd) if gone else out), attached, [r.id for r in gone]


def _ask(ask: Ask, task: str, rows: list[Row], at_most: int, hd: Any, key: str, w: Written, **more: Any) -> list[Para]:
    w.calls += 1
    return ask(request(task, rows, at_most, **more), validator(rows, hd), f"{key}.{task}")


def _shown(paras: list[Para]) -> list[dict[str, Any]]:
    return [{"heading": p.heading, "text": p.text, "rows": p.rows} for p in paras]


def write_group(ask: Ask, rows: list[Row], hd: Any, key: str, per_row: float, ignore: list[str]) -> Written:
    """One request's paragraphs, in THE ORDER: written, repaired once, missing rows appended by code, then
    shortened once if over, the shorter answer kept only when it still states every row."""
    w = Written(ceiling=FC.ceiling(rows, per_row))
    paras = _ask(ask, "write", rows, w.ceiling, hd, key, w)
    missing = unstated(rows, paras)
    stray = FC.stray_numbers(rows, body(paras), ignore)
    if missing or stray:
        w.repaired = 1
        paras = _ask(ask, "repair", rows, w.ceiling, hd, key, w, paragraphs=_shown(paras),
                     missing=[r.id for r in missing], stray=stray)  # fmt: skip
        missing = unstated(rows, paras)
        stray = FC.stray_numbers(rows, body(paras), ignore)
    w.missing = [r.id for r in missing]  # after the repair, before code wrote them
    if missing:
        paras, w.appended = appended(rows, missing, paras, hd), [r.id for r in missing]
    w.restated = restated(rows, paras)
    if words(paras) > OVER * w.ceiling or w.restated:
        w.shortened = 1
        short = _ask(ask, "shorten", rows, w.ceiling, hd, key, w, paragraphs=_shown(paras), restated=w.restated)
        if unstated(rows, short) or set(FC.stray_numbers(rows, body(short), ignore)) - set(stray):
            w.refused = 1
        else:
            paras = short
    paras, w.attached, more = attach(rows, paras, hd)
    w.appended += more
    # the final paragraphs' strays: an accepted shorter answer may have dropped one
    w.paras, w.words, w.stray = paras, words(paras), FC.stray_numbers(rows, body(paras), ignore)
    w.over = int(w.words > OVER * w.ceiling)
    return w


def write(ask: Ask, rows: list[Row], hd: Any, key: str, per_row: float, ignore: list[str]) -> Written:
    """The visit's paragraphs, one request or one per heading group (``groups``), joined in menu order."""
    out = Written()
    for n, g in enumerate(groups(rows), 1):
        w = write_group(ask, g, hd, f"{key}.g{n}", per_row, ignore)
        out.paras += w.paras
        out.ceiling += w.ceiling
        out.over += w.over
        out.shortened += w.shortened
        out.repaired += w.repaired
        out.missing += w.missing
        out.stray += w.stray
        out.calls += w.calls
        out.appended += w.appended
        out.refused += w.refused
        out.attached += w.attached
        out.restated += w.restated
    order = {h: i for i, h in enumerate(hd.canon)}
    out.paras.sort(key=lambda p: order.get(p.heading, len(order)))
    out.words = words(out.paras)
    out.over = int(out.words > OVER * out.ceiling)  # the visit's entry against the visit's ceiling
    return out


def joined(paras: list[Para], most: int = JOIN_WORDS) -> list[Para]:
    """Consecutive paragraphs under one heading as one, while the joined text stays within `most` words."""
    out: list[Para] = []
    for p in paras:
        last = out[-1] if out else None
        if last and last.heading == p.heading and len(f"{last.text} {p.text}".split()) <= most:
            out[-1] = Para(last.heading, f"{last.text} {p.text}", last.rows + [r for r in p.rows if r not in last.rows])
        else:
            out.append(Para(p.heading, p.text, list(p.rows)))
    return out


def entry(date: str, facility: str, paras: list[Para], by_id: dict[str, Row]) -> str:
    """The entry in the house form: the date line, the facility line naming the
    first heading, each further heading on its own line, the paragraphs under a
    heading joined (``joined``), every paragraph ending with ONE citation of the
    pages its rows were read from, pages as ranges, one bracket per file."""
    if not paras:
        return ""
    paras = joined(paras)
    lines = [date, f"{facility} | {paras[0].heading}"]
    cur = paras[0].heading
    for p in paras:
        if p.heading != cur:
            lines += ["", p.heading]
            cur = p.heading
        cites = {(c[1], c[2]) for rid in p.rows for c in by_id[rid].cites}
        lines += ["", f"{p.text} {cite_text(cites)}"]
    return "\n".join(lines)


def cite_words(entry_text: str) -> int:
    """The words the entry's citations take."""
    return sum(len(m.group(0).split()) for m in CITES.finditer(entry_text or ""))


def repeats(paras: list[Para], ignore: list[str]) -> int:
    return FC.repeats(body(paras), ignore)


__all__ = [
    "GROUPS",
    "JOIN_WORDS",
    "OVER",
    "SPLIT_AT",
    "Para",
    "Written",
    "cite_words",
    "entry",
    "groups",
    "in_paragraph",
    "joined",
    "repeats",
    "unstated",
    "write",
    "write_group",
]
