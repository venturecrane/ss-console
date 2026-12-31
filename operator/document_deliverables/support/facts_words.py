"""The words search of the facts checker (facts_question.py), at no cost: the pages of the matter ranked by what a
sentence shares with them, so a page that states a fact with a DIFFERENT value than the sentence (the page a wrong
fact is wrong against) is found though it prints none of the sentence's amounts or dates.

DISTINCTIVE WORDS (:func:`distinctive`): the sentence's words of three letters or more, as result_sweep reads words
(its ``_words_of``), less the papers' common words, titles and months (result_sweep ``ordinary``) and less every word
on more than :data:`COMMON_SHARE` of the matter's pages. A table row's column headings are in its text, so they count.

RANK (:func:`rank`). Each page but one whose only text is the lead's own reading scores, for the words it prints,
the sum of each word's rarity (log of pages over the pages that print it): a provider's name on a tenth of the matter
counts, a word on every page does not. The sentence before it in its paragraph adds half its words' rarity (it often
names the provider or the date the sentence leaves out). A page that prints, near one of those words, a value of the
kind the sentence states (an amount for an amount, a date for a date, the same date most) gains :data:`VALUE`: the
page that states the same thing with another value. A page in a file the section's own leads come from gains
:data:`SAME_FILE`. A page ranks when it prints at least :func:`least` of the distinctive words.

SEEDS (:func:`seeds`, its reason :func:`why`): for a sentence that states a fact (verify_statements ``FACT_KINDS``),
the pages among the top :data:`SEEDED` of a strong rank that are not its own leads (one below the top only when it
scores :data:`CLOSE` of the top's), whatever file its leads are in (a
lead in the same file as the truth is how a wrong citation would hide it); none when the rank is weak (the top page
prints fewer than :data:`STRONG` distinctive words) or tied (more than :data:`TIES` other pages score as high): that
is left to the checker's own ask. A seeded page is handed as "found by search, not cited by the writer" (check_call
``content``). The sentence (and the one
before it) is the only search input: never a claim's text or quote.

No name, value, matter or document is typed in here.
"""

from __future__ import annotations

import datetime
import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from document_deliverables.support import result_sweep as rs
from document_deliverables.support import verify_statements as vs
from document_deliverables.support.check_questions import Ctx

#: Seeded pages per sentence: where the sentence's words single a page out it is the top one or two; each more page is
#: up to a page of text more in the call.
SEEDED = 2
#: A page below the top one is seeded only when it scores this share of the top page's score: a near second, not
#: merely the next page.
CLOSE = 0.8
#: A word on more than this share of the matter's pages says nothing of which page.
COMMON_SHARE = 0.5
#: What a nearby value of the sentence's kind, and a page in a file the section cites, add (a moderately rare word's
#: worth: e ** 1.5 is about one page in five).
VALUE, SAME_DATE, SAME_FILE = 1.5, 3.0, 1.0
#: How near a value must be to one of the words, in characters: a line or two.
NEAR = 300
#: A rank too weak to seed from: the top page prints fewer than STRONG distinctive words, or more than TIES other pages
#: score as high (the words do not single a page out).
STRONG, TIES = 2, 2


@dataclass(frozen=True)
class _Page:
    words: frozenset[str]
    low: str
    amounts: tuple[int, ...]  # where an amount is printed
    dates: tuple[tuple[int, str], ...]  # where a date is printed, and which


def _index(ctx: Ctx) -> tuple[dict[tuple[str, int], _Page], Counter[str]]:
    """Each searchable page's words and value places, and on how many pages each word is (kept in ``memo``)."""
    from packs.law_ca.chronology import values
    from document_deliverables.support import facts_question as fq
    from document_deliverables.support import verify_statements as v

    if "words" in ctx.memo:
        return ctx.memo["words"]
    pages: dict[tuple[str, int], _Page] = {}
    for name, texts in fq.plan(ctx)["pages"].items():
        for n, text in enumerate(texts, 1):
            if text.strip() and not fq.lead_read(text):  # the lead's reading is never searched
                words = frozenset(w for w in rs._words_of([text]) if len(w) >= 3)
                amounts = tuple(m.start() for m in v._DOLLARS.finditer(text))
                dates = tuple((a, iso) for a, _b, iso in values.date_spans(text))
                pages[(name, n)] = _Page(words, text.lower(), amounts, dates)
    df: Counter[str] = Counter(w for p in pages.values() for w in p.words)
    ctx.memo["words"] = (pages, df)
    return pages, df


def distinctive(ctx: Ctx, text: str) -> frozenset[str]:
    pages, df = _index(ctx)
    common, limit = rs.ordinary(), COMMON_SHARE * max(len(pages), 1)
    return frozenset(w for w in rs._words_of([text]) if len(w) >= 3 and w not in common and 0 < df[w] <= limit)


def least(words: frozenset[str]) -> int:
    """The fewest of the words a page must print to rank: two, or one where the sentence has one."""
    return min(2, len(words))


def _near(page: _Page, words: frozenset[str], at: Sequence[int]) -> bool:
    spots = [i for w in words if (i := page.low.find(w)) >= 0]
    return any(abs(a - s) <= NEAR for a in at for s in spots)


def _value_bonus(page: _Page, words: frozenset[str], text: str) -> float:
    bonus = 0.0
    if rs.cents(text) and _near(page, words, page.amounts):
        bonus += VALUE
    if dates := rs.dates(text):
        same = [a for a, iso in page.dates if iso in dates]
        if same and _near(page, words, same):
            bonus += SAME_DATE
        elif _near(page, words, [a for a, _i in page.dates]):
            bonus += VALUE
    return bonus


def scored(ctx: Ctx, text: str, near: Sequence[tuple[str, int]] = (), before: str = ""
           ) -> list[tuple[float, int, str, int]]:  # fmt: skip
    """(score, distinctive words printed, file, page) for every page that ranks, best first (module doc)."""
    want = distinctive(ctx, text)
    if not want:
        return []
    pages, df = _index(ctx)
    n_pages = max(len(pages), 1)
    weight = {w: math.log(n_pages / df[w]) for w in want}
    extra = {w: 0.5 * math.log(n_pages / df[w]) for w in distinctive(ctx, before) - want}
    files = {f for f, _p in near}
    dates = rs.dates(text)
    got = []
    for (name, n), page in pages.items():
        hit = want & page.words
        if len(hit) < least(want):
            continue
        score = sum(weight[w] for w in hit) + sum(v for w, v in extra.items() if w in page.words)
        score += _value_bonus(page, hit, text) + (SAME_FILE if name in files else 0.0)
        dist = min((abs(n - p) for f, p in near if f == name), default=10**9)
        gap = min((abs((datetime.date.fromisoformat(a) - datetime.date.fromisoformat(b)).days)
                   for _x, a in page.dates for b in dates), default=10**9)  # fmt: skip
        got.append((-round(score, 6), dist, gap, name, n, len(hit)))
    return [(-s, k, name, n) for s, _d, _g, name, n, k in sorted(got)]


def rank(ctx: Ctx, text: str, near: Sequence[tuple[str, int]] = (), before: str = "") -> list[tuple[str, int, int]]:
    """(file, page, distinctive words printed), best first (module doc)."""
    return [(name, n, k) for _s, k, name, n in scored(ctx, text, near, before)]


def strong(got: list[tuple[float, int, str, int]]) -> bool:
    """Whether the top page is singled out (module doc)."""
    if not got or got[0][1] < STRONG:
        return False
    return sum(1 for s, *_r in got[1:] if s >= got[0][0] - 1e-9) <= TIES


def why(ctx: Ctx, st: vs.Statement, own: Sequence[tuple[str, int]], near: Sequence[tuple[str, int]]
        ) -> tuple[list[tuple[str, int]], str]:  # fmt: skip
    """(the pages to seed for the sentence, and why: ``seeded``, ``no_fact_kind``, ``weak``, ``tie`` or
    ``top_is_lead``), module doc."""
    if not any(k in vs.FACT_KINDS for k, _v in vs.keys(st.text)):
        return [], "no_fact_kind"
    got = scored(ctx, st.text, [*own, *near], st.before)
    if not got or got[0][1] < STRONG:
        return [], "weak"
    if not strong(got):
        return [], "tie"
    new = [(name, n) for sc, _k, name, n in got[:SEEDED] if (name, n) not in set(own) and sc >= CLOSE * got[0][0]]
    tops = {(name, n) for sc, _k, name, n in got if sc >= got[0][0] - 1e-9}
    if tops & set(own):  # a page the writer cited scores as high as any: the reason names what became of the top
        return new, "top_is_lead"
    return (new, "seeded") if new else ([], "top_is_lead")


def tops(ctx: Ctx, st: vs.Statement, near: Sequence[tuple[str, int]] = ()) -> set[tuple[str, int]]:
    """The pages that score as high as the best for the sentence (a tie of at most :data:`TIES` more)."""
    got = scored(ctx, st.text, near, st.before)
    return {(name, n) for sc, _k, name, n in got if got and sc >= got[0][0] - 1e-9}


def seeds(ctx: Ctx, st: vs.Statement, own: Sequence[tuple[str, int]], near: Sequence[tuple[str, int]]
          ) -> list[tuple[str, int]]:  # fmt: skip
    """The pages code hands a sentence before round one, found by its words (module doc)."""
    return why(ctx, st, own, near)[0]


def hits(ctx: Ctx, words: str, sentence: str) -> list[tuple[int, str, int, str]]:
    """A words ask's hits, as facts_asks ``search`` lists them: (words printed, file, page, text)."""
    from document_deliverables.support import facts_question as fq

    texts = fq.plan(ctx)["pages"]
    return [(k, name, n, texts[name][n - 1]) for name, n, k in rank(ctx, words, before=sentence)]


__all__ = ["COMMON_SHARE", "SEEDED", "distinctive", "hits", "rank", "scored", "seeds", "strong", "tops", "why"]
