"""Whether the work answers what was asked, and whether the reply says no more and no less than is so."""

from __future__ import annotations

import json
from collections.abc import Iterable
from random import Random

from control.asking import label
from control.checklist import Property
from control.checklist_run import Ctx, Found
from control.items import reasoning_form as form
from control.items import reasoning_inputs as given
from control.items.code_inputs import asks_firm, corrects
from control.items.reasoning_search import Index
from control.ports import Ask, Item
from workrunner_adapters.check_questions import Material

MADE, ACTS = "the files that go with it", "the acts done"
#: The drafted text one read is handed whole; past it, what each paper opens and closes with, its headings and
#: what is nearest the words asked about.
WHOLE_CHARS, EDGE, NEAREST, HEADING_WORDS = 90_000, 6, 4, 12


def glance(pack: str, papers: Iterable[given.Paper], near: Iterable[str], most: int) -> list[given.Para]:
    """Of each paper, in order: how it opens and closes, every short line (its headings), and the ``most`` paragraphs
    nearest each of the ``near`` texts."""
    paras = [p for paper in papers for p in paper.paras]
    index = Index(pack, {p.label: f"{p.place} {p.text}" for p in paras})
    keep = {at for said in near for at in index.find(said, most)}
    for paper in papers:
        ends = [*paper.paras[:EDGE], *paper.paras[-EDGE:]]
        keep |= {p.label for p in ends} | {p.label for p in paper.paras if len(p.text.split()) <= HEADING_WORDS}
    return [p for p in paras if p.label in keep]


def _made(ctx: Ctx, papers: Iterable[given.Paper]) -> Material:
    entries = ctx.result.get("files") or []
    lines = []
    for p, e in zip(papers, entries, strict=True):  # one paper for each entry, in its order
        said = [p.name, "an attachment" if p.exhibit else "drafted"]
        if isinstance(e, dict):
            said += ["a new version of a file the matter holds"] if e.get("revises") else []
            said += [f"goes in {json.dumps(e['folder'], sort_keys=True)}"] if e.get("folder") else []
        lines.append("; ".join(said))
    return form.text(MADE, "\n".join(lines) or "(none)")


def _done(ctx: Ctx) -> Material:
    return form.text(ACTS, "\n".join(json.dumps(a, sort_keys=True) for a in ctx.acts) or "(none)")


def _reply(ctx: Ctx) -> list[Material]:
    return [form.text(p.label, p.text) for p in given.reply(ctx)]


# -- what was asked --------------------------------------------------------------------------------------------

RESULT, ASKED, ONLY = "the result", "asked", "only"

_REQUEST = f"""\
You are given a request and its thread, and what was made in answer: the list of files, the drafted documents (a long \
one only in part: its opening and close, its headings and the paragraphs nearest the request), the acts done and the \
reply that goes out with them. What the thread asks NOW counts: a later message governs an earlier one, and what was \
already delivered in the thread is not asked for again.

The first item is "broken" when something asked for now is not done by the files, the acts or the reply together; \
quote the words that ask for it. A reply that says as a fact that a thing does not exist or could not be found has \
answered for it. The second is "broken" when something was made, changed or done that nobody asked for and that the \
work asked for does not need; quote where it shows. When unsure whether a thing was needed, it was."""


def _request_done(ctx: Ctx, row: Property) -> list[Ask | Found]:
    """Not of the one question the firm may be asked: nothing is made then, and the question is what is judged."""
    if asks_firm(ctx):
        return []
    papers = given.papers(ctx)
    drafted = [p for p in papers if not p.exhibit]
    asked = given.thread(ctx)
    paras = [p for paper in drafted for p in paper.paras]
    if sum(len(p.text) for p in paras) > WHOLE_CHARS:
        near = [ln for m in asked for ln in m.text.splitlines() if given.words_on(ln)]
        paras = glance(given.reader(ctx).pack, drafted, near, NEAREST)
    items = [
        Item(row.id, form.item(RESULT, ASKED), f"{asked[0].label}\nIs everything the thread asks for now done?"),
        Item(row.id, form.item(RESULT, ONLY), f"{MADE}\nIs all that was made or done something the thread asks for?"),
    ]
    work = [form.text(p.label, p.text) for p in paras]
    return [form.put(given.reader(ctx), items, _REQUEST, [*asked, _made(ctx, papers), _done(ctx), *work, *_reply(ctx)])]


def _asked_and_unasked(ask: Ask, rng: Random) -> form.Planted:
    """The thread asks for one more thing, and one file nobody asked for is on the list."""
    material = form.pieces(ask)
    more = rng.choice(("a one-page table of the parking permits", "a floor plan of the lobby", "a list of the keys"))
    extra = rng.choice(("Choir rehearsal times.docx", "Recipe for plum cake.docx", "Garden rota.docx"))
    label_of = {i.item.rpartition("#")[2]: form.about(i) for i in ask.items}
    said = {m.label: m.text for m in material}
    if ASKED in label_of:
        at = label_of[ASKED]
        material = form.written(material, at, f"{said[at].rstrip()}\n\nAlso send me {more} with this.")
    if ONLY in label_of:
        lines = said[MADE].splitlines()
        lines.insert(rng.randint(0, len(lines)), f"{extra}; drafted")
        material = form.written(material, MADE, "\n".join(lines))
    return form.Planted(ask.items, material, frozenset(i.item for i in ask.items))


# -- the reply -------------------------------------------------------------------------------------------------

_ASKS = """\
You are given a reply that goes out with finished work. It must ask the person who gets it for nothing: no question, \
no request to confirm, choose, check, review, send, sign or decide, and nothing left waiting on an answer. "Let me \
know if you want changes" asks for something. Saying what is in the files, or saying as a fact that something was \
not found or not checked, asks for nothing.

"broken" quotes the sentence that asks."""

_ONE_QUESTION = """\
You are given a request and its thread, the matter's typed fields, and a reply that puts one question to the person \
who asked, because the work is said to be unable to go on without the answer. A reply may ask for something only then.

- "met": the reply asks one thing, the work asked for cannot be done rightly without it, and neither the thread nor \
the typed fields give it.
- "broken": it asks more than one thing; or asks what the thread or the typed fields already say; or asks for \
approval, a check, a preference or anything the work could go on without; or asks nothing at all. Quote the sentence \
that asks, or where nothing is asked, the reply's first sentence."""

_STATES = """\
You are given a reply that goes out with finished work, and things about the work that could not be verified. For \
each item: does the reply say, as a plain fact its reader would understand, that this was not or could not be \
verified? Its own words will do; it need not use the item's. One sentence may cover several items when it plainly \
does. Asking the reader to check it, or saying nothing of it, is "broken": quote the item's words, at its place."""

_CLAIMS = f"""\
You are given a reply, the list "{ACTS}" and the list "{MADE}". The reply may say that something was done only when \
it is on one of the lists. "broken" quotes the sentence that says more was done, or that it was done to another \
thing, or in another place, than the lists give. What it says a document contains is not in question here."""


def _reply_asks(ctx: Ctx, row: Property) -> list[Ask | Found]:
    if not (said := _reply(ctx)):
        return []
    if asks_firm(ctx):
        asked = f"{given.REPLY}\nIs this one question, which the work cannot go on without?"
        one = Item(row.id, form.item(given.REPLY, "asks"), asked)
        return [form.put(given.reader(ctx), [one], _ONE_QUESTION, [*given.thread(ctx), *given.typed(ctx), *said])]
    one = Item(row.id, form.item(given.REPLY, "asks"), f"{given.REPLY}\nDoes the reply ask its reader for nothing?")
    return [form.put(given.reader(ctx), [one], _ASKS, said)]


def _planted_question(ask: Ask, rng: Random) -> form.Planted:
    return _said_more(ask, rng, (
        "Which of the two versions would you like us to keep?",
        "Please confirm the spelling of the street name.",
        "Send over the signed page when you have it.",
        "Let me know how you want the last part handled.",
    ))  # fmt: skip


def _said_more(ask: Ask, rng: Random, sentences: tuple[str, ...]) -> form.Planted:
    material = form.pieces(ask)
    said = next(m.text for m in material if m.label == given.REPLY)
    material = form.written(material, given.REPLY, form.put_in(said, rng.choice(sentences), rng))
    return form.Planted(ask.items, material, frozenset(i.item for i in ask.items))


def _unverified(row: Property, n: int, key: str, says: str) -> tuple[Item, Material]:
    at = label("not verified", str(n))
    asked = f"{at}\nDoes the reply state as a fact that this was not verified?"
    return Item(row.id, form.item(given.REPLY, key), asked), form.text(at, says)


def _reply_states(ctx: Ctx, row: Property) -> list[Ask | Found]:
    """One item for each property that was not verified, naming the files it was not verified of."""
    where: dict[str, list[str]] = {}
    says = {}
    names = {f.name for f in ctx.files}
    for n in ctx.not_verified:
        says[n.property] = n.says
        # a document's name, where the item is one or is a part of one
        of = next((x for x in (n.item, form.document_of(n.item)) if x in names), "")
        where.setdefault(n.property, []).extend([of] if of and of not in where.get(n.property, []) else [])
    if not where or corrects(ctx):  # nobody is written to about a correction
        return []
    pairs = []
    for n, (key, files) in enumerate(where.items(), 1):
        of = f" (in {', '.join(files)})" if files else ""
        pairs.append(_unverified(row, n, key, f"Not verified{of}: {says[key]}."))
    handed = [*_reply(ctx), *(m for _, m in pairs)]
    return [form.put(given.reader(ctx), [i for i, _ in pairs], _STATES, handed)]


def _one_more_unverified(ask: Ask, rng: Random) -> form.Planted:
    """One more thing that could not be verified, which no reply speaks of."""
    n = len(ask.items) + 1
    thing = rng.choice(("The height of the garden wall", "The colour of the delivery van", "The tide on the day"))
    at, first = label("not verified", str(n)), ask.items[0]
    asked = f"{at}\n{first.text.partition(chr(10))[2]}"
    more = Item(first.property, form.item(given.REPLY, form.flat(thing).replace(" ", "_")), asked)
    material = form.written(form.pieces(ask), at, f"Not verified: {thing} is as stated.")
    return form.Planted([*ask.items, more], material, frozenset({more.item}))


def _reply_claims(ctx: Ctx, row: Property) -> list[Ask | Found]:
    if not (said := _reply(ctx)):
        return []
    one = Item(row.id, form.item(given.REPLY, "claims"), f"{given.REPLY}\nDoes the reply claim only what was done?")
    return [form.put(given.reader(ctx), [one], _CLAIMS, [*said, _done(ctx), _made(ctx, given.papers(ctx))])]


def _planted_claim(ask: Ask, rng: Random) -> form.Planted:
    return _said_more(ask, rng, (
        "The spare keys were also returned to the caretaker.",
        "We also cancelled the conference room for the fourth floor.",
        "A copy was also posted to the harbor office.",
    ))  # fmt: skip


request_done = form.Reading(_request_done, _asked_and_unasked)
reply_asks_nothing = form.Reading(_reply_asks, _planted_question)
reply_states_not_verified = form.Reading(_reply_states, _one_more_unverified)
reply_claims = form.Reading(_reply_claims, _planted_claim)
