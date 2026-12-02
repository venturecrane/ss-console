"""The merge falsifier's sentence half: was every fact of a collapsed sentence
kept? (`merge_falsify` checks 4 and 6.)

Independent of the collapse by construction: it never calls
`merge_falsify.restates`, the rule the code merge drops by. It reads the
clusters and the merged entries as text, cuts both into sentences with the one
shared parse (`merge_falsify.units`), and asks of every input sentence whether
a sentence of its entry that bears its citation carries its every number,
content word and negation, in the sentence's own word order unless the
survivor was written with exactly its citation (a reword in place). A drop
that loses "shoulder" or "7 of 10", or that leaves "denies neck pain, reports
headache" carried only by "reports neck pain, denies headache", fails the
stage, whatever rule made it (2026-12-02 critique, issue 3; review, issue 1).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from ..medchron.update import values as V
from .merge_falsify import (
    DATE_LINE,
    Headings,
    WORD,
    content_words,
    in_order,
    negations,
    norm_text,
    parse_clusters,
    parse_entries,
    raw_paragraphs,
    split_cited,
    units,
    yield_credited,
)


@dataclass(frozen=True)
class Unit:
    prose: str
    norm: str
    cites: frozenset[str]
    words: frozenset[str]
    nums: frozenset[str]
    neg: frozenset[str]
    toks: tuple[str, ...]

    @classmethod
    def of(cls, prose: str, cites: list[str]) -> "Unit":
        n = norm_text(prose)
        return cls(
            prose,
            n,
            frozenset(cites),
            frozenset(content_words(n)),
            frozenset(V.numbers(n)),
            frozenset(negations(n)),
            tuple(WORD.findall(n)),
        )


Stated = frozenset[tuple[str, frozenset[str]]]


def stated(c: dict[str, Any], hd: Headings) -> Stated:
    """(sentence, its citations) as the cluster wrote them."""
    return frozenset(
        (u.norm, u.cites) for raw in _distinct_raw(c, hd).values() for u in (Unit.of(p, cs) for p, cs in units(raw))
    )


def block_units(block: str, hd: Headings) -> list[Unit]:
    return [Unit.of(p, c) for raw in raw_paragraphs(block, hd) for p, c in units(raw)]


def missing(u: Unit, out: list[Unit], written: Stated = frozenset()) -> list[str] | None:
    """None when a sentence of `out` bearing every citation of `u` carries
    its every number, content word and negation; else what the closest such
    sentence lacks (["no surviving sentence bears its citation"] when none
    bears it; ["word order"] when only a reordering carries it and that
    sentence was not `written` with exactly u's citations). Reads only the
    texts: never `restates`."""
    cands = [o for o in out if u.cites <= o.cites]
    if not cands:
        return ["no surviving sentence bears its citation"]
    best: list[str] | None = None
    for o in cands:
        miss = sorted((u.words - o.words) | (u.nums - o.nums)) + (["negation"] if u.neg != o.neg else [])
        if not miss and not in_order(u.toks, o.toks) and (o.norm, u.cites) not in written:
            miss = ["word order"]
        if not miss:
            return None
        if best is None or len(miss) < len(best):
            best = miss
    return best


def paired(clusters: list[dict[str, Any]], entries: list[dict[str, str]]) -> list[list[dict[str, str]]]:
    """The entries each cluster became: by position when the counts agree
    (the merge writes entries in cluster order), else by date and provider."""
    if len(clusters) == len(entries):
        return [[e] for e in entries]
    from .assemble import norm_provider  # lazy: assemble imports the merge stages

    by_key: dict[tuple[str, str], list[dict[str, str]]] = {}
    for e in entries:
        m = DATE_LINE.match(e["date_line"])
        if m:
            key = norm_provider(e["provider_line"].rpartition("|")[0])
            by_key.setdefault((f"{m.group(3)}-{m.group(1)}-{m.group(2)}", key), []).append(e)
    return [by_key.get((c["date"], c["key"]), []) for c in clusters]


def _distinct_raw(c: dict[str, Any], hd: Headings) -> dict[tuple[str, str], str]:
    out: dict[tuple[str, str], str] = {}
    for f in c["fragments"]:
        for raw in raw_paragraphs(f, hd):
            prose, cite = split_cited(raw)
            out.setdefault((norm_text(prose), cite), raw)
    return out


def restated_lost(
    clusters_text: str, merged_text: str, hd: Headings, *, code: Collection[int] | None = None
) -> list[str]:
    """One line per sentence of the clusters whose numbers, content words or
    negation no surviving sentence of its entry bearing its citation
    carries; [] when nothing was lost. Only the clusters in `code` (1-based;
    None is all): what the model merged is never held to this."""
    clusters = parse_clusters(clusters_text)
    lines: list[str] = []
    for i, (c, ents) in enumerate(zip(clusters, paired(clusters, parse_entries(merged_text))), 1):
        if c["date"] is None or (code is not None and i not in code):
            continue
        out = [u for e in ents for u in block_units(e["body"], hd)]
        written = stated(c, hd)
        for raw in _distinct_raw(c, hd).values():
            for p, cites in units(raw):
                u = Unit.of(p, cites)
                miss = missing(u, out, written)
                if miss:
                    lines.append(
                        f"LOST {c['date']} {c['key']}: {u.prose[:140]!r} {' '.join(sorted(u.cites))}: "
                        f"no survivor carries {', '.join(miss)}"
                    )
    return lines


def carried_collapses(c: dict[str, Any], out: list[Unit], hd: Headings) -> int:
    """Paragraphs the contract allows gone: a same-citation `yields_to` pair,
    or a paragraph every sentence of which is missing from its entry more
    times than the entry states it, and is carried (`missing` is None).
    Counted once per sentence occurrence, so a paragraph the merge kept, or
    fused into another, is never credited."""
    raws = _distinct_raw(c, hd)
    credited = yield_credited(set(raws))
    seen = Counter(o.norm for o in out)
    have = Counter(Unit.of(p, cs).norm for raw in raws.values() for p, cs in units(raw))
    deficit = {n: k - seen[n] for n, k in have.items()}
    written = stated(c, hd)
    n = len(credited)
    for pair in sorted(raws):
        if pair in credited:
            continue
        us = [Unit.of(p, cs) for p, cs in units(raws[pair])]
        if us and all(deficit.get(u.norm, 0) > 0 and missing(u, out, written) is None for u in us):
            n += 1
            for u in us:
                deficit[u.norm] -= 1
    return n
