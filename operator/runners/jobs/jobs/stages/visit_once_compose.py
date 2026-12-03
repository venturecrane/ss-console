"""`visit_once`, one visit: facts, merge per label, invented test, compose,
code check, repair per heading, net, reader, accept (``visit_once``'s
docstring has the rules). Split out of ``visit_once.py`` so neither module
crosses the size ceiling; ``visit_once`` re-exports what it uses.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from . import merge_falsify as mf, visit_once_check as C, visit_once_collapse as VC
from .base import StageRun

if TYPE_CHECKING:
    from .visit_once import Visit

PIECE_PAGES = 12
PUT_BACK_SHARE = 0.40
READER_ROUNDS = 2


@dataclass
class Sent:
    text: str
    pages: frozenset[C.Page]
    ids: list[str]
    heading: str


@dataclass
class Result:
    status: str  # composed | kept (the merged entry: shorter, says nothing twice) | fell_back
    reason: str = ""
    text: str = ""
    words_before: int = 0
    words_after: int = 0
    net: int = 0
    reader: int = 0
    invented: int = 0
    repeats: int = 0


@dataclass
class Ctx:
    sr: StageRun
    calls: Any
    hd: mf.Headings
    table: dict[str, str]
    ptexts: dict[C.Page, str]
    page_of: dict[str, C.Page]  # page id -> (exhibit, page)
    pieces: dict[str, list[str]]  # piece id -> page ids
    facts: dict[str, list[Any]] = field(default_factory=dict)
    page_dates: dict[C.Page, set[str]] = field(default_factory=dict)  # page -> dates of union entries citing it


def page_id(p: C.Page) -> str:
    return f"E{p[0]}p{p[1]}"


def cut_pieces(eligible: list[Visit]) -> dict[str, list[str]]:
    """Per file, the pages any ELIGIBLE visit cites, page order, 12 a piece:
    the cut never moves with the selection, so a resume's pieces (and their
    saved answers) are the first start's."""
    by_ex: dict[int, set[int]] = {}
    for v in eligible:
        for ex, pg in v.pages:
            by_ex.setdefault(ex, set()).add(pg)
    out: dict[str, list[str]] = {}
    for ex, pgs in sorted(by_ex.items()):
        ps = sorted(pgs)
        for k in range(0, len(ps), PIECE_PAGES):
            out[f"x{ex}-{k // PIECE_PAGES}"] = [page_id((ex, p)) for p in ps[k : k + PIECE_PAGES]]
    return out


def page_dates(visits: list[Visit]) -> dict[C.Page, set[str]]:
    """Each cited page -> the dates of the union entries citing it."""
    out: dict[C.Page, set[str]] = {}
    for v in visits:
        m = mf.DATE_LINE.match(v.text.splitlines()[0].strip()) if v.text.strip() else None
        iso = f"{m.group(3)}-{m.group(1)}-{m.group(2)}" if m else "?"
        for pg in C.cites_of(v.text).pages:
            out.setdefault(pg, set()).add(iso)
    return out


def _other_date(c: Ctx, iso: str, f: Any) -> bool:
    """An undated fact one of whose pages a union entry of another date cites."""
    pages = {c.page_of[str(x)] for x in f.pages if str(x) in c.page_of}
    return any(c.page_dates.get(pg, set()) - {iso} for pg in pages)


def _visit_facts(c: Ctx, v: Visit) -> list[Any]:
    want = {page_id(p) for p in v.pages}
    need = [pid for pid, pages in c.pieces.items() if want & set(pages)]
    todo = [(pid, [(x, c.ptexts[c.page_of[x]]) for x in c.pieces[pid]]) for pid in need if pid not in c.facts]
    if todo:
        c.facts.update(c.calls.facts(c.sr, todo))
    if any(pid not in c.facts for pid in need):
        raise RuntimeError("a piece's facts were not read")
    iso, seen, out = v.entry.iso if v.entry else "", set(), []
    for pid in need:
        for f in c.facts[pid]:
            d = C.norm_date(getattr(f, "date", ""))
            if f.id in seen or not (want & set(map(str, f.pages))) or (d and d != iso):
                continue
            if not d and _other_date(c, iso, f):
                continue
            seen.add(f.id)
            out.append(f)
    return out


def _fact_pages(c: Ctx, v: Visit, f: Any) -> frozenset[C.Page]:
    return frozenset(c.page_of[str(x)] for x in f.pages if str(x) in c.page_of and c.page_of[str(x)] in v.pages)


def _merged_sents(c: Ctx, v: Visit, facts: list[Any]) -> list[Sent]:
    by_label: dict[str, list[Any]] = {}
    for f in facts:
        by_label.setdefault(f.label if f.label in C.LABELS else "other", []).append(f)
    out: list[Sent] = []
    for label, group in by_label.items():
        h = C.heading_for(label, c.hd, c.table)
        by_id = {f.id: f for f in group}
        covered: set[str] = set()
        for text, ids in c.calls.merge_label(c.sr, label, group):  # rule 5 is applied inside
            ids = [i for i in ids if i in by_id]
            if not ids:
                continue
            covered.update(ids)
            out.append(Sent(text, frozenset().union(*(_fact_pages(c, v, by_id[i]) for i in ids)), ids, h))
        out += [Sent(f.text, _fact_pages(c, v, f), [f.id], h) for f in group if f.id not in covered]
    return [s for s in out if s.pages]


def _keep_true(c: Ctx, sents: list[Sent], r: Result) -> list[Sent]:
    kept = []
    for s in sents:
        if C.invented(s.text, s.pages, c.ptexts):
            r.invented += 1
        else:
            kept.append(s)
    return kept


def _render(c: Ctx, e: C.Entry, sents: list[Sent], back: list[C.Para]) -> str:
    sections: dict[str, list[C.Item]] = {}
    for i, s in enumerate(sents):
        sections.setdefault(s.heading, []).append(C.Item(C.clean_sentence(s.text), s.pages, order=i))
    for p in back:
        sections.setdefault(p.heading, []).append(C.Item(p.raw, frozenset(p.cites.pages), raw=True, order=-1))
    return C.compose(e.date_line, e.provider, sections, c.hd)


def _repair(c: Ctx, v: Visit, sents: list[Sent], facts: list[Any], miss: C.Missing, r: Result) -> list[Sent]:
    e = v.entry
    assert e is not None
    by_fact = {f.id: f for f in facts}
    by_para = {p.pid: p for p in e.paras}
    for h in sorted({p.heading for p in e.paras if miss.carried_by(p)}, key=c.hd.index):
        mine = [s for s in sents if s.heading == h]
        items = [(p.pid, mf.split_cited(p.raw)[0], miss.labels(p)) for p in e.paras
                 if p.heading == h and miss.carried_by(p)]  # fmt: skip
        got = c.calls.repair(c.sr, h, [(s.text, s.ids) for s in mine], items)
        new = []
        for text, ids in got or []:
            pages = frozenset().union(
                *(_fact_pages(c, v, by_fact[i]) for i in ids if i in by_fact),
                *(frozenset(by_para[i].cites.pages) for i in ids if i in by_para),
            )
            if pages:
                new.append(Sent(text, pages, list(ids), h))
        new = _keep_true(c, new, r)
        if new:
            sents = [s for s in sents if s.heading != h] + new
    return sents


def compose_visit(c: Ctx, v: Visit) -> Result:
    e = v.entry
    assert e is not None
    r = Result("fell_back", words_before=v.words, words_after=v.words, text=v.text)
    facts = _visit_facts(c, v)
    sents = _keep_true(c, _merged_sents(c, v, facts), r)
    final = _render(c, e, sents, [])
    miss = C.missing(e, final)
    if miss:
        sents = _repair(c, v, sents, facts, miss, r)
        final = _render(c, e, sents, [])
    done: set[str] = set()
    back = C.put_back(e, C.missing(e, final), {}, done)
    r.net = len(back)
    final = _render(c, e, sents, back)
    last_empty = True
    for _ in range(READER_ROUNDS):
        ids = c.calls.reader(c.sr, [(p.pid, p.raw) for p in e.paras], final)
        if ids is None:
            r.reason = "the reader's reply did not parse"
            return r
        new = C.put_back_ids(e, [i for i in ids if i not in done], {}, done)
        last_empty = not new
        if last_empty:
            break
        r.reader += len(new)
        back += new
        final = _render(c, e, sents, back)
    final = _render(c, e, VC.drop_said(VC.collapse(sents), back), back)  # after every request: saved answers hold
    return _accept(c, e, final, back, last_empty, r)


def _accept(c: Ctx, e: C.Entry, final: str, back: list[C.Para], last_empty: bool, r: Result) -> Result:
    words, back_words = C.words(final), sum(C.words(p.raw) for p in back)
    why = C.falsified(e.text, final)
    if why is None and (left := C.missing(e, final)):
        why = f"the code check still finds {left.count()} item(s) missing"
    if why is None and not last_empty:
        why = "the reader's last round still found facts missing"
    if why is None and words > C.words(e.text):
        why = "the words grew"
    if why is None and back_words > PUT_BACK_SHARE * words:
        why = "put-back paragraphs over 40% of the entry"
    if why == "the words grew" and VC.states_once(e):
        r.status, r.reason = "kept", "the merged write-ups are shorter and say nothing twice"
        return r
    if why is not None:
        r.reason = why
        return r
    r.status, r.text, r.words_after = "composed", final.strip(), words
    r.repeats = C.cross_heading_repeats(final, c.hd)
    return r
