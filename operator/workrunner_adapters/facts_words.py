"""The words search of the facts checker (facts_question.py), at no cost: the pages of the matter ranked by how many
of a sentence's distinctive words they print, so a page that states a fact with a DIFFERENT value than the sentence
(the page a wrong fact is wrong against) is found though it prints none of the sentence's amounts or dates.

DISTINCTIVE WORDS (:func:`distinctive`): the sentence's words of three letters or more, as result_sweep reads words
(its ``_words_of``), less the papers' common words, titles and months (result_sweep ``ordinary``) and less every word
common across the matter: on more than :data:`COMMON_SHARE` of its pages (and more than :data:`COMMON_MIN`). What
is left is mostly names, providers, parties and labels.

RANK (:func:`rank`): every page but one whose only text is the lead's own reading, by how many distinct distinctive
words it prints, at least :func:`least`; ties go to the page nearest one of the given pages of the same file, then
to the page with a date nearest one of the sentence's.

SEEDS (:func:`seeds`): for a sentence that states a fact (verify_statements ``FACT_KINDS``) and has no lead of its
own, the top :data:`SEEDED` pages; for one whose leads are all in other files than the top page's, that page alone.
A seeded page is handed as "found by search, not cited by the writer" (check_call ``content``). The sentence is the
only search input: never a claim's text or quote.

No name, value, matter or document is typed in here.
"""

from __future__ import annotations

import datetime
from collections import Counter
from collections.abc import Sequence
from workrunner_adapters import result_sweep as rs
from workrunner_adapters import verify_statements as vs
from workrunner_adapters.check_questions import Ctx

#: Seeded pages per sentence: the true page is the top one or two where the sentence's names are on it; each more
#: page is up to a page of text more in every call that holds the sentence.
SEEDED = 2
#: A word on more than this share of the matter's pages (and on more than COMMON_MIN) says nothing of which page.
COMMON_SHARE = 0.2
COMMON_MIN = 3
FAR = 10**9


def _index(ctx: Ctx) -> tuple[dict[tuple[str, int], frozenset[str]], Counter[str]]:
    """Each searchable page's words, and on how many pages each word is (kept in ``memo``)."""
    from workrunner_adapters import facts_question as fq

    if "words" in ctx.memo:
        return ctx.memo["words"]
    pages: dict[tuple[str, int], frozenset[str]] = {}
    for name, texts in fq.plan(ctx)["pages"].items():
        for n, text in enumerate(texts, 1):
            if text.strip() and not fq.lead_read(text):  # the lead's reading is never searched
                pages[(name, n)] = frozenset(w for w in rs._words_of([text]) if len(w) >= 3)
    df: Counter[str] = Counter(w for ws in pages.values() for w in ws)
    ctx.memo["words"] = (pages, df)
    return pages, df


def distinctive(ctx: Ctx, text: str) -> frozenset[str]:
    pages, df = _index(ctx)
    common = rs.ordinary()
    limit = max(COMMON_MIN, COMMON_SHARE * len(pages))
    return frozenset(w for w in rs._words_of([text]) if len(w) >= 3 and w not in common and df[w] <= limit)


def least(words: frozenset[str]) -> int:
    """The fewest of the words a page must print to rank: two, or one where the sentence has one."""
    return min(2, len(words))


def _days(text: str, dates: set[str]) -> int:
    if not dates:
        return FAR
    on = rs.dates(text)
    gaps = [abs((datetime.date.fromisoformat(a) - datetime.date.fromisoformat(b)).days) for a in on for b in dates]
    return min(gaps, default=FAR)


def rank(ctx: Ctx, text: str, near: Sequence[tuple[str, int]] = ()) -> list[tuple[str, int, int]]:
    """(file, page, words printed) for every page that ranks, best first (module doc)."""
    from workrunner_adapters import facts_question as fq

    want = distinctive(ctx, text)
    if not want:
        return []
    pages, _df = _index(ctx)
    texts, dates = fq.plan(ctx)["pages"], rs.dates(text)
    got = []
    for (name, n), ws in pages.items():
        if (score := len(want & ws)) >= least(want):
            dist = min((abs(n - p) for f, p in near if f == name), default=FAR)
            got.append((-score, dist, _days(texts[name][n - 1], dates), name, n))
    return [(name, n, -s) for s, _d, _g, name, n in sorted(got)]


def seeds(ctx: Ctx, st: vs.Statement, own: Sequence[tuple[str, int]], near: Sequence[tuple[str, int]]
          ) -> list[tuple[str, int]]:  # fmt: skip
    """The pages code hands a sentence before round one, found by its words (module doc)."""
    if not any(k in vs.FACT_KINDS for k, _v in vs.keys(st.text)):
        return []
    top = [(name, n) for name, n, _s in rank(ctx, st.text, [*own, *near])]
    if not own:
        return top[:SEEDED]
    files = {f for f, _p in own}
    return [] if not top or top[0][0] in files else top[:1]


def hits(ctx: Ctx, words: str, sentence: str) -> list[tuple[int, str, int, str]]:
    """A words ask's hits, as facts_asks ``search`` lists them: (words printed, file, page, text)."""
    from workrunner_adapters import facts_question as fq

    texts = fq.plan(ctx)["pages"]
    return [(s, name, n, texts[name][n - 1]) for name, n, s in rank(ctx, f"{words} {sentence}".strip())]


__all__ = ["COMMON_SHARE", "SEEDED", "distinctive", "hits", "rank", "seeds"]
