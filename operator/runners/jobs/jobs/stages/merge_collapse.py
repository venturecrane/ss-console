"""A visit is stated once: the sentence collapse inside one merged entry.

WHY (2026-12-02, chron-visit-once). A map window is at most 12 pages of one
file, so a visit printed in two exhibits, or read in two windows of one file,
is written once per window. The merge dropped a paragraph only on exact text
with the same citation, and a single-fragment visit skipped the merge, so 47%
of the words of a delivered chronology restated the same visit.

Per heading of one entry, every sentence (`merge_falsify.units`) is tested
against every other by `merge_falsify.restates`; a dropped sentence's
citations are placed directly after the sentence that survives it, so every
survivor cites both sources. Tier 2 (every content word, not a contiguous
run) needs `same_source`: every page the dropped sentence cites has an
identical page-text partner (`exhibit_merge.text_sig`) among the pages the
survivor cites (each sentence's own citations, never its paragraph's). A page
whose signature occurs more than once in its own exhibit (a fax cover, a
rights page) is never a partner, and two sentences of one fragment are never
same-source (one writer stating a dose twice is two administrations). No page
text means tier 1 only.

Two sentences citing different pages are `across` (`merge_falsify.restates_tier`):
no reworded or hedged survivor absorbs either. Two sentences of one fragment
citing different pages are two events ("Patient vomited." on p. 3 and p. 7)
unless those pages read the same (2026-12-02 review, issues 1, 2, 4 and 5).

`merge_lost` (checks 4 and 6 of `merge_falsify.check`) proves afterwards, from
the texts alone, that every dropped sentence's facts are carried.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from . import merge_block as MB, merge_falsify as mf, merge_items as MI
from .exhibit_merge import text_sig
from .strip import expand

Pages = Mapping[int, Sequence[str]]


class Sigs(dict[tuple[int, int], str]):
    """(exhibit, page) -> text signature, with the page text itself
    (`texts`, for `merge_block.same_block`). A plain dict works too: then
    there is no page text and no block is ever matched."""

    texts: "MB.Texts | None" = None


def _texts(sigs: Mapping[tuple[int, int], str]) -> "MB.Texts | None":
    return getattr(sigs, "texts", None)


PAGED = re.compile(r"\(Exhibit (\d+) - p\. ([0-9,\s\-]+)\)")


def page_sigs(pages: Pages | None) -> Sigs:
    """(exhibit, page) -> text signature (index 0 of an exhibit's texts is
    p. 1); a signature that occurs more than once in its own exhibit is
    marked REPEATED: it says two pages read the same, never a copy partner."""
    out = Sigs()
    out.texts = MB.Texts(pages) if pages else None
    for ex, texts in (pages or {}).items():
        sigs = [text_sig(t or "") for t in texts]
        counts = Counter(s for s in sigs if s)
        for i, s in enumerate(sigs, 1):
            if s:
                out[(int(ex), i)] = s if counts[s] == 1 else REPEATED + s
    return out


REPEATED = "~"


def same_text(b: frozenset[tuple[int, int]] | None, a: frozenset[tuple[int, int]] | None, sigs: Sigs) -> bool:
    """Both citations resolve and their pages read the same, page for page."""
    if not b or not a or not all(q in sigs for q in b | a):
        return False
    return {sigs[q].lstrip(REPEATED) for q in b} == {sigs[q].lstrip(REPEATED) for q in a}


def cited_pages(cite: str) -> frozenset[tuple[int, int]] | None:
    """Every (exhibit, page) a citation string names; None when any citation
    in it has no page (a whole exhibit, a file name): no page text then."""
    pages: set[tuple[int, int]] = set()
    for c in mf.CITE.findall(cite):
        m = PAGED.fullmatch(c)
        if m is None:
            return None
        try:
            pages |= {(int(m.group(1)), p) for p in expand(re.sub(r"\s+", "", m.group(2)))}
        except ValueError:
            return None
    return frozenset(pages) or None


def same_source(b: frozenset[tuple[int, int]] | None, a: frozenset[tuple[int, int]] | None, sigs: Sigs) -> bool:
    if not b or not a or not sigs:
        return False
    have = {sigs[q] for q in a if q in sigs and not sigs[q].startswith(REPEATED)}
    return all(q in sigs and sigs[q] in have for q in b)


Frags = frozenset[int]
#: The fragments (map windows) a sentence's citations came from.
FragOf = Callable[[Sequence[str]], Frags]


@dataclass(eq=False)
class Sent:
    prose: str
    norm: str
    cites: list[str]
    para: "Para"
    pos: int
    pages: frozenset[tuple[int, int]] | None
    frags: Frags
    span: mf.Span
    #: a sentence that wraps a line break is never dropped (it may survive)
    droppable: bool
    #: first sentence of its citation group: the only place a moved citation
    #: covers this sentence alone (2026-12-02 bug review, item 2)
    leads: bool = True
    extra: list[str] = field(default_factory=list)
    to: "Sent | None" = None
    #: a list split (`merge_items`): the text that replaces this sentence,
    #: its citations included ("" removes it)
    rewrite: str | None = None


@dataclass(eq=False)
class Para:
    heading: str
    prose: str
    cite: str
    #: the paragraph as written, its line breaks kept
    raw: str
    frozen: bool
    sents: list[Sent] = field(default_factory=list)


@dataclass(frozen=True)
class Drop:
    tier: str
    heading: str
    dropped: str
    dropped_cites: tuple[str, ...]
    survivor: str
    survivor_cites: tuple[str, ...]
    #: the drop relied on an equivalence-table entry (`merge_words.EQUIV`)
    equiv: bool = False
    #: the matched block it relied on (`merge_block`), else None
    block: MB.Hit | None = None
    #: the block lifted the clinical-values rule for it
    lifted: bool = False


@dataclass
class Collapse:
    drops: list[Drop] = field(default_factory=list)
    #: (sentence, the sentence it restates) kept only by the clinical-values rule
    refused: list[tuple[str, str]] = field(default_factory=list)
    #: the entry as written before the collapse (`merge.merge_detail`)
    plain: str | None = None
    #: cluster number -> its entry before the collapse (`merge.merge_all_detail`)
    plains: dict[int, str] = field(default_factory=dict)


def para(heading: str, raw: str, frag_of: FragOf, pos: int) -> Para:
    """`raw`: the paragraph's lines joined by line breaks."""
    prose, cite = mf.split_cited(raw.replace("\n", " "))
    spans = mf.unit_spans(raw)
    p = Para(heading, prose, cite, raw, mf.FILE_CITE.search(raw) is not None or not spans)
    p.frozen = p.frozen or any(not u.cites for u in spans)
    p.sents = [
        Sent(
            u.prose,
            mf.norm_text(u.prose),
            list(u.cites),
            p,
            pos + i,
            cited_pages(" ".join(u.cites)),
            frag_of(u.cites),
            u,
            "\n" not in raw[u.start : u.end],
            i == 0 or bool(spans[i - 1].own),
        )
        for i, u in enumerate(spans)
    ]
    return p


def frags_by_page(fragments: Sequence[str]) -> FragOf:
    """For text written from several fragments (a model's merge of a
    cluster): the fragments that cite any page a sentence cites; every
    fragment when a citation has no page, so one writer is assumed."""
    every = frozenset(range(len(fragments)))
    by_page: dict[tuple[int, int], set[int]] = {}
    for fi, f in enumerate(fragments):
        for q in cited_pages(" ".join(mf.CITE.findall(f))) or ():
            by_page.setdefault(q, set()).add(fi)

    def of(cites: Sequence[str]) -> Frags:
        qs = cited_pages(" ".join(cites))
        if not qs:
            return every
        return frozenset(fi for q in qs for fi in by_page.get(q, every))

    return of


@dataclass(frozen=True)
class Why:
    tier: str | None
    hit: MB.Hit | None = None
    same_source: bool = False


def _restates(b: Sent, a: Sent, sigs: Sigs) -> Why:
    """The tier b drops onto a by, CLINICAL_REFUSED, or None. Never two
    sentences with one citation (distinct lines of one form); one writer
    citing two pages states two events unless the pages read the same. Where
    the whole pages are no copies, a matched block (`merge_block`) may stand
    in for them."""
    if set(b.cites) == set(a.cites):
        return Why(None)
    one_writer = bool(b.frags & a.frags)
    if one_writer and not same_text(b.pages, a.pages, sigs):
        return Why(None)
    ss = not one_writer and same_source(b.pages, a.pages, sigs)
    t = mf.restates_tier(b.prose, a.prose, ss, across=True)
    if ss or one_writer or t not in (None, mf.CLINICAL_REFUSED):
        return Why(t, None, ss)
    t2 = mf.restates_tier(b.prose, a.prose, False, across=True, block=True)
    if t2 in (None, mf.CLINICAL_REFUSED):
        return Why(t)
    hit = MB.same_block(b.prose, a.prose, b.pages, a.pages, _texts(sigs))
    return Why(t2, hit) if hit else Why(t)


def _list_safe(b: Sent, a: Sent) -> bool:
    """A list (`merge_items.parse`) drops whole only onto the same list: a
    survivor naming more items would cite b's source for items b never read
    (the falsifier's per-citation list check), and a sentence never drops
    onto a list ("Lumbar strain." onto "Lumbar strain, cervical strain,
    concussion." would cite its page for the other two)."""
    pb, pa = MI.parse(b.prose), MI.parse(a.prose)
    if pb is None or pa is None:
        return pb is None and pa is None
    return pa.head == pb.head and pa.keys == pb.keys


def _decide(b: Sent, sents: list[Sent], sigs: Sigs) -> tuple[Sent | None, Why, Sent | None]:
    """(the sentence b drops onto, why; a sentence b restates that only the
    clinical-values rule keeps it from). `_place` then refuses a survivor
    whose moved citation would cover more than it."""
    refused = None
    for a in sents:
        if a is b or a.to is not None:
            continue
        w = _restates(b, a, sigs)
        if w.tier == mf.CLINICAL_REFUSED:
            refused = refused or a
            continue
        if w.tier is None or not _list_safe(b, a):
            continue
        back = _restates(a, b, sigs).tier
        if (
            a.droppable
            and back not in (None, mf.CLINICAL_REFUSED)
            and _list_safe(a, b)
            and (len(b.norm), -b.pos) > (len(a.norm), -a.pos)
        ):
            continue  # one statement either way: the longer (then the earlier) stays
        return a, w, refused
    return None, Why(None), refused


def _drop(b: Sent, final: Sent, tier: str, h: str, w: Why) -> Drop:
    to = b.to or final
    eq = mf.relies_on_table(b.prose, to.prose, w.same_source, across=True, block=w.hit is not None)
    lifted = w.hit is not None and bool(mf.V.clinical_values(b.prose))
    return Drop(tier, h, b.prose, tuple(b.cites), final.prose, tuple(final.cites), eq, w.hit, lifted)


def _free(s: Sent, sents: list[Sent]) -> bool:
    """A sentence the list split may rewrite: its own citation group, its own
    citations, untouched by the sentence tiers."""
    if s.to is not None or s.extra or s.rewrite is not None or not (s.droppable and s.leads and s.span.own):
        return False
    return tuple(s.span.own) == tuple(s.cites) and not any(o.to is s for o in sents)


def _split_lists(sents: list[Sent], sigs: Sigs, h: str) -> list[Drop]:
    """S2 (`merge_items`): two lists of one heading share their leading
    items, under a matched block or overlapping cited pages; lists from
    different pages only when equal item for item."""
    out: list[Drop] = []
    free = [s for s in sents if _free(s, sents)]
    parsed = {id(s): MI.parse(s.prose) for s in free}
    for a in free:
        for b in free:
            pa, pb = parsed[id(a)], parsed[id(b)]
            if a is b or pa is None or pb is None or a.rewrite is not None or b.rewrite is not None:
                continue
            if set(a.cites) == set(b.cites) or (len(pb.items), -b.pos) >= (len(pa.items), -a.pos):
                continue  # a is the longer list (then the earlier)
            ss = not (a.frags & b.frags) and same_source(b.pages, a.pages, sigs)
            hit = None if ss else MB.same_block(b.prose, a.prose, b.pages, a.pages, _texts(sigs))
            overlap = bool(b.pages and a.pages and b.pages & a.pages)
            n = MI.shares(pb, pa, ss, hit is not None)
            if not n or not (n == len(pb.items) == len(pa.items) or hit is not None or overlap):
                continue
            a.rewrite, b.rewrite = MI.split(pb, pa, n, list(b.cites), list(a.cites))
            out.append(Drop("items", h, b.prose, tuple(b.cites), a.prose, tuple(a.cites), block=hit))
    return out


def _final(s: Sent) -> Sent:
    while s.to is not None:
        s = s.to
    return s


def _place(sents: list[Sent], paras: list[Para]) -> bool:
    """Move every dropped sentence's citations onto its final survivor; then
    undo the drops onto any survivor whose moved citation would also cover
    an earlier kept sentence of its citation group (2026-12-02 bug review,
    item 2: "Pain in neck. Pain in back. Headache reported. (Ex 1)" with
    "Pain in back. (Ex 2)" dropped would cite Ex 2 for the neck pain). True
    when a drop was undone (the caller places again)."""
    for s in sents:
        s.extra = []
    for b in sents:
        if b.to is not None:
            final = _final(b)
            final.extra += [c for c in b.cites if c not in final.cites and c not in final.extra]
    bad: set[int] = set()
    for p in paras:
        group: list[Sent] = []
        for s in p.sents:
            if s.to is None and s.extra and any(g.to is None and not g.extra for g in group):
                bad.add(id(s))
            group.append(s)
            if s.span.own or (s.to is None and s.extra):
                group = []  # its own citations, or the ones placed after it, end the group
    if not bad:
        return False
    for b in sents:
        if b.to is not None and id(_final(b)) in bad:
            b.to = None
    return True


def collapse(by_heading: Mapping[str, list[Para]], sigs: Sigs) -> Collapse:
    """Drop, per heading, every sentence another sentence there restates,
    moving its citations onto the sentence that finally survives it."""
    res = Collapse()
    for h, paras in by_heading.items():
        sents = [s for p in paras if not p.frozen for s in p.sents]
        tiers: dict[int, str] = {}
        refused: list[tuple[Sent, Sent]] = []
        whys: dict[int, Why] = {}
        for b in sents:
            if not b.droppable:
                continue
            a, w, r = _decide(b, sents, sigs)
            if a is not None:
                b.to, tiers[id(b)], whys[id(b)] = a, str(w.tier), w
            elif r is not None:
                refused.append((b, r))
        while _place(sents, [p for p in paras if not p.frozen]):
            pass
        for b in sents:
            if b.to is not None:
                res.drops.append(_drop(b, _final(b), tiers[id(b)], h, whys[id(b)]))
        res.drops += _split_lists(sents, sigs, h)
        res.refused += [(b.prose, a.prose) for b, a in refused if b.to is None]
    return res


def _edited(p: Para) -> str | None:
    """`p.raw` with each dropped sentence cut out where it stands (its
    citations too, unless a kept sentence before it reads by them) and each
    moved citation placed right after its survivor; lines stay lines."""
    ops: list[tuple[int, int, str]] = []
    group: list[Sent] = []
    for s in p.sents:
        group.append(s)
        u = s.span
        if s.rewrite is not None:
            ops.append((u.start, u.end, s.rewrite))
        elif s.to is not None:
            keep_cites = bool(u.own) and any(g.to is None for g in group[:-1])
            ops.append((u.start, u.end, " ".join(u.own) if keep_cites else ""))
        elif s.extra:
            add = s.extra if u.own else list(dict.fromkeys(s.cites + s.extra))
            ops.append((u.end, u.end, " " + " ".join(add)))
        if u.own:
            group = []
    text = p.raw
    for a, b, rep in sorted(ops, reverse=True):
        text = text[:a] + rep + text[b:]
    lines = [re.sub(r"[ \t]{2,}", " ", ln).strip() for ln in text.split("\n")]
    lines = [ln for ln in lines if ln]
    return "\n".join(lines) or None


def _touched(p: Para) -> bool:
    return any(s.to is not None or s.extra or s.rewrite is not None for s in p.sents)


def render(p: Para) -> str | None:
    """The paragraph as it now reads; None when every sentence was dropped.
    Untouched, it reads exactly as the code merge wrote it before the
    collapse; touched, only the dropped sentences and their citations are
    gone and the moved citations added, its lines and order as written."""
    if p.frozen or not _touched(p):
        return f"{p.prose} {p.cite}"
    return _edited(p)


def collapse_entry(text: str, hd: mf.Headings, sigs: Sigs, frag_of: FragOf | None = None) -> tuple[str, Collapse]:
    """The same collapse over one entry as written (a single-fragment visit,
    or the model's merge of a cluster), editing it in place: a line or a
    paragraph nobody restates is left exactly as it was, and no line is
    joined to another. `frag_of` None: one writer wrote it all."""
    lines = text.split("\n")
    of: FragOf = frag_of or (lambda _cs: frozenset({0}))
    if len(lines) < 2 or not mf.DATE_LINE.match(lines[0].strip()):
        return text, Collapse()
    cur = hd.canon_heading(lines[1].rpartition("|")[2].strip()) or ""
    by_heading: dict[str, list[Para]] = {}
    where: list[tuple[int, int, Para]] = []
    buf: list[int] = []
    pos = 0
    for i in range(2, len(lines)):
        line = lines[i].strip()
        if not line:
            buf = []
            continue
        if not buf and hd.is_structural(line):
            cur = hd.canon_heading(line) or cur
            continue
        buf.append(i)
        if mf.CITE_END.search(line):
            p = para(cur, "\n".join(lines[j].strip() for j in buf), of, pos)
            pos += len(p.sents) + 1
            by_heading.setdefault(cur, []).append(p)
            where.append((buf[0], buf[-1], p))
            buf = []
    col = collapse(by_heading, sigs)
    if not col.drops:
        return text, col
    out = list(lines)
    for a, b, p in reversed(where):
        if not _touched(p):
            continue
        t = _edited(p)
        if t is None:
            b += 1 if b + 1 < len(out) and not out[b + 1].strip() else 0
            out[a : b + 1] = []
        else:
            out[a : b + 1] = t.split("\n")
    return "\n".join(out), col


def _words(text: str) -> int:
    return len(mf.WORD.findall(mf.CITE.sub("", text).lower()))


def record(d: Path, part: str, drops: int | None, before: str = "", after: str = "") -> None:
    """runs/<unit>/collapse.json, written only by a collapse pass that ran:
    that it ran, how many sentences it stated once, the words before (the
    pass's own input, exact duplicates already gone) and after, so a later
    reply states what happened from the record. Each pass (assemble's single
    visits, merge's pre-routing collapse, merge_model's pass over the model's
    entries) keeps its own part; the totals sum the parts, so a rerun
    replaces its part and never adds twice. `drops` None: the pass did not
    run this time, so its part is removed (no stale counts), and the file
    with it when no part is left (2026-12-02 bug review, item 6)."""
    path = d / "collapse.json"
    try:
        rec = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        rec = {}
    parts = rec.get("parts") if isinstance(rec, dict) and isinstance(rec.get("parts"), dict) else {}
    if drops is None:
        if part not in parts:
            return
        del parts[part]
        if not parts:
            path.unlink(missing_ok=True)
            return
    else:
        parts[part] = {"drops": drops, "words_before": _words(before), "words_after": _words(after)}
    total = {k: sum(int(v.get(k, 0)) for v in parts.values()) for k in ("drops", "words_before", "words_after")}
    path.write_text(json.dumps({"ran": True, **total, "parts": parts}, indent=1), encoding="utf-8")
