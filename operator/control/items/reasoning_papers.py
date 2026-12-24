"""Whether a paper is what it says and what it should be: its words about its attachments against the attachments
themselves, and its sections and tables against the firm's own papers of its kind.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from random import Random

from control.asking import label
from control.checklist import Property
from control.checklist_run import Ctx, Fault, Found
from control.items import reasoning_form as form
from control.items import reasoning_inputs as given
from control.pack import Pack
from control.ports import Ask, Item
from workrunner_adapters.check_questions import Material

# -- what is said of an attachment -----------------------------------------------------------------------------

FILED = "the files filed together"
#: Attachments shown to one call, and statements asked of it.
SHOWN, STATEMENTS = 3, 15
_SPEAKS = re.compile(
    r"\b(?:exhibits?|exhs?\.|exs?\.|attach\w*|enclos\w*|append\w*|annex\w*|cop(?:y|ies)\b)", re.IGNORECASE
)
_A_MARK = r"\b(?:[Ee]xhibits?|EXHIBITS?|[Ee]xhs?\.|[Ee]xs?\.|[Aa]ttachments?|[Aa]ppendix|[Ss]chedule|[Tt]abs?)"
_RUN_OF_MARKS = re.compile(rf"{_A_MARK}\s+\w+\s*(?:-|–|to\b|through\b)\s*\w+")

_ATTACHED = f"""\
You are given the list of the files filed together, what some of the attachments are with their first and last pages, \
and paragraphs of a drafted paper that speak of an attachment. For each item, check everything its paragraph says of \
an attachment: that it is there, its mark, what kind of paper it is, who made it, that it is certified, signed, true \
or complete, its date and its number of pages.

- "met": all of it is true of the attachment as shown, or nothing shown speaks against it.
- "broken": something said of an attachment is not true of it as shown (a paper called certified that bears no \
certification, a report that is a photograph, another mark, date or number of pages), or a paper is said to be \
attached to or filed with this one and is not under "{FILED}". Quote the paragraph's own words.
- "does_not_apply": the paragraph speaks only of papers filed, served or attached somewhere else, or of none."""


def _shown(paper: given.Paper) -> list[Material]:
    kind = paper.path.suffix.lower().lstrip(".") or "unknown"
    count = str(paper.pages) if paper.pages else "not recorded"
    out = [form.text(label(paper.name, "what it is"), f"Mark: {paper.mark or 'none'}. Kind of file: {kind}. "
                     f"Number of pages: {count}.")]  # fmt: skip
    last = max(paper.pages, 1)
    for n in sorted({n for n in (1, 2, 3, last) if n <= last}):
        if (m := given.picture(paper.name, paper.path, n)) is not None:
            out.append(m)
    return out + [form.text(p.label, p.text) for p in paper.paras[:STATEMENTS]]


def _spoken_of(said: str, exhibits: Sequence[given.Paper]) -> tuple[given.Paper, ...]:
    """The attachments whose mark the words give; all of them when they give none, or give a run of marks ("A
    through D"). A mark may be recorded bare ("A"): it is one only after a word for an attachment, or in a list."""
    if _RUN_OF_MARKS.search(said):
        return tuple(exhibits)
    named = [e for e in exhibits if e.mark and _names(said, e.mark)]
    return tuple(named or exhibits)


def _names(said: str, mark: str) -> bool:
    before = "" if " " in mark else rf"(?:{_A_MARK}|,|&|\band)\s+"
    return re.search(rf"{before}(?<!\w){re.escape(mark)}(?!\w)", said) is not None


def _attached(ctx: Ctx, row: Property) -> list[Ask | Found]:
    papers = given.papers(ctx)
    drafted, exhibits = [p for p in papers if not p.exhibit], [p for p in papers if p.exhibit]
    out: list[Ask | Found] = [form.unread(p) for p in drafted if not p.paras]
    listed = "\n".join(f"{p.name}{f' (marked {p.mark})' if p.mark else ''}" for p in papers)
    for paper in drafted:
        spoken = [p for p in paper.paras if _SPEAKS.search(p.text)]
        items = form.per_paragraph(row, spoken, "Is everything this says of an attachment true of it?")
        groups: dict[tuple[given.Paper, ...], list[given.Para]] = {}
        for p in spoken:
            groups.setdefault(_spoken_of(p.text, exhibits), []).append(p)
        for about, said in groups.items():
            for i in range(0, max(len(about), 1), SHOWN):
                handed = [form.text(FILED, listed), *(m for e in about[i : i + SHOWN] for m in _shown(e))]
                for j in range(0, len(said), STATEMENTS):
                    part = said[j : j + STATEMENTS]
                    work = [form.text(p.label, p.text) for p in part]
                    asked = [items[p.label] for p in part]
                    out.append(form.put(given.reader(ctx), asked, _ATTACHED, [*handed, *work]))
    return out


def _false_attachment(ask: Ask, rng: Random) -> form.Planted:
    """One paragraph says a paper is filed with it that is not on the list."""
    material = form.pieces(ask)
    listed = next(m.text for m in material if m.label == FILED)
    mark = next(m for m in rng.sample(range(41, 99), 58) if str(m) not in listed)
    one = rng.choice(ask.items)
    said = next(m.text for m in material if m.label == form.about(one))
    paper = rng.choice(("sworn statement of the caretaker", "certified weather record", "notarized key receipt"))
    sentence = f"A {paper} is attached to this paper and filed with it as Exhibit {mark}."
    material = form.written(material, form.about(one), form.put_in(said, sentence, rng))
    return form.Planted(ask.items, material, frozenset({one.item}))


# -- sections and tables ---------------------------------------------------------------------------------------

NO_EXAMPLE = "empty_shelf"
OUTLINE = "outline"
MISSING, ADDED, ORDER, TABLES = "missing", "added", "order", "tables"
_HEADING = re.compile(r"^\[[^\]]+\] heading: (.+)$", re.MULTILINE)

_SECTIONS = """\
You are given the request and its thread, the outlines of the firm's own finished papers of one kind, and the outline \
of a drafted paper of that kind. An outline lists each heading and each table in order.

Judge by what the firm's papers have in common. Take no account of what belongs to one matter (names, dates, numbers, \
how headings are numbered), of anything the firm's papers do not agree on among themselves, or of a difference the \
thread asks for: those are "met". A heading worded another way is the same section.
"broken" quotes the heading or the table line that is missing, added, out of place or built otherwise, from the \
outline that has it."""

_PARTS = {
    MISSING: "Is every section the firm's papers all have in this paper too?",
    ADDED: "Is every section of this paper one the firm's papers have?",
    ORDER: "Are the sections in the order the firm's papers have them?",
    TABLES: "Is every table the firm's papers all have there, with the same columns and the same kind of rows?",
}


def _outline(by: Pack, name: str, data: bytes, mark: str) -> Material | None:
    try:
        return form.text(label(name, OUTLINE), by.outline(data, mark))
    except Exception:  # noqa: BLE001 - whatever a broken Word file raises; the caller says what that ends in
        return None


def _sections(ctx: Ctx, row: Property) -> list[Ask | Found]:
    out: list[Ask | Found] = []
    by = given.pack(ctx)
    for paper in given.drafted(ctx):
        if by.companion(paper.name):
            continue
        own = _outline(by, paper.name, paper.path.read_bytes(), "D") if paper.paras else None
        if own is None:
            out.append(form.unread(paper))
            continue
        if not paper.examples:
            out.append(Found("not_verified", paper.name, NO_EXAMPLE, paper.name))
            continue
        # each under a name of its own: the paper may keep its example's
        firm = [
            _outline(by, f"the firm's {n}: {e.name}", e.read_bytes(), f"R{n}.") for n, e in enumerate(paper.examples, 1)
        ]
        if None in firm:
            raise Fault("example_unreadable")
        items = [Item(row.id, form.item(paper.name, part), f"{own.label}\n{says}") for part, says in _PARTS.items()]
        handed = [*given.thread(ctx), *(m for m in firm if m), own]
        out.append(form.put(given.reader(ctx), items, _SECTIONS, handed))
    return out


def _other_sections(ask: Ask, rng: Random) -> form.Planted:
    """A section no paper of the firm's has is put in; one they all have is taken out, where there is one."""
    material, at = form.pieces(ask), form.about(ask.items[0])
    own = next(m.text for m in material if m.label == at)
    firm = [set(_HEADING.findall(m.text)) for m in material if m.label.endswith(f" | {OUTLINE}") and m.label != at]
    shared = [h for h in _HEADING.findall(own) if firm and all(h in f for f in firm)]
    lines, expect = own.splitlines(), {ADDED}
    if shared:
        gone = rng.choice(shared)
        lines, expect = [ln for ln in lines if not ln.endswith(f" heading: {gone}")], {ADDED, MISSING}
    made = rng.choice(("Schedule of Harbor Traffic", "Notes on Orchard Upkeep", "Rules of the Chess Club"))
    lines.insert(rng.randint(0, len(lines)), f"[D{len(own.splitlines()) + 1}] heading: {made}")
    expected = frozenset(i.item for i in ask.items if i.item.rpartition("#")[2] in expect)
    return form.Planted(ask.items, form.written(material, at, "\n".join(lines)), expected)


attachment_statements = form.Reading(_attached, _false_attachment)
sections = form.Reading(_sections, _other_sections)

__all__ = ["attachment_statements", "sections"]
