"""What the facts checker asked to see (facts_question.py), fulfilled by code at no cost: a page opened, or the
whole matter searched for a value.

OPEN (:func:`open_page`): a page of a file the matter's index lists, as its text or its picture (facts_question
``material``); a page with neither is nothing.

SEARCH (:func:`search`): every saved page of every unwalled file but those whose only text is the lead's own reading, and the request, thread, base, typed fields and
firm examples (verify_found ``other_texts``), read with the independent read's own loose matchers: an amount however
written (verify_found ``prints_amount``), a date in any common form (``prints_date``), anything else as its words.
At most :data:`HITS` hits, ranked by how many of the words near the value in the sentence, and of the sentence
itself, the page shares; the top :data:`OPENED` pages are opened, and the hits are listed with how many there were.
A ``words`` search ranks the pages by how many of the words they print (facts_words ``rank``).

A section gains at most facts_question ``EXTRA_PAGES`` pages from its asks; a page it was already handed is not
handed again. No name, value or document is typed in here.
"""

from __future__ import annotations

import re
from typing import Any

from document_deliverables.support import result_sweep as rs
from document_deliverables.support import verify_found
from document_deliverables.support import verify_statements as vs
from document_deliverables.support.check_questions import Ctx, Material, Unit

HITS, OPENED = 12, 4
SNIPPET = 240
_WORD = re.compile(r"[a-z0-9]{3,}")


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def _matches(value: str, kind: str) -> Any:
    """A test of one text for the value, by its kind."""
    cents = rs.cents(value if "$" in value else "$" + value) if kind == "amount" else set()
    dates = rs.dates(value) if kind == "date" else set()
    flat = vs.flat(value)
    if cents:
        return lambda t: any(verify_found.prints_amount(t, c) for c in cents)
    if dates:
        return lambda t: any(verify_found.prints_date(t, d) for d in dates)
    return lambda t: len(flat) >= 3 and flat in vs.flat(t)


def _first(text: str, words: str) -> str:
    """The first of the words the text prints, to centre its snippet on."""
    low = text.lower()
    return next((w for w in _WORD.findall(words.lower()) if w in low), "")


def _snippet(text: str, value: str) -> str:
    flat = " ".join(text.split())
    at = flat.lower().find(vs.flat(value))
    start = max(0, (at if at >= 0 else 0) - SNIPPET // 2)
    return flat[start : start + SNIPPET]


def corpus(ctx: Ctx) -> list[tuple[str, int, str]]:
    """Everything a search reads, each (file, page, text); page 0 for a text that is no record page. The lead's own
    reading is never in it; read once per check (``ctx.memo``)."""
    from document_deliverables.support import facts_question as fq

    if isinstance(got := ctx.memo.get("corpus"), list):
        return got
    pl = fq.plan(ctx)
    out = [(name, n, text) for name in sorted(pl["pages"]) for n, text in enumerate(pl["pages"][name], 1)
           if text.strip() and not fq.lead_read(text)]  # fmt: skip
    other = "the request, its thread, the base or the typed fields"
    out += [(other, 0, t) for t in verify_found.other_texts(ctx.home, ctx.row, getattr(ctx.saved, "prep", None))]
    ctx.memo["corpus"] = out
    return out


def search(ctx: Ctx, value: str, kind: str, near: str, sentence: str = "") -> tuple[list[tuple[str, int, str]], int]:
    """(the ranked hits, each (file, page, snippet); page 0 for a text that is no record page; how many there were)."""
    test, want = _matches(value, kind), _words(f"{near} {sentence}") - _words(value)
    if kind == "words":  # the pages that print the most of the words (facts_words.py)
        from document_deliverables.support import facts_words

        found = facts_words.hits(ctx, value, sentence)
        return [(name, n, _snippet(text, _first(text, value))) for _s, name, n, text in found[:HITS]], len(found)
    hits = [(len(want & _words(text)), name, n, text) for name, n, text in corpus(ctx) if test(text)]
    hits.sort(key=lambda h: (-h[0], h[1], h[2]))
    return [(name, n, _snippet(text, value)) for _s, name, n, text in hits[:HITS]], len(hits)


def open_page(ctx: Ctx, file: str, page: int) -> Material | None:
    from document_deliverables.support import facts_question as fq

    return fq.material(ctx, file, page)


def fulfil(ctx: Ctx, unit: Unit, asks: list[dict[str, Any]]) -> list[Material]:
    """The pages and search results the asks call for, at most facts_question ``EXTRA_PAGES`` new pages."""
    from document_deliverables.support import facts_question as fq

    from document_deliverables.support import facts_tables

    have = {
        m.label for m in unit.material if not m.text.startswith(facts_tables.EXCERPT_HEAD)
    }  # an excerpt opens whole
    lines = unit.context.get("lines", [])
    pages: list[Material] = []
    listed: list[Material] = []

    def add(m: Material | None) -> None:
        if m is not None and m.label not in have and len(pages) < fq.EXTRA_PAGES:
            have.add(m.label)
            pages.append(m)

    for a in asks[: fq.ASKS_MAX]:
        if "open" in a:
            add(open_page(ctx, a["open"]["file"], a["open"]["page"]))
            continue
        s = a["search"]
        n = a.get("n")
        sentence = lines[n - 1].text if isinstance(n, int) and 1 <= n <= len(lines) else ""
        hits, count = search(ctx, s["value"], s["kind"], s["near"], sentence)
        said = "\n".join(f"- {name} | page {p}: {snip}" if p else f"- {name}: {snip}" for name, p, snip in hits)
        listed.append(Material("text", f"search for {s['value']!r} ({count} hits, {len(hits)} shown)",
                               said or "(no page prints it)"))  # fmt: skip
        for name, p, _snip in [h for h in hits if h[1]][:OPENED]:
            add(open_page(ctx, name, p))
    return [*listed, *pages]


__all__ = ["HITS", "OPENED", "corpus", "fulfil", "open_page", "search"]
