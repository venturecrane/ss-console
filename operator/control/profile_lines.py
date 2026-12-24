"""Whether each written rule served to this request is followed: one item for every served line, its ``item`` the
line's entry id, so ``corrections.proof`` can say of every correction that it was answered.

A call is given its own few lines and, of the drafted files and the reply, only the paragraphs code finds nearest
those lines, how each paper opens and closes, and its headings. A line about the writing at large has no nearest
paragraphs, so it also gets some spread evenly over the work. What cannot be settled from that is answered "does not
apply" with the reason, and those lines go on to the Supervisor, who has the whole work.

TWO LINES THAT CANNOT BOTH BE MET. Every call sees all the lines. Such a line is answered "does not apply" (the lead
can mend neither), its ``why`` opening with :data:`CLASH` and the other line's number; :func:`unable_both` reads
those as pairs of entry ids.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from random import Random
from typing import Any

from control.checklist import Property
from control.checklist_run import Ctx, Found
from control.corrections import Line
from control.items import reasoning_form as form
from control.items import reasoning_inputs as given
from control.items.reasoning_request import NEAREST, glance
from control.items.reasoning_search import Index
from control.ports import Ask, Item

LINES = "all the lines"
#: Lines asked in one call; the paragraphs a line at large gets, over the whole work.
AT_ONCE, SPREAD = 12, 24
CLASH = "cannot both be met with line"
_CLASH = re.compile(rf"\s*{CLASH} (\d+)\b", re.IGNORECASE)

_LINES = f"""\
You are given numbered lines, each a written rule of a firm or of the person who signs, on how they want their \
documents; and parts of a finished work: how each paper opens and closes, its headings, the paragraphs that code \
found nearest the lines, and the reply that goes out with it. Each item is one line. Is it followed?

- "met": it is followed wherever it bears on what is shown.
- "broken": it is not. Quote the words that break it. Where the line calls for something that should be in a part you \
are shown and is not there, quote the words that stand in its place. Never "broken" because something may be in a \
part you are not shown.
- "does_not_apply": the line is about something this work does not hold, or cannot be settled from what is shown; say \
which in "why".

When a line and another under "{LINES}" cannot both be met in this work, answer it "does_not_apply" and begin "why" \
with exactly: {CLASH} <the other line's number>. A rule for one case and a rule for all others do not clash."""


def _listed(lines: Iterable[Line]) -> str:
    return "\n".join(f"{ln.number}. {' '.join(ln.text.split())}" for ln in lines)


def _item(row_id: str, number: int, entry_id: str, said: str) -> Item:
    return Item(row_id, entry_id, f"{LINES}\nline {number}: {' '.join(said.split())}")


def _near(pack: str, papers: Sequence[given.Paper], lines: Sequence[Line]) -> list[given.Para]:
    """What of the papers these lines are read against, in order."""
    paras = [p for paper in papers for p in paper.paras]
    index = Index(pack, {p.label: f"{p.place} {p.text}" for p in paras})
    keep = {p.label for p in glance(pack, papers, [ln.text for ln in lines], NEAREST)}
    if any(len(index.find(ln.text, NEAREST)) < NEAREST for ln in lines):
        keep |= {p.label for p in paras[:: max(1, len(paras) // SPREAD)]}
    return [p for p in paras if p.label in keep]


def _asks(ctx: Ctx, row: Property) -> list[Ask | Found]:
    drafted = given.drafted(ctx)
    out: list[Ask | Found] = [form.unread(p) for p in drafted if not p.paras]
    papers, said = [p for p in drafted if p.paras], given.reply(ctx)
    lines = sorted(given.served(ctx), key=lambda ln: ln.number)
    if not papers and not said:
        return [*out, *(Found("not_verified", ln.entry_id, form.NO_UNITS) for ln in lines)]
    for i in range(0, len(lines), AT_ONCE):
        some = lines[i : i + AT_ONCE]
        work = [form.text(p.label, p.text) for p in [*_near(given.reader(ctx).pack, papers, some), *said]]
        items = [_item(row.id, ln.number, ln.entry_id, ln.text) for ln in some]
        out.append(form.put(given.reader(ctx), items, _LINES, [form.text(LINES, _listed(lines)), *work]))
    return out


def _broken_lines(ask: Ask, rng: Random) -> form.Planted:
    """Two more lines, each forbidding words that are there."""
    material = form.pieces(ask)
    listed = next(m.text for m in material if m.label == LINES)
    runs = [r for m in material if m.label not in (form.HOW, LINES) for r in _runs(m.text)]
    number = max(int(n) for n in re.findall(r"^(\d+)\. ", listed, re.MULTILINE))
    items, expect = list(ask.items), set()
    for run in rng.sample(runs, min(2, len(runs))):
        number += 1
        entry_id = f"{rng.getrandbits(80):020x}"
        said = rng.choice(('Never write "{}" in a document.', 'The words "{}" are not to be used.')).format(run)
        listed += f"\n{number}. {said}"
        items.insert(rng.randint(0, len(items)), _item(ask.items[0].property, number, entry_id, said))
        expect.add(entry_id)
    return form.Planted(items, form.written(material, LINES, listed), frozenset(expect))


def _runs(text: str) -> list[str]:
    """Some words that stand together in a text: four, or all of a shorter one."""
    words = text.replace('"', " ").split() if '"' not in text else text.partition('"')[0].split()
    return [" ".join(words[i : i + 4]) for i in range(0, max(1, len(words) - 3), 4)] if words else []


def _line_said(ctx: Ctx, item: str) -> str:
    return next((ln.text for ln in given.served(ctx) if ln.entry_id == item), "")


def unable_both(answers: Iterable[Mapping[str, Any]], served: Iterable[Line]) -> tuple[tuple[str, str], ...]:
    """The pairs of served lines answered as unable to both be met, once each, for ``corrections.proof.Answered``.
    A number no line has, or the line's own, is no pair."""
    by_number = {ln.number: ln.entry_id for ln in served}
    pairs = set()
    for a in answers:
        other = by_number.get(int(m[1])) if (m := _CLASH.match(str(a.get("why") or ""))) else None
        own = str(a.get("item") or "")
        if a.get("answer") == "does_not_apply" and other and own in by_number.values() and other != own:
            pairs.add((min(own, other), max(own, other)))
    return tuple(sorted(pairs))


lines = form.Reading(_asks, _broken_lines, _line_said)

__all__ = ["CLASH", "lines", "unable_both"]
