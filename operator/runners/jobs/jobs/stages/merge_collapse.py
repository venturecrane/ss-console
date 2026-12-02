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
run) needs `same_source`: every page the dropped sentence's paragraph cites
has an identical page-text partner (`exhibit_merge.text_sig`) among the pages
the survivor's paragraph cites. A page whose signature occurs more than once
in its own exhibit (a fax cover, a rights page) is never a partner, and two
sentences of one fragment are never same-source (one writer stating a dose
twice is two administrations). No page text means tier 1 only.

`merge_lost` (checks 4 and 6 of `merge_falsify.check`) proves afterwards, from
the texts alone, that every dropped sentence's facts are carried.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from . import merge_falsify as mf
from .exhibit_merge import text_sig
from .strip import expand

Pages = Mapping[int, Sequence[str]]
Sigs = dict[tuple[int, int], str]
PAGED = re.compile(r"\(Exhibit (\d+) - p\. ([0-9,\s\-]+)\)")


def page_sigs(pages: Pages | None) -> Sigs:
    """(exhibit, page) -> text signature, for pages whose signature occurs
    exactly once in their own exhibit (index 0 of an exhibit's texts is p. 1)."""
    out: Sigs = {}
    for ex, texts in (pages or {}).items():
        sigs = [text_sig(t or "") for t in texts]
        counts = Counter(s for s in sigs if s)
        for i, s in enumerate(sigs, 1):
            if s and counts[s] == 1:
                out[(int(ex), i)] = s
    return out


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
    have = {sigs[q] for q in a if q in sigs}
    return all(q in sigs and sigs[q] in have for q in b)


@dataclass(eq=False)
class Sent:
    prose: str
    norm: str
    cites: list[str]
    para: "Para"
    pos: int
    extra: list[str] = field(default_factory=list)
    to: "Sent | None" = None


@dataclass(eq=False)
class Para:
    heading: str
    prose: str
    cite: str
    frag: int
    pages: frozenset[tuple[int, int]] | None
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


@dataclass
class Collapse:
    drops: list[Drop] = field(default_factory=list)
    #: (sentence, the sentence it restates) kept only by the clinical-values rule
    refused: list[tuple[str, str]] = field(default_factory=list)


def para(heading: str, prose: str, cite: str, raw: str, frag: int, pos: int) -> Para:
    us = mf.units(raw)
    p = Para(heading, prose, cite, frag, cited_pages(cite), mf.FILE_CITE.search(raw) is not None or not us)
    p.frozen = p.frozen or any(not cs for _, cs in us)
    p.sents = [Sent(t, mf.norm_text(t), cs, p, pos + i) for i, (t, cs) in enumerate(us)]
    return p


def _decide(b: Sent, sents: list[Sent], sigs: Sigs) -> tuple[Sent | None, str, Sent | None]:
    """(the sentence b drops onto, its tier; a sentence b restates that only
    the clinical-values rule keeps it from)."""
    refused = None
    for a in sents:
        if a is b or a.to is not None:
            continue
        ss = b.para.frag != a.para.frag and same_source(b.para.pages, a.para.pages, sigs)
        t = mf.restates_tier(b.prose, a.prose, ss)
        if t == mf.CLINICAL_REFUSED:
            refused = refused or a
            continue
        if t is None:
            continue
        back = a.para.frag != b.para.frag and same_source(a.para.pages, b.para.pages, sigs)
        if mf.restates(a.prose, b.prose, back) and (len(b.norm), -b.pos) > (len(a.norm), -a.pos):
            continue  # one statement either way: the longer (then the earlier) stays
        return a, t, refused
    return None, "", refused


def collapse(by_heading: Mapping[str, list[Para]], sigs: Sigs) -> Collapse:
    """Drop, per heading, every sentence another sentence there restates,
    moving its citations onto the sentence that finally survives it."""
    res = Collapse()
    for h, paras in by_heading.items():
        sents = [s for p in paras if not p.frozen for s in p.sents]
        tiers: dict[int, str] = {}
        refused: list[tuple[Sent, Sent]] = []
        for b in sents:
            a, tier, r = _decide(b, sents, sigs)
            if a is not None:
                b.to, tiers[id(b)] = a, tier
            elif r is not None:
                refused.append((b, r))
        for b in sents:
            if b.to is None:
                continue
            final = b.to
            while final.to is not None:
                final = final.to
            for c in b.cites:
                if c not in final.cites and c not in final.extra:
                    final.extra.append(c)
            res.drops.append(Drop(tiers[id(b)], h, b.prose, tuple(b.cites), final.prose, tuple(final.cites)))
        res.refused += [(b.prose, a.prose) for b, a in refused if b.to is None]
    return res


def render(p: Para) -> str | None:
    """The paragraph as it now reads; None when every sentence was dropped.
    Untouched, it reads exactly as before; touched, each sentence carries
    its own citations, so a moved citation supports only its survivor."""
    if p.frozen:
        return f"{p.prose} {p.cite}"
    live = [s for s in p.sents if s.to is None]
    if not live:
        return None
    if len(live) == len(p.sents) and not any(s.extra for s in live):
        return f"{p.prose} {p.cite}"
    return " ".join(f"{s.prose} {' '.join(dict.fromkeys(s.cites + s.extra))}".strip() for s in live)
