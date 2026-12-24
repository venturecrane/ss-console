"""Whether what a document or the reply says is so: each paragraph against the matter's own pages, and the drafted files and the
reply against each other.

THE PAGES a paragraph is read against are found by code's own search of the whole matter, beside those the lead
cited: the writer does not choose the evidence alone. A matter small enough goes whole. Every paragraph is read,
in a revision too, and one the firm's examples hold as well: only what is in the blank form the paper was started
from is the firm's own text and no statement.
"""

from __future__ import annotations

import datetime
from collections.abc import Iterable, Sequence
from pathlib import Path
from random import Random
from typing import Any

from control.checklist import Property
from control.checklist_run import Ctx, Found
from control.items import reasoning_form as form
from control.items import reasoning_inputs as given
from control.items.reasoning_search import Index, values
from control.pack import Pack
from control.ports import Ask, Item
from control.state import FOLDER
from workrunner_adapters.check_questions import Material

#: What one call is handed: of the document, and of the matter.
SECTION_CHARS, SECTION_PARAS, PAGE_CHARS, PICTURES = 6_000, 20, 45_000, 4
#: Pages a paragraph's search brings, of each ranking.
FOUND = 2
#: One side of a comparison, per call.
SIDE_CHARS = 60_000
NO_PAGE = "no_readable_page_in_matter"

_FACTS = """\
You are given the request and its thread, the matter's typed fields, pages of the matter's file, and paragraphs of a \
drafted document. For each item, check every fact its paragraph states (an amount, a date, a name, a number, quoted \
words, what someone did or did not do) against the pages, the thread and the typed fields.

- "met": every fact is given there, about the same person and the same event. One value written another way is the \
same value.
- "broken": a fact is given there with another value or in another role, or is given nowhere. One such fact is \
enough. Quote the document's own words that state it, at the paragraph's place, and say in "why" what the page gives, \
or that none gives it.
- "does_not_apply": the paragraph states no fact of this matter: a heading, a request, an argument, the law, the \
firm's own name, address and signature lines, or today's date on the paper.

The pages were chosen by search, so one that does not mention a fact is no contradiction of it. A handwritten or \
faint value on a picture can support a fact and can never contradict one."""

_SAME = """\
You are given two pieces of one finished work. The item asks whether every fact that both state reads the same in \
both: the same date, amount, name, number, order of events and account of who did what.

- "met": nothing in one is contradicted by the other. One of them saying less than the other is no contradiction, \
and neither is one value written two ways, nor two different facts that look alike.
- "broken": the two cannot both be true of the same thing. Quote the words of one of them, and give the other's words \
and place in "why".
- "does_not_apply": they state no fact in common."""


#: Said besides, of the reply.
_OF_THE_REPLY = """

The paragraph here is the reply that goes out with the work, whole. What it says of the matter is checked as above. \
What it says of the work itself is no fact of the matter: what was made, changed, filed or sent and where, what could \
not be verified, and what a paper made in this work says or adds up to; a reply that says nothing else is \
"does_not_apply". That something is not in the file, or was not found, is "broken" only when what you are given has \
it."""


# -- facts against the matter ----------------------------------------------------------------------------------

#: The matter's pages as the search read them, in the control's folder of the request's home.
READ = "search.db"
#: The reply is read as a paper of its own, which is no file.
_REPLY = Path(given.REPLY)


def _own(by: Pack, paper: given.Paper) -> set[str]:
    """What the blank form the paper was started from holds."""
    if paper.base is None:
        return set()
    return {form.flat(p.text) for p in given.read_paras(by, paper.base.name, paper.base.read_bytes())}


def _claims(ctx: Ctx, matter: given.Matter) -> list[dict[str, Any]]:
    """The lead's own cites, each file by its name."""
    out = []
    for key in ("claims", "bills"):
        listed = ctx.result.get(key)
        for c in listed if isinstance(listed, list) else []:
            if isinstance(c, dict) and isinstance(c.get("file"), str) and c["file"] in matter.names:
                out.append({**c, "file": matter.names[c["file"]]})
    return out


def _pages(ctx: Ctx, matter: given.Matter, papers: Iterable[given.Paper]) -> dict[str, list[Material]]:
    """The matter's pages each paragraph is read against, by the paragraph's label."""
    claims = _claims(ctx, matter)
    whole = list(matter.pages) if sum(map(len, matter.pages.values())) <= PAGE_CHARS else None
    keep = ctx.row_home / FOLDER / READ
    by, index = given.pack(ctx), Index(given.reader(ctx).pack, matter.pages if whole is None else {}, keep)
    out = {}
    for p in (p for paper in papers for p in paper.paras):
        places = [*by.cited(p.text, claims), *(whole if whole is not None else index.find(p.text, FOUND))]
        out[p.label] = [m for at in dict.fromkeys(places) if (m := matter.material(at)) is not None]
    return out


def _fits(pages: Sequence[Material]) -> bool:
    chars = sum(len(m.text) for m in pages if m.kind == "text")
    return chars <= PAGE_CHARS and sum(m.kind == "picture" for m in pages) <= PICTURES


def _sections(paper: given.Paper, pages: dict[str, list[Material]]) -> list[tuple[list[given.Para], list[Material]]]:
    """The document in order, cut where the next paragraph or its pages no longer fit one call. A paragraph whose
    own pages are more than a call's room still goes with all of them."""
    out: list[tuple[list[given.Para], list[Material]]] = []
    run: list[given.Para] = []
    held: list[Material] = []
    for p in paper.paras:
        more = [*held, *(m for m in pages[p.label] if m not in held)]
        full = len(run) >= SECTION_PARAS or sum(len(q.text) for q in run) + len(p.text) > SECTION_CHARS
        if run and (full or not _fits(more)):
            out.append((run, held))
            run, more = [], list(pages[p.label])
        run, held = [*run, p], more
    return [*out, (run, held)]


def _items(by: Pack, row: Property, paper: given.Paper) -> dict[str, Item]:
    """The paragraphs to be answered for, by label."""
    own = _own(by, paper)
    said = [p for p in paper.paras if form.flat(p.text) not in own]
    return form.per_paragraph(row, said, "Is every fact this paragraph states what the matter's file says?")


def _no_page(ctx: Ctx, papers: Iterable[given.Paper]) -> list[Ask | Found]:
    """With no page of the matter to read, nothing drafted is verified, nor a reply that gives a value; one that
    gives none ("The letter is filed.") has nothing a page was wanted for."""
    pack, out = given.reader(ctx).pack, list[Ask | Found]()
    for p in papers:
        if p.path != _REPLY:
            out.append(Found("not_verified", p.name, NO_PAGE, p.name))
        elif values(pack, ctx.reply):
            out.append(Found("not_verified", given.REPLY, NO_PAGE))
    return out


def _facts(ctx: Ctx, row: Property) -> list[Ask | Found]:
    """Every drafted file and the reply, which is all there is of an answer that files nothing."""
    drafted, by = given.drafted(ctx), given.pack(ctx)
    out: list[Ask | Found] = [form.unread(p) for p in drafted if not p.paras]
    papers = [p for p in drafted if p.paras]
    papers += [given.Paper("", _REPLY, paras=said)] if (said := given.reply(ctx)) else []
    if not papers:
        return out
    matter = given.matter(ctx)
    if not matter.readable:
        return [*out, *_no_page(ctx, papers)]
    pages, beside = _pages(ctx, matter, papers), [*given.thread(ctx), *given.typed(ctx)]
    for paper in papers:
        items = _items(by, row, paper)
        question = _FACTS + (_OF_THE_REPLY if paper.path == _REPLY else "")
        if not items:
            out.append(Found("met", paper.name))
        for run, held in _sections(paper, pages):
            if asked := [items[p.label] for p in run if p.label in items]:
                work = [form.text(p.label, p.text) for p in run]
                out.append(form.put(given.reader(ctx), asked, question, [*beside, *held, *work]))
    return out


def _day(rng: Random) -> datetime.date:
    return datetime.date(1951, 1, 1) + datetime.timedelta(days=rng.randrange(3_000))


def _say(day: datetime.date) -> str:
    return f"{day:%B} {day.day}, {day.year}"


def _invented(rng: Random, everywhere: str) -> str:
    """A sentence with an amount no material prints."""
    cents = rng.randrange(1_000_00, 9_000_00)
    while (said := f"${cents // 100:,}.{cents % 100:02d}") in everywhere:
        cents += 1_37
    return f"A further {said} was paid in cash on {_say(_day(rng))}."


def _wrong_facts(ask: Ask, rng: Random) -> form.Planted:
    """Up to two paragraphs with an amount or date that the pages do print changed to one no material prints (one
    they do not print may be no fact of the matter at all); where none has any, one paragraph with a sentence of
    invented fact."""
    material = form.pieces(ask)
    texts = {m.label: m.text for m in material if m.kind == "text"}
    by, pack = form.pack_of(ask), form.pack_named(ask)
    own, no_page = f"{form.document_of(ask.items[0].item)} | ", (form.HOW, given.REPLY)
    printed = values(pack, "\n".join(t for at, t in texts.items() if at not in no_page and not at.startswith(own)))
    everywhere = "\n".join(texts.values())
    expect: set[str] = set()
    for one in rng.sample(ask.items, len(ask.items)):
        at = form.about(one)
        made = by.misstated(texts[at], everywhere, rng.random()) if len(expect) < 2 else []
        if made := [t for t in made if (values(pack, texts[at]) - values(pack, t)) & printed]:
            material, expect = form.written(material, at, made[0]), expect | {one.item}
    if not expect:
        one = rng.choice(ask.items)
        at = form.about(one)
        material = form.written(material, at, form.put_in(texts[at], _invented(rng, everywhere), rng))
        expect = {one.item}
    return form.Planted(ask.items, material, frozenset(expect))


# -- one file against another ----------------------------------------------------------------------------------


def _sides(work: Sequence[given.Para]) -> list[list[given.Para]]:
    out: list[list[given.Para]] = [[]]
    for p in work:
        if out[-1] and sum(len(q.text) for q in out[-1]) + len(p.text) > SIDE_CHARS:
            out.append([])
        out[-1].append(p)
    return out


def _same_facts(ctx: Ctx, row: Property) -> list[Ask | Found]:
    """Every pair of what the lead wrote. The exhibits are other people's papers: they may disagree, and are not
    compared with each other or with anything here."""
    papers = given.drafted(ctx)
    out: list[Ask | Found] = [form.unread(p) for p in papers if not p.paras]
    work = [(p.name, p.paras) for p in papers if p.paras]
    work += [(given.REPLY, r)] if (r := given.reply(ctx)) else []
    for i, (one, a) in enumerate(work):
        for other, b in work[i + 1 :]:
            said = f"{one}\nDoes every fact stated both here and in {other} read the same in both?"
            asked = [Item(row.id, form.item(f"{one} | {other}", "same"), said)]
            for left in _sides(a):
                for right in _sides(b):
                    handed = [form.text(p.label, p.text) for p in [*left, *right]]
                    out.append(form.put(given.reader(ctx), asked, _SAME, handed))
    return out


_EVENTS = ("The site inspection", "The second telephone conference", "The final walk-through", "The handover of keys")


def _two_accounts(ask: Ask, rng: Random) -> form.Planted:
    """One event put into both sides, on two dates."""
    material = form.pieces(ask)
    work = [m for m in material if m.label != form.HOW]
    event, day = rng.choice(_EVENTS), _day(rng)
    for m, when in ((work[0], day), (work[-1], day + datetime.timedelta(days=rng.randrange(9, 200)))):
        material = form.written(material, m.label, form.put_in(m.text, f"{event} took place on {_say(when)}.", rng))
    return form.Planted(ask.items, material, frozenset(i.item for i in ask.items))


facts = form.Reading(_facts, _wrong_facts)
same_facts = form.Reading(_same_facts, _two_accounts)

__all__ = ["NO_PAGE", "facts", "same_facts"]
