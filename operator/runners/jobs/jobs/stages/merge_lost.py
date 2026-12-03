"""The merge falsifier's sentence half: was every fact of a collapsed entry
kept, under the citations that state it? (`merge_falsify` checks 4 and 6.)

Independent of the collapse by construction (2026-12-02, chron-visit-once-2).
It never calls `merge_falsify.restates_tier` or reads what the collapse
decided; it reads the entry before and after as text, with ITS OWN sentence
cut (`_cut`), its own list parse (`_list`) and its own copy of the small
equivalence table and negation classes (`_EQ`, `_NEG`), written separately
from `merge_words` so an error in one table fails the other side. It shares
only the paragraph layout (`merge_falsify.raw_paragraphs`) and the number
normalisation (`values.fact_numbers`).

Three questions, each over the texts alone:

* every FACT of the input (a list item with its label, else the sentence) is
  carried whole by one surviving sentence bearing its citation: every
  content word, number and time, negations counted per class, in the
  sentence's own word order unless that survivor was written with exactly
  its citation (a reword in place);
* per input list and citation, the items of the surviving sentences bearing
  that citation under that label hold the list in order, and name no item
  that citation's lists never named (a moved citation claiming a longer list);
* every surviving sentence's citations were the citations of that sentence,
  or of a sentence it restates or that restates it, in the input (a moved
  citation never covers a sentence it was never about; 2026-12-02 bug review,
  item 2).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import Any

from ..medchron.update import values as V
from .merge_falsify import (
    CITE,
    DATE_LINE,
    Headings,
    norm_cite,
    parse_clusters,
    parse_entries,
    raw_paragraphs,
    split_cited,
    yield_credited,
)

_W = re.compile(r"[a-z0-9]+")
#: The falsifier's function words: no "or"/"nor" (an alternative is a fact).
_FUNC = frozenset(
    "a an the of and with in on at to for by as is was were are be from that this these those it its".split()
)
#: The falsifier's own copy of the equivalence table (see `merge_words.EQUIV`).
_EQ = (
    ("blood pressure", "bp"),
    ("c/o", "complains of"),
    ("denied", "denies"),
    ("deny", "denies"),
    ("denying", "denies"),
    ("reported", "reports"),
    ("stated", "states"),
    ("noted", "notes"),
    ("described", "describes"),
)
_NEG = {"denies": "D", "no": "N", "not": "N", "never": "N", "without": "N"}
_NEG_OWN = ("nor", "non", "none", "neither", "cannot", "unable")
_ABBR = re.compile(r"(?:\b(?:dr|mr|mrs|ms|st|jr|sr|vs|etc|approx|e\.g|i\.e)|\b[a-z])\.$", re.I)
_PREP = frozenset("of in on at to for with by from after before over under into within during per via since".split())
_VERB = frozenset("is was were are has had have shows showed reveals revealed takes taking given seen started".split())
_HEADISH = frozenset("denies reports endorses complains states notes positive negative no not never without".split())
_DOSEISH = frozenset(
    "mg mcg ml tablet tablets tab capsule daily twice once bid tid qid qd prn po iv im nightly".split()
)


def _norm(t: str) -> str:
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').lower()
    t = re.sub(r"\s+", " ", t).strip().rstrip(" .")
    for a, b in _EQ:
        t = re.sub(rf"(?<![a-z0-9]){re.escape(a)}(?![a-z0-9])", b, t)
    return t


def _neg(n: str) -> tuple[tuple[str, int], ...]:
    c: Counter[str] = Counter()
    for w in _W.findall(n):
        if w in _NEG:
            c[_NEG[w]] += 1
        elif w in _NEG_OWN:
            c[w] += 1
    c["N"] += len(re.findall(r"n't\b", n))
    return tuple(sorted((+c).items()))


def _cut(raw: str) -> list[tuple[str, tuple[str, ...]]]:
    """(prose, its citations) per sentence of one paragraph: a sentence with
    no citation of its own reads by the next one in its paragraph."""
    flat = raw.replace("\n", " ")
    if "(FILE:" in flat:
        prose, _ = split_cited(flat)
        return [(prose, tuple(norm_cite(c) for c in CITE.findall(flat)))]
    marks: list[str] = []

    def mark(m: re.Match[str]) -> str:
        marks.append(norm_cite(m.group(0)))
        return f" \x00{len(marks) - 1}\x00 "

    text = CITE.sub(mark, flat)
    pieces: list[list[Any]] = []  # [prose, own cites]
    for chunk in re.split(r"(?<=[.!?])\s+|(?<=\x00)\s+(?=[^\x00\s])", text):
        own = [marks[int(i)] for i in re.findall(r"\x00(\d+)\x00", chunk)]
        prose = re.sub(r"\s+", " ", re.sub(r"\x00\d+\x00", " ", chunk)).strip()
        prose = re.sub(r"\s+([.,;:])", r"\1", prose)
        if not prose and pieces:
            pieces[-1][1] += own
            continue
        if pieces and not pieces[-1][1] and (_ABBR.search(pieces[-1][0]) or prose[:1].islower()):
            pieces[-1] = [pieces[-1][0] + " " + prose, own]
            continue
        pieces.append([prose, own])
    out: list[tuple[str, tuple[str, ...]]] = []
    wait: list[str] = []
    for prose, own in pieces:
        wait.append(prose)
        if own:
            out += [(p, tuple(own)) for p in wait]
            wait = []
    return out + [(p, ()) for p in wait]


def _list(n: str) -> tuple[str, tuple[str, ...]] | None:
    """(label, items) when `n` is plainly a list; None (one fact) otherwise."""
    if re.search(r"\b(?:except|but|however|other than)\b", n) or _neg(n):
        return None
    m = re.match(r"([a-z][a-z0-9 /&()'-]{0,40}?):\s+(\S.*)$", n)
    head, rest = (m.group(1).strip(), m.group(2)) if m else ("", n)
    if any(w in _HEADISH for w in _W.findall(head)):
        return None
    parts = [p.strip() for p in re.split(r";" if ";" in rest else r",", rest)]
    if not head and len(parts) < 2:
        return None
    parts[-1] = re.sub(r"^and\s+", "", parts[-1])
    items = []
    for p in parts:
        toks = _W.findall(p)
        if not toks or p[:1].isdigit() or {"or", "nor"} & set(toks):
            return None
        if set(toks) & (_PREP | _VERB | _HEADISH) or any(len(t) > 4 and t.endswith("ed") for t in toks):
            return None
        if all(t in _DOSEISH or t.isdigit() for t in toks) or len([t for t in toks if t not in _FUNC]) > 3:
            return None
        items.append(" ".join(toks))
    return " ".join(_W.findall(head)), tuple(items)


@dataclass(frozen=True)
class Unit:
    prose: str
    norm: str
    cites: frozenset[str]
    words: frozenset[str]
    nums: frozenset[str]
    neg: tuple[tuple[str, int], ...]
    toks: tuple[str, ...]
    head: str | None
    items: tuple[str, ...] | None

    @classmethod
    def of(cls, prose: str, cites: Iterable[str]) -> "Unit":
        n = _norm(prose)
        lst = _list(n)
        toks = tuple(_W.findall(n))
        return cls(
            prose,
            n,
            frozenset(cites),
            frozenset(toks) - _FUNC,
            frozenset(V.fact_numbers(n)),
            _neg(n),
            toks,
            lst[0] if lst else None,
            lst[1] if lst else None,
        )


Stated = frozenset[tuple[str, frozenset[str]]]


def block_units(block: str, hd: Headings) -> list[Unit]:
    return [Unit.of(p, c) for raw in raw_paragraphs(block, hd) for p, c in _cut(raw)]


def _in_order(b: tuple[str, ...], a: tuple[str, ...]) -> bool:
    it = iter(a)
    return all(w in it for w in b if w not in _FUNC)


def _holds(u: Unit, o: Unit) -> list[str]:
    """What `o` lacks of `u`'s sentence (cites aside): [] when it holds it."""
    return sorted((u.words - o.words) | (u.nums - o.nums)) + (["negation"] if u.neg != o.neg else [])


def missing(u: Unit, out: list[Unit], written: Stated = frozenset()) -> list[str] | None:
    """None when every fact of `u` is carried whole by one sentence of `out`
    bearing u's citations; else what is not (["no surviving sentence bears
    its citation"] when none bears it; ["word order"] when only a reordering
    carries it and that sentence was not `written` with exactly u's
    citations)."""
    cands = [o for o in out if u.cites <= o.cites]
    if not cands:
        return ["no surviving sentence bears its citation"]
    if u.items is not None:
        gone = [
            f"item {it!r}"
            for it in u.items
            if not any(o.items is not None and o.head == u.head and it in o.items for o in cands)
        ]
        return gone or None
    best: list[str] | None = None
    for o in cands:
        miss = _holds(u, o)
        if not miss and not _in_order(u.toks, o.toks) and (o.norm, u.cites) not in written:
            miss = ["word order"]
        if not miss:
            return None
        if best is None or len(miss) < len(best):
            best = miss
    return best


def _contains(seq: list[str], run: tuple[str, ...]) -> bool:
    n = len(run)
    return any(tuple(seq[i : i + n]) == run for i in range(len(seq) - n + 1))


def list_lost(inp: list[Unit], out: list[Unit]) -> list[str]:
    """Per input list and citation: the surviving items under that citation
    and label hold the list in order; and no surviving list names, under any
    of its citations, an item no input list with that citation and label
    named (a sentence dropped onto a longer list)."""
    named: dict[tuple[str, str | None], set[str]] = {}
    for u in inp:
        for c in u.cites:
            named.setdefault((c, u.head), set()).update(u.items or ())
    lines = []
    for u in inp:
        if u.items is None:
            continue
        for c in sorted(u.cites):
            seq = [it for o in out if c in o.cites and o.head == u.head and o.items is not None for it in o.items]
            if not _contains(seq, u.items):
                lines.append(f"{u.prose[:100]!r} {c}: its list is not held in order")
    for o in out:
        for c in sorted(o.cites):
            extra = sorted(set(o.items or ()) - named.get((c, o.head), set()))
            if extra:
                lines.append(f"{o.prose[:100]!r} {c}: the citation now also covers {', '.join(extra)}")
    return lines


def _restate(x: Unit, y: Unit) -> bool:
    return not _holds(x, y)


def overclaimed(inp: list[Unit], out: list[Unit]) -> list[str]:
    """Each surviving sentence's citations: those of the sentence as written,
    or of an input sentence it restates or that restates it."""
    lines = []
    for o in out:
        allowed: set[str] = set()
        for u in inp:
            if u.norm == o.norm or _restate(u, o) or _restate(o, u):
                allowed |= u.cites
        extra = sorted(o.cites - allowed)
        if extra:
            lines.append(f"OVERCLAIM {o.prose[:100]!r}: cited to {' '.join(extra)}, which never stated it")
    return lines


def lost_units(
    inp: list[Unit], out: list[Unit], credited: Collection[Unit] = (), before: list[Unit] | None = None
) -> list[str]:
    """Every check over one entry's input and output sentences; [] passes.
    The citation check reads against `before` (the entry as written before the
    collapse), or the input when None: how the code merge lays out a union
    (a paragraph's citations at its end) is not the collapse's to answer for."""
    written: Stated = frozenset((u.norm, u.cites) for u in inp)
    seen: set[tuple[str, frozenset[str]]] = set()
    lines = []
    keep = [u for u in inp if u not in credited]
    for u in keep:
        if (u.norm, u.cites) in seen:
            continue
        seen.add((u.norm, u.cites))
        miss = missing(u, out, written)
        if miss:
            lines.append(f"LOST {u.prose[:140]!r} {' '.join(sorted(u.cites))}: no survivor carries {', '.join(miss)}")
    return lines + list_lost(keep, out) + overclaimed(inp if before is None else before, out)


def entry_lost(sources: list[str], out_block: str, hd: Headings, *, before: str | None = None) -> list[str]:
    """`lost_units` for one entry written from `sources` (the fragments of a
    cluster, or one entry as written before the collapse) into `out_block`;
    `before`: the entry as written before the collapse."""
    raws = _distinct_raw(sources, hd)
    credited = _credited(raws)
    inp = [Unit.of(p, c) for raw in raws.values() for p, c in _cut(raw)]
    cred = [Unit.of(p, c) for k in credited for p, c in _cut(raws[k])]
    pre = None if before is None else block_units(before, hd)
    return lost_units(inp, block_units(out_block, hd), cred, pre)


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


def _distinct_raw(sources: list[str], hd: Headings) -> dict[tuple[str, str], str]:
    from .merge_falsify import norm_text

    out: dict[tuple[str, str], str] = {}
    for f in sources:
        for raw in raw_paragraphs(f, hd):
            prose, cite = split_cited(raw)
            out.setdefault((norm_text(prose), cite), raw)
    return out


def _credited(raws: dict[tuple[str, str], str]) -> set[tuple[str, str]]:
    """Same-citation paragraphs main's paragraph rule lets go (`yields_to`)."""
    return yield_credited(set(raws))


def restated_lost(
    clusters_text: str, merged_text: str, hd: Headings, *, code: Collection[int] | None = None
) -> list[str]:
    """One line per fact of the clusters no surviving sentence of its entry
    bearing its citation carries, or per citation that now covers what it
    never stated; [] when nothing was lost. Only the clusters in `code`
    (1-based; None is all): what the model merged is checked from its own
    entry (`entry_lost`), never from the fragments."""
    clusters = parse_clusters(clusters_text)
    lines: list[str] = []
    for i, (c, ents) in enumerate(zip(clusters, paired(clusters, parse_entries(merged_text))), 1):
        if c["date"] is None or (code is not None and i not in code):
            continue
        out = "\n\n".join(e["body"] for e in ents)
        # citations are checked where the entry before the collapse is known
        # (`merge.final_pass`, `merge._refused`), never against the fragments
        lines += [f"{c['date']} {c['key']}: {x}" for x in entry_lost(c["fragments"], out, hd, before=out)]
    return lines


def carried_collapses(c: dict[str, Any], out: list[Unit], hd: Headings) -> int:
    """Paragraphs the contract allows gone: a same-citation `yields_to` pair,
    or a paragraph every sentence of which is missing from its entry more
    times than the entry states it, and is carried (`missing` is None).
    Counted once per sentence occurrence, so a paragraph the merge kept, or
    fused into another, is never credited."""
    raws = _distinct_raw(c["fragments"], hd)
    credited = _credited(raws)
    seen = Counter(o.norm for o in out)
    have = Counter(Unit.of(p, cs).norm for raw in raws.values() for p, cs in _cut(raw))
    deficit = {n: k - seen[n] for n, k in have.items()}
    written: Stated = frozenset(
        (u.norm, u.cites) for raw in raws.values() for u in (Unit.of(p, cs) for p, cs in _cut(raw))
    )
    n = len(credited)
    for pair in sorted(raws):
        if pair in credited:
            continue
        us = [Unit.of(p, cs) for p, cs in _cut(raws[pair])]
        if us and all(deficit.get(u.norm, 0) > 0 and missing(u, out, written) is None for u in us):
            n += 1
            for u in us:
                deficit[u.norm] -= 1
    return n
