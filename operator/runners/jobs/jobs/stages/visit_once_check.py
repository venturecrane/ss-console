"""The code half of `visit_once` ($0, pure): read a union entry, compose an
entry from sentences, and check the composed entry against the union entry.

Every decision `visit_once` makes about what may leave a visit is made here,
over text, never by a model (docs/plans/chron-visit-once/plan.md):

* ``parse_entry``: the union entry as headings and cited paragraphs, with the
  same citation shapes ``merge_falsify`` reads.
* ``number_keys``: one value in one spelling, so "at 1430", 14:30 and 2:30 PM
  are one time, 12/30/24 and December 30, 2024 one date, and 1,200 and 1200
  one number. Built on ``values.fact_numbers``. A time is only ever a time: a
  bare "1430" is the number 1430 (a time only after "at"/"@" or before "hrs"),
  and "8:00" with no AM/PM is 08:00, never also 20:00 (2026-12-03 review: a
  time spelt as a bare number matched "glucose 145" to "at 1:45").
* ``missing``: per union PARAGRAPH, what it states (each number as often as it
  states it, negation, hedge and side words) that the final paragraphs citing
  one of its pages do not; and, per entry, the cited pages, bare exhibits and
  unresolved files the final entry lacks.
* ``invented``: a model sentence stating a number on none of the pages it
  cites.
* ``put_back``: each union paragraph still carrying a missing item returns
  whole, under its own heading, at its page-order position.
* ``compose``: an entry from heading -> items, sentences in page order,
  consecutive sentences with one citation set one paragraph, citations of one
  exhibit joined.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from collections import Counter
from typing import Iterable

from ..medchron.update.values import fact_number_list, fact_numbers
from . import merge_falsify as mf

Page = tuple[int, int]

MONTHS = {
    m: i
    for i, names in enumerate(
        (
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ),
        1,
    )
    for m in names
}
_MON = "|".join(sorted(MONTHS, key=len, reverse=True))
_MDY_NAME = re.compile(rf"\b({_MON})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I)
_DMY_NAME = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MON})\.?,?\s+(\d{{4}})\b", re.I)
_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_DASHED = re.compile(r"\b(\d{1,2})-(\d{1,2})-(\d{2}|\d{4})\b")
_THOUSANDS = re.compile(r"(?<![\d.,/:])(\d{1,3})((?:,\d{3})+)(?![\d,])")
_CITES = re.compile(mf.CITE.pattern + r"|\(Exhibit \d+[^()]*\)")
WORD = re.compile(r"[a-z]+")

NEGATION = frozenset("no not denies denied deny without negative none never absent unremarkable".split())
HEDGE = frozenset(
    "possible possibly probable probably likely unlikely suspected suspect suspicious questionable may might "
    "cannot uncertain versus vs".split()
)
SIDE = frozenset("left right bilateral bilaterally".split())
WATCHED = NEGATION | HEDGE | SIDE

LABELS = ("history", "exam", "results", "medications", "procedures", "assessment", "plan", "other")
#: Words in a firm heading that take a label, when the firm names no table.
_LABEL_CUES: dict[str, tuple[str, ...]] = {
    "history": ("history", "hpi", "complaint"),
    "exam": ("exam", "objective", "finding", "vital"),
    "results": ("result", "diagnostic", "imaging", "test", "lab"),
    "medications": ("medication", "prescri"),
    "procedures": ("procedure", "treatment rendered", "surger"),
    "assessment": ("diagnos", "assessment", "impression"),
    "plan": ("plan", "recommend"),
    "other": ("other",),
}


class BudgetStop(Exception):
    """The next model call would not fit the `visit_once` compose budget
    (raised before the call, from the stage's ``before_request`` guard)."""


class ParseError(ValueError):
    """The entry does not read as headings and cited paragraphs."""


# ---- values in every spelling -----------------------------------------------------
def prep(text: str) -> str:
    """Citations out; dates in one spelling (m/d/yyyy); thousands separators out."""
    t = _CITES.sub(" ", text or "")
    t = _MDY_NAME.sub(lambda m: f"{MONTHS[m.group(1).lower()]}/{int(m.group(2))}/{m.group(3)}", t)
    t = _DMY_NAME.sub(lambda m: f"{MONTHS[m.group(2).lower()]}/{int(m.group(1))}/{m.group(3)}", t)
    t = _ISO.sub(lambda m: f"{int(m.group(2))}/{int(m.group(3))}/{m.group(1)}", t)
    t = _DASHED.sub(lambda m: f"{int(m.group(1))}/{int(m.group(2))}/{m.group(3)}", t)
    return _THOUSANDS.sub(lambda m: m.group(1) + m.group(2).replace(",", ""), t)


def key_of(tok: str) -> str:
    """The one spelling a normalised value (``fact_numbers``) is compared in:
    a time as ``t HH:MM`` (AM/PM resolved when stated; "8:00" unstated is
    08:00), anything else as itself. A time never keys as a bare number."""
    m = re.fullmatch(r"t24 (\d{2}):(\d{2}(?::\d{2})?)", tok)
    if m:
        return f"t {int(m.group(1)):02d}:{m.group(2)}"
    m = re.fullmatch(r"t12 (\d{1,2}):(\d{2}(?::\d{2})?)([ap])m", tok)
    if m:
        return f"t {int(m.group(1)) % 12 + (12 if m.group(3) == 'p' else 0):02d}:{m.group(2)}"
    m = re.fullmatch(r"t\? (\d{1,2}):(\d{2}(?::\d{2})?)", tok)
    if m:
        return f"t {int(m.group(1)):02d}:{m.group(2)}"
    return tok


def keys_of(tok: str) -> frozenset[str]:
    return frozenset({key_of(tok)})


def number_keys(text: str) -> list[frozenset[str]]:
    """The values `text` states outside its citations, each as its key set."""
    return [keys_of(t) for t in sorted(fact_numbers(prep(text)))]


def value_counts(text: str) -> Counter[str]:
    """Each value `text` states outside its citations, as often as it states it."""
    return Counter(key_of(t) for t in fact_number_list(prep(text)))


def key_pool(text: str) -> set[str]:
    return {k for ks in number_keys(text) for k in ks}


def watched(text: str) -> set[str]:
    return set(WORD.findall(_CITES.sub(" ", text or "").lower())) & WATCHED


def words(text: str) -> int:
    return len((text or "").split())


# ---- citations ---------------------------------------------------------------------
@dataclass
class Cites:
    pages: set[Page] = field(default_factory=set)
    bare: set[int] = field(default_factory=set)
    files: set[str] = field(default_factory=set)


def expand(spec: str, cap: int = 500) -> list[int]:
    out: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        a, _, b = part.partition("-")
        try:
            lo, hi = int(a), int(b or a)
        except ValueError:
            continue
        out.extend(range(lo, min(hi, lo + cap) + 1))
    return out


def cites_of(text: str) -> Cites:
    c = Cites()
    for raw in mf.CITE.findall(text or ""):
        if raw.startswith("(FILE:"):
            c.files.add(mf.norm_cite(raw))
            continue
        m = re.match(r"\(Exhibit (\d+)(?: - p\. ([0-9,\s\-]+))?\)", raw)
        if not m:
            continue
        ex = int(m.group(1))
        if m.group(2):
            c.pages |= {(ex, p) for p in expand(m.group(2))}
        else:
            c.bare.add(ex)
    return c


def cite_text(pages: Iterable[Page]) -> str:
    """``(Exhibit 4 - p. 3, 15, 27) (Exhibit 6 - p. 2)``: one citation per exhibit."""
    by: dict[int, list[int]] = {}
    for ex, p in sorted(set(pages)):
        by.setdefault(ex, []).append(p)
    return " ".join(f"(Exhibit {ex} - p. {', '.join(str(p) for p in ps)})" for ex, ps in sorted(by.items()))


# ---- the union entry -------------------------------------------------------------------
@dataclass
class Para:
    pid: str
    heading: str
    raw: str
    cites: Cites

    @property
    def first(self) -> tuple[int, int]:
        return min(self.cites.pages) if self.cites.pages else (10**9, 10**9)


@dataclass
class Entry:
    date_line: str
    provider: str
    label: str
    paras: list[Para]
    text: str

    @property
    def iso(self) -> str:
        m = mf.DATE_LINE.match(self.date_line)
        return f"{m.group(3)}-{m.group(1)}-{m.group(2)}" if m else ""

    def cites(self) -> Cites:
        return cites_of(self.text)


def parse_entry(text: str, hd: mf.Headings) -> Entry:
    lines = [ln.rstrip() for ln in text.strip().splitlines()]
    if len(lines) < 2:
        raise ParseError("entry shorter than its two-line header")
    m = mf.DATE_LINE.match(lines[0].strip())
    if not m:
        raise ParseError("bad date line")
    head = lines[1].strip()
    if "|" not in head:
        raise ParseError("provider line without '|'")
    provider, _, first = head.rpartition("|")
    cur = hd.canon_heading(first)
    if cur is None:
        raise ParseError("unknown first heading")
    paras: list[Para] = []
    buf: list[str] = []
    for raw in lines[2:]:
        line = raw.strip()
        if not line:
            if buf:
                raise ParseError("uncited paragraph")
            continue
        if not buf:
            h = hd.canon_heading(line)
            if h is not None:
                cur = h
                continue
        buf.append(line)
        if mf.CITE_END.search(line):
            joined = " ".join(buf)
            paras.append(Para(f"P{len(paras) + 1}", cur, joined, cites_of(joined)))
            buf = []
    if buf:
        raise ParseError("uncited paragraph")
    if not paras:
        raise ParseError("no cited paragraph")
    return Entry(lines[0].strip(), provider.strip(), (m.group(4) or "").strip(), paras, text.strip())


def provider_of(text: str) -> str:
    lines = text.strip().splitlines()
    return lines[1].rpartition("|")[0].strip() if len(lines) > 1 and "|" in lines[1] else ""


# ---- the code check ---------------------------------------------------------------------
@dataclass
class Lost:
    """What one union paragraph states that the final paragraphs citing one
    of its pages do not."""

    numbers: list[str] = field(default_factory=list)
    tokens: set[str] = field(default_factory=set)


@dataclass
class Missing:
    paras: dict[str, Lost] = field(default_factory=dict)  # union paragraph id -> what it lost
    pages: set[Page] = field(default_factory=set)
    bare: set[int] = field(default_factory=set)
    files: set[str] = field(default_factory=set)

    def __bool__(self) -> bool:
        return bool(self.paras or self.pages or self.bare or self.files)

    def count(self) -> int:
        n = sum(len(x.numbers) + len(x.tokens) for x in self.paras.values())
        return n + len(self.pages) + len(self.bare) + len(self.files)

    def carried_by(self, p: Para) -> bool:
        """The union paragraph lost a value or word, or cites what is missing."""
        c = p.cites
        return p.pid in self.paras or bool(self.pages & c.pages or self.bare & c.bare or self.files & c.files)

    def labels(self, p: Para) -> list[str]:
        """What `p` lost, in words a repair prompt can be given."""
        lost = self.paras.get(p.pid) or Lost()
        out = [n.removeprefix("t ") for n in lost.numbers] + sorted(lost.tokens)
        return out + [f"Exhibit {e} p. {pg}" for e, pg in sorted(self.pages & p.cites.pages)]


def cited_blocks(text: str) -> list[tuple[str, Cites]]:
    """The paragraphs of an entry that carry a citation (headings and the
    header lines carry none), split at blank lines."""
    out = []
    for block in re.split(r"\n\s*\n", text or ""):
        c = cites_of(block)
        if c.pages or c.bare or c.files:
            out.append((block, c))
    return out


def missing(entry: Entry, final_text: str) -> Missing:
    """Everything the union entry states that the final entry does not. A
    number, negation, hedge or side word counts as kept only when a final
    paragraph citing one of the union paragraph's own pages states it, as
    often as the union paragraph does (2026-12-03 review: one "4" anywhere in
    the entry kept both "Ondansetron 4 mg" and "Morphine 4 mg")."""
    fin = cited_blocks(final_text)
    out = Missing()
    for p in entry.paras:
        c = p.cites
        near = [t for t, fc in fin if fc.pages & c.pages or fc.bare & c.bare or fc.files & c.files]
        have = Counter[str]()
        for t in near:
            have += value_counts(t)
        need = value_counts(p.raw)
        lost = Lost(sorted(k for k, n in need.items() if have[k] < n), watched(p.raw) - watched(" ".join(near)))
        if lost.numbers or lost.tokens:
            out.paras[p.pid] = lost
    u, f = entry.cites(), cites_of(final_text)
    out.pages, out.bare, out.files = u.pages - f.pages, u.bare - f.bare, u.files - f.files
    return out


def falsified(union_text: str, final_text: str) -> str | None:
    """The stage falsifier for one entry: every citation of the union present,
    date line and provider name unchanged. None when it holds."""
    u, f = cites_of(union_text), cites_of(final_text)
    if u.pages - f.pages or u.bare - f.bare or u.files - f.files:
        return "a citation of the union entry is missing"
    ul, fl = union_text.strip().splitlines(), final_text.strip().splitlines()
    if not fl or ul[0].strip() != fl[0].strip():
        return "the date line changed"
    if provider_of(union_text) != provider_of(final_text):
        return "the provider name changed"
    return None


def invented(text: str, pages: Iterable[Page], page_texts: dict[Page, str]) -> bool:
    """A model sentence states a number on none of the pages it cites."""
    keys = number_keys(text)
    if not keys:
        return False
    pool: set[str] = set()
    for p in pages:
        pool |= key_pool(page_texts.get(p, ""))
    return any(not (ks & pool) for ks in keys)


# ---- compose ---------------------------------------------------------------------------
@dataclass
class Item:
    """A composed sentence (``raw`` False) or a union paragraph put back whole."""

    text: str
    pages: frozenset[Page]
    raw: bool = False
    order: int = 0  # ties in page order keep this

    @property
    def first(self) -> tuple[int, int]:
        return min(self.pages) if self.pages else (10**9, 10**9)


def clean_sentence(text: str) -> str:
    t = re.sub(r"\s+", " ", _CITES.sub(" ", text or "")).strip()
    t = re.sub(r"\s+([.,;:])", r"\1", t)
    if t and t[-1] not in ".!?":
        t += "."
    return t


def heading_for(label: str, hd: mf.Headings, table: dict[str, str] | None = None) -> str:
    """The firm heading a fact label goes under: the firm's table, else the
    first heading whose name carries the label's cue, else the last heading."""
    want = (table or {}).get(label)
    if want and hd.canon_heading(want):
        return str(hd.canon_heading(want))
    for cue in _LABEL_CUES.get(label, ()):
        for h in hd.canon:
            if cue in h.lower():
                return h
    return hd.canon[-1]


def compose(date_line: str, provider: str, sections: dict[str, list[Item]], hd: mf.Headings) -> str:
    heads = sorted((h for h, items in sections.items() if items), key=hd.index)
    if not heads:
        return ""
    out = [date_line, f"{provider} | {heads[0]}", ""]
    for h in heads:
        if h != heads[0]:
            out += [h, ""]
        items = sorted(sections[h], key=lambda it: (it.first, it.order))
        seen: set[tuple[str, frozenset[Page]]] = set()
        run: list[Item] = []

        def flush() -> None:
            if run:
                out.extend([" ".join(it.text for it in run) + " " + cite_text(run[0].pages), ""])
                run.clear()

        for it in items:
            k = (mf.norm_text(it.text), it.pages)
            if k in seen:
                continue
            seen.add(k)
            if it.raw:
                flush()
                out.extend([it.text, ""])
                continue
            if run and run[-1].pages != it.pages:
                flush()
            run.append(it)
        flush()
    return "\n".join(out).rstrip() + "\n"


def put_back(entry: Entry, miss: Missing, sections: dict[str, list[Item]], done: set[str]) -> list[Para]:
    """Each union paragraph still carrying a missing item, whole, with its
    citation, under its own heading; `done` names those already returned."""
    back = []
    for p in entry.paras:
        if p.pid in done or not miss.carried_by(p):
            continue
        done.add(p.pid)
        sections.setdefault(p.heading, []).append(Item(p.raw, frozenset(p.cites.pages), raw=True, order=-1))
        back.append(p)
    return back


def put_back_ids(entry: Entry, ids: Iterable[str], sections: dict[str, list[Item]], done: set[str]) -> list[Para]:
    by = {p.pid: p for p in entry.paras}
    back = []
    for i in ids:
        p = by[i]
        if p.pid in done:
            continue
        done.add(p.pid)
        sections.setdefault(p.heading, []).append(Item(p.raw, frozenset(p.cites.pages), raw=True, order=-1))
        back.append(p)
    return back


def cross_heading_repeats(text: str, hd: mf.Headings) -> int:
    """Paragraph pairs under different headings with equal numbers and word
    overlap >= 0.8. Counted, left in."""
    try:
        e = parse_entry(text, hd)
    except ParseError:
        return 0
    n = 0
    ps = [(p.heading, frozenset(k for ks in number_keys(p.raw) for k in ks), mf.tokens(mf.split_cited(p.raw)[0]))
          for p in e.paras]  # fmt: skip
    for i in range(len(ps)):
        for j in range(i + 1, len(ps)):
            (ha, na, ta), (hb, nb, tb) = ps[i], ps[j]
            if ha != hb and na and na == nb and mf.jaccard(ta, tb) >= 0.8:
                n += 1
    return n


def norm_date(raw: str | None) -> str:
    """A fact's date as YYYY-MM-DD, or "" when it names none we read."""
    s = (raw or "").strip()
    if not s:
        return ""
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})", s)
    if m:
        y = int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0)
        return f"{y:04d}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    return "?" + s  # a date we cannot read never equals a visit's
