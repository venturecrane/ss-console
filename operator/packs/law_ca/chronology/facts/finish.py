"""A visit's entry from its rows, in the old route's order of runs, with the code endings that let nothing a row
does not hold reach the output. $0 itself; each run is the kind's.

THE ORDER (the old route's ``fact_write.write_group``; checkpoint 2026-12-04: a repair after the shorten
re-inflated entries past their ceiling, and rows dropped to fit it passed):

1. WRITE run (``write.request`` task ``write``).
2. CHECK by code (``review``): each row is stated, loose (stated less exactly: counted as stated, sent
   nowhere), absent, or wrong (``polarity`` or ``number``); every number of the entry must be held by some
   row (``stray``). Absent rows, wrong rows and stray numbers go to ONE repair run (``repair_request``).
3. ENDINGS by code (``endings``), on the repair's answer (or the write's, when nothing failed):
   * a sentence the check marks wrong for a row is removed and the row's clause written in its place;
   * a sentence holding a number no row holds is removed, and the rows it stated are appended plainly;
   * a row still absent is appended: one plain sentence from its clause, at the end of the paragraph its
     category sits in, so it shares that paragraph's citation;
   * a row still wrong after that (no one sentence of it could be found) is appended the same way and
     counted as a conflict (``Written.conflicts``). Its wrong sentence may still be there, so a kind holds an
     entry with a conflict rather than file it.
4. SHORTEN run, once, when the entry runs over ``write.OVER`` (1.1) times its ceiling or states a row a
   second time (``restated``; ``shorten_request``). Its answer is kept only if it is shorter and adds no
   number no row holds (``kept_short``); kept, every row is checked again and ``endings`` run on it, so a
   row it dropped is appended.
5. NAME by code (``named``): a row no paragraph names is named by the paragraph that states it, else
   appended, so every row's pages are cited.

What differs from the old route, by decision (2026-12-07): the old route appended a still-wrong row beside
its wrong sentence and kept a stray number for the page check to hold; here both sentences are removed, so
the filed entry carries neither. On rows and answers where the repair leaves nothing wrong and no stray
number, the result is the old route's (the parity test).

``write_group`` and ``write_rows`` run THE ORDER with an ``ask`` that stands for a run; a kind's steps call
the same functions between its own runs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

from packs.law_ca.chronology.facts import check as FC, write as W
from packs.law_ca.chronology.facts.negation import content
from packs.law_ca.chronology.facts.numbers import in_pool, number_keys
from packs.law_ca.chronology.facts.rows import Row, digits
from packs.law_ca.chronology.facts.write import SAID, WRONG, Headings, Para

#: ``ask(request_text, parse, key) -> paragraphs``: one run, its reply read by ``parse(data, attempt)``.
Ask = Callable[[str, Callable[[Any, int], Any], str], Any]
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


@dataclass
class Review:
    """What the code check found in an answer."""

    verdicts: dict[str, str]
    stray: list[str]

    @property
    def absent(self) -> list[str]:
        return [k for k, v in self.verdicts.items() if v == "absent"]

    @property
    def wrong(self) -> list[str]:
        return [k for k, v in self.verdicts.items() if v in WRONG]

    @property
    def failing(self) -> bool:
        """The answer goes to the one repair run."""
        return bool(self.absent or self.wrong or self.stray)


@dataclass
class Ended:
    """What ``endings`` did."""

    paras: list[Para]
    replaced: list[str] = field(default_factory=list)
    stray_removed: list[str] = field(default_factory=list)
    appended: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)


def review(rows: list[Row], paras: list[Para], ignore: list[str]) -> Review:
    """Each row's verdict on the paragraphs (``write.verdicts``) and the numbers no row holds."""
    return Review(W.verdicts(rows, paras), FC.stray_numbers(rows, W.body(paras), ignore))


def ceiling(rows: list[Row], per_row: float = FC.WORDS_PER_ROW) -> int:
    """The words the rows' entry may run to (``check.ceiling``)."""
    return FC.ceiling(rows, per_row)


def write_request(rows: list[Row], at_most: int) -> str:
    return W.request("write", rows, at_most)


def shown(paras: list[Para]) -> list[dict[str, Any]]:
    """Paragraphs as a request shows them."""
    return [{"heading": p.heading, "text": p.text, "rows": p.rows} for p in paras]


def repair_request(rows: list[Row], at_most: int, paras: list[Para], got: Review) -> str:
    return W.request("repair", rows, at_most, paragraphs=shown(paras), missing=got.absent, wrong=got.wrong,
                     stray=got.stray)  # fmt: skip


def _split(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(text) if s.strip()]


def _clause(row: Row) -> str:
    text = " ".join(row.fact.split()).rstrip(".;, ")
    return f"{text[:1].upper()}{text[1:]}."


def _wrong_here(row: Row, kind: str, s: str, rows: list[Row]) -> bool:
    """Sentence `s` states `row` wrongly: the check marks it wrong on `s` alone; or, for a row wrong by
    polarity (`kind`), `s` holds its finding words only with the opposite polarity; or, for a row wrong by
    number, `s` names the row's own words and a number but not all the row's ("Pulse 18" for a pulse of 88),
    or holds one of its numbers under another row's words and none of its own ("Respiratory rate 88")."""
    have = set(content(digits(s)))
    if kind == "polarity":  # a sentence that names only the row's site ("The lumbar spine was examined") is not it
        finding = set(content(row.concept)) or set(content(digits(row.fact))) - set(content(row.site))
        return bool(finding & have) and (FC.verdict(row, [s], rows) in WRONG or FC._flipped(row, s))
    if FC.verdict(row, [s], rows) in WRONG:
        return True
    own = FC._anchor(row)
    others = set().union(*(FC._anchor(r) for r in rows if r.id != row.id)) - own
    nums = {*number_keys(digits(row.fact)), *number_keys(digits(row.value))}
    held = set(number_keys(digits(s)))
    if not nums:
        return False
    if own & have:
        return bool(held) and not all(in_pool(k, held) for k in nums)
    return bool(others & have) and any(in_pool(k, held) for k in nums)


def _replace_wrong(rows: list[Row], paras: list[Para], got: Review, done: Ended) -> list[Para]:
    """Each wrong row's wrong sentences (``_wrong_here``) out, its clause in the first one's place, naming the
    row there."""
    by_id = {r.id: r for r in rows}
    out = [Para(p.heading, p.text, list(p.rows)) for p in paras]
    for rid in got.wrong:
        row, first = by_id[rid], True
        for p in out:
            sents = _split(p.text)
            hits = [i for i, s in enumerate(sents) if _wrong_here(row, got.verdicts[rid], s, rows)]
            if not hits:
                continue
            kept = []
            for i, s in enumerate(sents):
                if i not in hits:
                    kept.append(s)
                elif first and i == hits[0]:
                    kept.append(_clause(row))
            p.text = " ".join(kept)
            if first:
                p.rows = p.rows if rid in p.rows else [*p.rows, rid]
                done.replaced.append(rid)
            first = False
    return [p for p in out if p.text.strip()]


def _remove_stray(rows: list[Row], paras: list[Para], ignore: list[str], done: Ended) -> list[Para]:
    """Every sentence holding a number no row holds, out."""
    out = []
    for p in paras:
        kept = []
        for s in _split(p.text):
            found = FC.stray_numbers(rows, s, ignore)
            if found:
                done.stray_removed += [k for k in found if k not in done.stray_removed]
            else:
                kept.append(s)
        if kept:
            out.append(Para(p.heading, " ".join(kept), list(p.rows)))
    return out


def endings(rows: list[Row], paras: list[Para], ignore: list[str], hd: Headings) -> Ended:
    """The code endings (THE ORDER, step 3): wrong sentences replaced by their rows' clauses, sentences holding a
    number no row holds removed, then every row absent or still wrong appended plainly."""
    done = Ended(paras)
    got = review(rows, paras, ignore)
    if got.wrong:
        paras = _replace_wrong(rows, paras, got, done)
    if got.stray or FC.stray_numbers(rows, W.body(paras), ignore):
        paras = _remove_stray(rows, paras, ignore, done)
    v = W.verdicts(rows, paras)
    missing = [k for k, x in v.items() if x == "absent"]
    done.conflicts = [k for k, x in v.items() if x in WRONG]
    add = missing + done.conflicts
    by_id = {r.id: r for r in rows}
    done.paras = W.appended(rows, [by_id[x] for x in add], paras, hd) if add else paras
    done.appended = add
    return done


def needs_shorten(rows: list[Row], paras: list[Para], at_most: int) -> tuple[bool, list[str]]:
    """(the one shorten run is made, the rows stated a second time)."""
    again = W.restated(rows, paras)
    return W.words(paras) > W.OVER * at_most or bool(again), again


def shorten_request(rows: list[Row], at_most: int, paras: list[Para], restated: list[str]) -> str:
    return W.request("shorten", rows, at_most, paragraphs=shown(paras), restated=restated)


def kept_short(rows: list[Row], before: list[Para], short: list[Para], ignore: list[str]) -> bool:
    """The shorten run's answer is kept: shorter, and no number no row holds that `before` lacked."""
    new = set(FC.stray_numbers(rows, W.body(short), ignore)) - set(FC.stray_numbers(rows, W.body(before), ignore))
    return W.words(short) < W.words(before) and not new


def named(rows: list[Row], paras: list[Para], hd: Headings) -> tuple[list[Para], list[str], list[str]]:
    """(paragraphs, rows attached, rows appended): THE ORDER, step 5 (``write.attach``)."""
    return W.attach(rows, paras, hd)


@dataclass
class Written:
    """One request's (or one visit's) paragraphs and what THE ORDER did on the way."""

    paras: list[Para] = field(default_factory=list)
    ceiling: int = 0
    words: int = 0
    over: int = 0
    calls: int = 0
    repaired: int = 0
    shortened: int = 0
    #: A shorter answer refused because it was not shorter or added a number no row holds.
    refused: int = 0
    groups: int = 0
    #: Rows the first answer left out, before the repair.
    absent: list[str] = field(default_factory=list)
    #: Rows the repair's answer stated wrongly, whose sentence code replaced with the row's clause.
    replaced: list[str] = field(default_factory=list)
    #: Numbers no row holds whose sentences code removed.
    stray_removed: list[str] = field(default_factory=list)
    #: Rows code wrote itself (absent, or wrong with no one sentence to replace), after the repair or the shorten.
    appended: list[str] = field(default_factory=list)
    #: Rows still stated wrongly with no one sentence of them found: their plain sentence appended too.
    conflicts: list[str] = field(default_factory=list)
    #: Rows the answer stated a second time, before the one shorten run.
    restated: list[str] = field(default_factory=list)
    #: Rows a paragraph states without naming them, named there by code so it cites their pages.
    attached: list[str] = field(default_factory=list)
    #: Rows the final entry states loosely: counted as stated.
    loose: list[str] = field(default_factory=list)
    #: Numbers of the final entry no row holds: always empty (the endings remove them).
    stray: list[str] = field(default_factory=list)

    def took(self, done: Ended) -> None:
        self.replaced += done.replaced
        self.stray_removed += [k for k in done.stray_removed if k not in self.stray_removed]
        self.appended += done.appended
        self.conflicts += [k for k in done.conflicts if k not in self.conflicts]


def _ask(ask: Ask, text: str, rows: list[Row], hd: Headings, key: str, w: Written) -> list[Para]:
    w.calls += 1
    return ask(text, lambda data, _attempt: W.paragraphs(data, rows, hd), key)


def write_group(ask: Ask, rows: list[Row], hd: Headings, key: str, per_row: float, ignore: list[str]) -> Written:
    """One request's paragraphs, in THE ORDER."""
    w = Written(ceiling=ceiling(rows, per_row))
    paras = _ask(ask, write_request(rows, w.ceiling), rows, hd, f"{key}.write", w)
    got = review(rows, paras, ignore)
    w.absent = got.absent
    if got.failing:
        w.repaired = 1
        paras = _ask(ask, repair_request(rows, w.ceiling, paras, got), rows, hd, f"{key}.repair", w)
    done = endings(rows, paras, ignore, hd)
    w.took(done)
    paras = done.paras
    shorten, w.restated = needs_shorten(rows, paras, w.ceiling)
    if shorten:
        w.shortened = 1
        text = shorten_request(rows, w.ceiling, paras, w.restated)
        short = _ask(ask, text, rows, hd, f"{key}.shorten", w)
        if kept_short(rows, paras, short, ignore):
            done = endings(rows, short, ignore, hd)
            w.took(done)
            paras = done.paras
        else:
            w.refused = 1
    paras, w.attached, more = named(rows, paras, hd)
    w.appended += more
    w.paras, w.words, w.stray = paras, W.words(paras), FC.stray_numbers(rows, W.body(paras), ignore)
    w.loose = [k for k, v in W.verdicts(rows, paras).items() if v == "loose"]
    w.over = int(w.words > W.OVER * w.ceiling)
    return w


_LISTS = ("absent", "replaced", "appended", "conflicts", "restated", "attached", "loose", "stray")


def first_writes(rows: list[Row], key: str, per_row: float) -> list[tuple[str, str]]:
    """(the ask's key, its request text) of each group's first write, as ``write_rows`` asks them: what a batch
    asks ahead of the writer (its repair and shorten depend on these answers, so they are asked as reached)."""
    return [(f"{key}.g{n}.write", write_request(g, ceiling(g, per_row))) for n, g in enumerate(W.groups(rows), 1)]


def write_rows(ask: Ask, rows: list[Row], hd: Headings, key: str, per_row: float, ignore: list[str]) -> Written:
    """The visit's paragraphs: one request, or one per heading group over ``write.SPLIT_AT`` rows (``write.groups``),
    joined in menu order."""
    out = Written()
    for n, g in enumerate(W.groups(rows), 1):
        w = write_group(ask, g, hd, f"{key}.g{n}", per_row, ignore)
        out.paras += w.paras
        for name in ("ceiling", "calls", "repaired", "shortened", "refused"):
            setattr(out, name, getattr(out, name) + getattr(w, name))
        for name in (*_LISTS, "stray_removed"):
            getattr(out, name).extend(getattr(w, name))
        out.groups += 1
    order = {h: i for i, h in enumerate(hd.canon)}
    out.paras.sort(key=lambda p: order.get(p.heading, len(order)))
    out.words = W.words(out.paras)
    out.over = int(out.words > W.OVER * out.ceiling)  # the visit's entry against the visit's ceiling
    return out


__all__ = ["Ask", "Ended", "Review", "SAID", "ceiling", "endings", "kept_short", "named", "needs_shorten",
           "repair_request", "review", "shorten_request", "shown", "write_group", "write_request", "write_rows", "Written"]  # fmt: skip
