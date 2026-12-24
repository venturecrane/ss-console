"""A finding the lead answered in place of a change, settled by one more read (``Rebuttals`` of
control/checklist_run.py; this module is itself the part).

The lead's answer, in ``result.json`` ``kept``:

    {"finding": <its id>, "because": {"file": ..., "place": ..., "quote": ...}}

It counts only when code finds the quote, word for word, where it says: in a file of the result, one of the firm's
examples or the blank form (``P4``, ``table 1 row 2``), a page of the matter (``page 3``), the request or its thread,
or the served profile lines (``line 4``). Without a ``place``, anywhere in that file. The lead's own reasons are not
passed on, only the words it points to.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from control import checklist as cl
from control.asking import label
from control.checklist_run import Ctx, Found
from control.items import reasoning_form as form
from control.items import reasoning_inputs as given
from control.items.reasoning_form import Reading
from control.ports import Ask, Item
from workrunner_adapters.check_questions import Material

PROFILE = "the profile"
FINDING = "the finding"
#: How much around the quote is shown of a long page.
AROUND = 6_000

_TIE = """\
A reader found that a finished work breaks one rule, and the one who made the work answers with words from a file. \
Decide it afresh: you are given the rule, the finding, the place in the work it is about, and the words given in \
answer with what stands around them. Neither side is to be taken at its word.

- "broken": the finding is right, and the words given in answer do not change that. Quote the words of the work that \
break the rule.
- "met": the words given in answer show that the work is right as it stands.
- "does_not_apply": the rule does not bear on the place at all."""


def _said(ctx: Ctx) -> Iterable[tuple[str, str, str]]:
    """Every text a quote may be from, as (file, place, text): free, so all of it is looked through."""
    papers = given.papers(ctx)
    shelf = {p.name: p for paper in papers for p in [*paper.examples, *([paper.base] if paper.base else [])]}
    for paper in papers:
        yield from ((p.file, p.place, p.text) for p in paper.paras)
    yield from ((p.file, p.place, p.text) for p in given.reply(ctx))
    for name, path in shelf.items():
        yield from ((p.file, p.place, p.text) for p in given.read_paras(given.pack(ctx), name, path.read_bytes()))
    matter = given.matter(ctx)
    yield from ((name, f"page {n}", text) for (name, n), text in matter.pages.items())
    for m in given.thread(ctx):
        file, _, place = m.label.partition(" | ")
        yield file, place, m.text
        yield place, "", m.text
    if (ctx.row_home / "inputs" / "profile.json").is_file():
        yield from ((PROFILE, f"line {ln.number}", ln.text) for ln in given.served(ctx))


def _plain(text: str) -> str:
    return " ".join(text.split())


def _find(ctx: Ctx, file: str, place: str, quote: str) -> Material | None:
    """The text at the place that holds the quote, cut to what is around it."""
    want = _plain(quote)
    if not given.words_on(want):
        return None
    name = given.matter(ctx).names.get(file, file)
    for own, at, text in _said(ctx):
        said = _plain(text)
        if own in (file, name) and place in ("", at) and want in said:
            start = max(0, said.index(want) - AROUND // 2)
            return form.text(label(own, at) if at else own, said[start : start + AROUND + len(want)])
    return None


def tie_break(ctx: Ctx, row: cl.Property, found: Found, kept: Mapping[str, Any]) -> Ask | None:
    because = kept.get("because")
    said = because if isinstance(because, Mapping) else {}
    file, place, quote = (said.get(k, "") for k in ("file", "place", "quote"))
    if not all(isinstance(v, str) for v in (file, place, quote)):
        return None
    answer = _find(ctx, file.strip(), place.strip(), quote)
    if answer is None:
        return None
    reading = cl.built(row) if row.check == cl.REASONING else None
    rule = reading.about(ctx, found.item) if isinstance(reading, Reading) else ""
    faulted = _find(ctx, found.file, found.place, found.quote)
    if faulted is None and found.quote:
        faulted = form.text(label(found.file, found.place) or "the work", found.quote)
    what = f"The rule: {row.says}.{f' In this case: {_plain(rule)}' if rule else ''}\nThe finding: {found.why or 'it is broken'}"
    material = [form.text(FINDING, what), *([faulted] if faulted else []), answer]
    asked = f"{FINDING}\nIs the rule broken? The words given in answer, at {answer.label}: {_plain(quote)}"
    return form.put(given.reader(ctx), [Item(row.id, found.item, asked)], _TIE, material)


__all__ = ["tie_break"]
