"""Admitted changes written into the delivered Word file, in the same paragraphs, in the firm's formatting.

Each change names a unit and a part (units.py) and carries the part's complete new text, paragraphs
separated by "\\n". The text goes into the part's own paragraphs: each keeps its paragraph properties and
the label words it opens with ("RESPONSE TO SPECIAL INTERROGATORY NO. 7:", "Case No.:"), and its new words
take the formatting of its first run of words. More lines than paragraphs are written as copies of the
part's last paragraph after it; fewer leave the part's later paragraphs out. Nothing else in the file is
touched: every other byte of ``word/document.xml`` and every other part of the package is carried over.

``append_item`` adds one item at the end: a copy of the last item, numbered one more, its parts written as
any other change's are. ``remove_unit`` takes one paragraph unit (``para:N``) out of the body whole: its
paragraph and nothing else (located.py admits it only when every word of the paragraph is located). Anything code cannot do exactly is refused (``ApplyError``), never approximated.
"""

from __future__ import annotations

import html
import re
from collections.abc import Sequence
from dataclasses import dataclass

from packs.law_ca.documents.revise import runs
from packs.law_ca.documents.revise import units as units_mod
from packs.law_ca.documents.revise.units import Piece, Units
from packs.law_ca.wordxml import Span, TEXT_RUN, first, read_xml, runs_text, spans, with_xml

KINDS = ("replace", "shorten", "add_sentence", "caption_field", "append_item", "remove_unit")
_PARA_IDS = re.compile(r'\s+w14:(?:paraId|textId)="[^"]*"')
_NUMBER = re.compile(r"NO\.?\s*(\d+)", re.I)


@dataclass(frozen=True)
class Change:
    target: str
    part: str
    kind: str
    text: str = ""
    parts: dict[str, str] | None = None
    #: Where each line goes, by the delivered paragraph's place in the part (units.plan_lines): set by code
    #: (located.admit, with which paragraphs may go), or read by plan_of when no one set it.
    plan: units_mod.Plan | None = None


class ApplyError(ValueError):
    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code, self.why = code, why


def apply(docx: bytes, changes: Sequence[Change]) -> bytes:
    """The Word file with every change in it; refused whole when any one cannot be made exactly."""
    xml = read_xml(docx)
    for change in changes:
        if change.kind not in KINDS:
            raise ApplyError("no_such_kind", f"{change.kind!r} is not a kind of change")
    appends = [c for c in changes if c.kind == "append_item"]
    if len(appends) > 1:
        raise ApplyError("not_last_plus_one", "one item is appended at a time")
    edits = [c for c in changes if c.kind != "append_item"]
    xml = _write(units_mod.read_document_xml(xml), edits)
    if appends:
        xml = _append(xml, appends[0])
    return with_xml(docx, xml)


def targets(doc: Units, change: Change) -> list[Piece]:
    """The paragraphs a change writes, refused when its unit or part is not in the document."""
    unit = doc.unit(change.target)
    if unit is None:
        raise ApplyError("no_such_unit", f"the document has no {change.target}")
    if change.part not in unit.parts:
        raise ApplyError("no_such_part", f"{change.target} has no {change.part}")
    found = doc.pieces(change.target, change.part)
    if not found:
        raise ApplyError("no_such_part", f"{change.target}'s {change.part} has no paragraph to write into")
    return found


def removed_region(doc: Units, unit_id: str) -> Span:
    """The paragraph a ``remove_unit`` takes out: a paragraph unit's own, refused for any other unit."""
    unit = doc.unit(unit_id)
    if unit is None or unit.kind != "paragraph":
        raise ApplyError("no_such_unit", f"only a paragraph is removed whole, and {unit_id} is none")
    return doc.region(unit_id)


def _write(doc: Units, changes: Sequence[Change]) -> str:
    """Every change written, last in the document first, so each one's offsets still hold."""
    planned: list[tuple[Span, str]] = []
    for change in changes:
        if change.kind == "caption_field" and not change.target.startswith("caption:"):
            raise ApplyError("no_such_unit", "a caption change names a caption field")
        if change.kind == "remove_unit":
            planned.append((removed_region(doc, change.target), ""))
            continue
        found = targets(doc, change)
        region = Span(found[0].span.start, found[-1].span.end)
        planned.append((region, _rewrite_part(doc.xml, found, change.plan or plan_of(doc, change))))
    planned.sort(key=lambda p: p[0].start)
    for (a, _), (b, _) in zip(planned, planned[1:]):
        if b.start < a.end:
            raise ApplyError("overlapping", "two changes write the same paragraphs")
    xml = doc.xml
    for region, text in reversed(planned):
        xml = xml[: region.start] + text + xml[region.end :]
    return xml


def lines_of(text: str) -> list[str]:
    """A part's new text as its paragraphs' words: one per line, blank lines none."""
    return [line for line in text.split("\n") if line.strip()]


def part_texts(doc: Units, change: Change) -> tuple[list[str], frozenset[int]]:
    """The words of each paragraph of the part a change writes, in order, and the places of those that open
    with a label (never removed)."""
    found = targets(doc, change)
    texts = [_said(doc.xml[p.span.start : p.span.end], p.keep) for p in found]
    return texts, frozenset(i for i, p in enumerate(found) if p.keep)


def plan_of(doc: Units, change: Change, removable: set[int] | None = None) -> units_mod.Plan:
    """Where each line of a change's text goes (units.plan_lines); ApplyError when structure cannot tell."""
    texts, keep = part_texts(doc, change)
    props = [first(doc.xml[p.span.start : p.span.end], "w:pPr") for p in targets(doc, change)]
    try:
        return units_mod.plan_lines(texts, lines_of(change.text), keep, removable, props)
    except units_mod.Unplanned as exc:
        raise ApplyError("paragraphs_unclear", str(exc)) from exc


def _rewrite_part(xml: str, found: list[Piece], plan: units_mod.Plan) -> str:
    """The region from the part's first paragraph to its last, rewritten by the plan, paragraph by paragraph:
    a kept one byte for byte, an edited one in its own properties, a removed one gone, an added one in the
    properties of the paragraph it follows (the first, before it). What lies between the part's paragraphs (a
    table, an empty paragraph) is carried over as it was."""
    paras = [xml[p.span.start : p.span.end] for p in found]
    own = {i: (kind, words) for kind, i, words in plan if kind != "add"}
    added: dict[int, list[str]] = {}
    for kind, i, words in plan:
        if kind == "add":
            added.setdefault(i, []).append(words)
    if any(p.keep and i not in own for i, p in enumerate(found)):
        raise ApplyError("label_would_go", "the new text leaves out a paragraph that opens with a label")

    def copy_of(n: int, line: str) -> str:
        return rewrite(_PARA_IDS.sub("", paras[n]), "", line, drop_keep=found[n].keep)

    out = [copy_of(0, line) for line in added.get(-1, [])]
    for n, piece in enumerate(found):
        if n in own:
            kind, words = own[n]
            same = kind == "keep" or words == _said(paras[n], piece.keep)
            out.append(paras[n] if same else _edit(paras[n], piece.keep, words))
        out += [copy_of(n, line) for line in added.get(n, [])]
        if n + 1 < len(found):
            out.append(xml[piece.span.end : found[n + 1].span.start])
    return "".join(out)


def _said(p_xml: str, keep: str) -> str:
    """A paragraph's words after its label, as units.py reads them for a part."""
    words = runs_text(p_xml)
    return words[len(keep) :].strip() if keep else words


def _edit(p_xml: str, keep: str, line: str) -> str:
    """The paragraph with its part's words made ``line``, inside its own runs (runs.py): the label and every
    unchanged word keep their runs byte for byte, and a change that would touch anything but plain words, or
    a paragraph holding a tracked change, is refused (``locked_content``). Review 2026-12-07: a rewrite made a
    paragraph one formatting, dropping italics, a footnote reference and a tracked insertion."""
    words = runs_text(p_xml)
    if keep:
        rest = words[len(keep) :]
        lead = rest[: len(rest) - len(rest.lstrip())] or (" " if line and not keep.endswith(" ") else "")
        trail = rest[len(rest.rstrip()) :]
        new = words[: len(keep)] + (lead + line + trail if line else "")
    else:
        new = line
    try:
        return runs.edit(p_xml, new)
    except runs.Locked as exc:
        raise ApplyError("locked_content", str(exc)) from exc


def _run_texts(p_xml: str) -> list[tuple[Span, str]]:
    return [(r, runs_text(p_xml[r.start : r.end])) for r in spans(p_xml, "w:r")]


def _text_run(r_pr: str, words: str) -> str:
    if not words:
        return ""
    return f'<w:r>{r_pr}<w:t xml:space="preserve">{html.escape(words, quote=False)}</w:t></w:r>'


def rewrite(p_xml: str, keep: str, words: str, *, drop_keep: str = "") -> str:
    """The paragraph with its words after ``keep`` replaced by ``words``.

    Its open tag and properties stay; the runs holding ``keep`` stay as they are (a run that holds the end
    of ``keep`` and more words is cut where ``keep`` ends, its formatting kept on both sides); the new
    words take the formatting of the first run of words after ``keep``, or the first run's when there is
    none. ``drop_keep``: a copy of a labelled paragraph, written without its label.
    """
    open_end = p_xml.index(">") + 1
    p_pr = first(p_xml, "w:pPr")
    runs = _run_texts(p_xml)
    kept, r_pr = _keep_runs(p_xml, runs, keep, drop_keep)
    sep = " " if keep and words and not keep.endswith(" ") else ""
    return p_xml[:open_end] + p_pr + kept + _text_run(r_pr, sep + words if keep else words) + "</w:p>"


def _keep_runs(p_xml: str, runs: list[tuple[Span, str]], keep: str, drop_keep: str) -> tuple[str, str]:
    """(the runs that hold ``keep``, the formatting the new words take)."""
    texted = [(r, t) for r, t in runs if t]
    if not keep:
        skip = len(drop_keep)
        for r, t in texted:
            if skip < len(t):
                return "", first(p_xml[r.start : r.end], "w:rPr")
            skip -= len(t)
        return "", first(p_xml[texted[0][0].start : texted[0][0].end], "w:rPr") if texted else ""
    kept, held = [], 0
    for r, t in texted:
        run = p_xml[r.start : r.end]
        if held + len(t) <= len(keep):
            kept.append(run)
            held += len(t)
            if held == len(keep):
                return "".join(kept), _after_rpr(p_xml, texted, r, run)
            continue
        cut = len(keep) - held
        if len(TEXT_RUN.findall(run)) != 1:
            raise ApplyError("label_shares_run", "the label ends inside a run of several text pieces")
        kept.append(_cut_run(run, t[:cut]))
        return "".join(kept), first(run, "w:rPr")
    raise ApplyError("label_shares_run", "the paragraph's words do not open with its label")


def _after_rpr(p_xml: str, texted: list[tuple[Span, str]], last: Span, last_run: str) -> str:
    later = [r for r, _ in texted if r.start > last.start]
    return first(p_xml[later[0].start : later[0].end], "w:rPr") if later else first(last_run, "w:rPr")


def _cut_run(run: str, words: str) -> str:
    """A run holding only ``words``, its formatting kept."""
    return f'<w:r>{first(run, "w:rPr")}<w:t xml:space="preserve">{html.escape(words, quote=False)}</w:t></w:r>'


# -- appending an item -------------------------------------------------------------------------------


def _append(xml: str, change: Change) -> str:
    doc = units_mod.read_document_xml(xml)
    items = doc.items()
    old = items[-1].number if items else None
    if old is None or not old.isdigit():
        raise ApplyError("not_last_plus_one", "the document has no plainly numbered last item to follow")
    last = items[-1]
    number = str(int(old) + 1)
    if change.target != f"item:{number}":
        raise ApplyError("not_last_plus_one", f"the next item is item:{number}, not {change.target}")
    given = dict(change.parts or {})
    wanted = writable_parts(doc, last.id)
    if set(wanted) != set(given):
        raise ApplyError("parts_missing", f"a new item takes text for exactly {wanted}, given {sorted(given)}")
    region = doc.region(last.id)
    clone = _renumber(xml[region.start : region.end], doc.labels(last.id), region.start, old, number)
    xml = xml[: region.end] + _PARA_IDS.sub("", clone) + xml[region.end :]
    again = units_mod.read_document_xml(xml)
    return _write(again, [Change(f"item:{number}", part, "replace", given[part]) for part in wanted])


def writable_parts(doc: Units, unit_id: str) -> list[str]:
    """The parts of an item that hold paragraphs of their own: its request, objections and answer as it
    has them, or its whole when it has none of those. What an appended item takes text for."""
    own = [p for p in ("request", "objections", "answer") if doc.pieces(unit_id, p)]
    return own or ["whole"]


def _renumber(region: str, labels: list[Span], offset: int, old: str, new: str) -> str:
    """The item's heading paragraphs with their number ``old`` made ``new``, in the run that holds it."""
    for label in sorted(labels, key=lambda s: s.start, reverse=True):
        a, b = label.start - offset, label.end - offset
        region = region[:a] + _renumber_paragraph(region[a:b], old, new) + region[b:]
    return region


def _renumber_paragraph(p_xml: str, old: str, new: str) -> str:
    pieces = list(TEXT_RUN.finditer(p_xml))
    joined, starts = "", []
    for m in pieces:
        starts.append(len(joined))
        joined += html.unescape(m.group(1) or "")
    found = _NUMBER.search(joined)
    if found is None or found.group(1) != old:
        raise ApplyError("not_last_plus_one", "the last item's heading does not carry its number")
    at = max(i for i, s in enumerate(starts) if s <= found.start(1))
    m = pieces[at]
    inner = html.unescape(m.group(1) or "")
    local = found.start(1) - starts[at]
    if local + len(old) > len(inner):
        raise ApplyError("label_shares_run", "the last item's number is split across runs")
    text = html.escape(inner[:local] + new + inner[local + len(old) :], quote=False)
    tag = p_xml[m.start() : m.start(1)]
    return p_xml[: m.start()] + tag + text + p_xml[m.end(1) :]
