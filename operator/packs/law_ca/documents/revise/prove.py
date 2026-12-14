"""Proof that a revised Word file differs from the delivered one only by the admitted changes.

``prove`` reads both files itself, never trusting what apply.py did, and refuses (``Unproven``) unless:

- every part of the package other than ``word/document.xml`` is byte for byte the same (styles, numbering,
  settings, headers, footers, the relationships);
- every byte of ``word/document.xml`` outside the changed parts' paragraphs is the same (the caption, the
  untouched items and sections, the signature table, the section properties: line numbering, spacing);
- inside a changed part, every paragraph's properties and every run's formatting is one the part already
  had, and any table between its paragraphs is unchanged;
- the revised file's units are the delivered file's, in order, with the same ids, kinds, numbers and
  labels, and the same text in every part no change names; plus, for an appended item, that one item, last;
  less, for a removed paragraph, that one paragraph, which held nothing but words (a later paragraph's number
  moves up by one, as it moves when a change adds lines above it).

A change to an item's objections or answer changes its whole; a change to its whole changes both.
"""

from __future__ import annotations

import difflib
import re
from collections import Counter
from collections.abc import Sequence

from packs.law_ca.documents.revise import runs
from packs.law_ca.documents.revise import units as units_mod
from packs.law_ca.documents.revise.apply import Change
from packs.law_ca.documents.revise.units import Unit, Units
from packs.law_ca.wordxml import (
    DOCUMENT,
    Span,
    WordError,
    first,
    outside_unchanged,
    parts_of,
    runs_text,
    spans,
    text_of,
)

_RPR = re.compile(r"<w:rPr>.*?</w:rPr>|<w:rPr/>", re.S)


class Unproven(ValueError):
    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code, self.why = code, why


def prove(before: bytes, after: bytes, changes: Sequence[Change]) -> None:
    try:
        was, now = parts_of(before), parts_of(after)
    except WordError as exc:
        raise Unproven("unreadable", str(exc)) from exc
    _same_parts(was, now)
    ub = units_mod.read_document_xml(was[DOCUMENT].decode("utf-8"))
    ua = units_mod.read_document_xml(now[DOCUMENT].decode("utf-8"))
    appended = _appended(ub, changes)
    changed = _changed(changes)
    removed = {c.target for c in changes if c.kind == "remove_unit"}
    now_of = _same_units(ub, ua, changed, appended, removed)
    pairs = _regions(ub, ua, changes, appended, now_of)
    by_region = {}  # each changed region before -> its change, as _regions finds the region
    for c in changes:
        if c.kind not in ("append_item", "remove_unit"):
            emptied = c.part in ("objections", "answer", "request") and not ua.pieces(now_of[c.target].id, c.part)
            by_region[_region(ub, c.target, "whole" if emptied else c.part)] = c
    if not outside_unchanged(ub.xml, ua.xml, [(b, a) for b, a, _ in pairs]):
        raise Unproven("outside_changed", "the document changed outside the paragraphs the changes name")
    for b, a, model in pairs:
        if a.start == a.end and model is None:  # a removed paragraph: nothing of it stays to format
            _removable(ub.xml[b.start : b.end], ua.xml)
            continue
        _same_formatting(ub.xml, ua.xml, model or b, a)
        if model is None:
            c = by_region[b]
            own = _by_plan(ub, ua, c, now_of[c.target].id)
            _nothing_lost(ub.xml[b.start : b.end], ua.xml[a.start : a.end], own)


def _piece_words(xml: str, piece: units_mod.Piece) -> str:
    words = runs_text(xml[piece.span.start : piece.span.end])
    return words[len(piece.keep) :].strip() if piece.keep else words


def _by_plan(ub: Units, ua: Units, c: Change, now_id: str) -> list[tuple[str, str]]:
    """The changed part, paragraph by paragraph, against its plan (the change's, or read from the delivered
    part as apply.py reads it): each written paragraph is the one the plan names, its words the plan's, its
    properties byte for byte those of its own delivered paragraph (an added one, of the one it follows); the
    delivered paragraphs no step names, and only those, are gone. Returns (delivered, written) paragraph pairs
    for the formatting of their words."""
    from packs.law_ca.documents.revise import apply as apply_mod

    try:
        plan = c.plan or apply_mod.plan_of(ub, c)
    except apply_mod.ApplyError as exc:
        raise Unproven("paragraphs_unclear", exc.why) from exc
    olds, news = ub.pieces(c.target, c.part), ua.pieces(now_id, c.part)
    if len(news) != len(plan):
        raise Unproven("paragraphs_changed", f"{c.target} has {len(news)} paragraphs, and its plan {len(plan)}")
    pairs = []
    for (kind, i, words), new in zip(plan, news):
        old = olds[max(i, 0)]
        was_xml, now_xml = ub.xml[old.span.start : old.span.end], ua.xml[new.span.start : new.span.end]
        if first(now_xml, "w:pPr") != first(was_xml, "w:pPr"):
            raise Unproven("formatting_changed", f"a paragraph of {c.target} is not in its own properties")
        if _piece_words(ua.xml, new) != words:
            raise Unproven("unasked_change", f"a paragraph of {c.target} does not say what its plan says")
        if kind != "add":
            pairs.append((was_xml, now_xml))
    return pairs


#: What a removed paragraph may hold beside its words: its bookmarks, tabs and breaks. Anything else (a footnote
#: reference, a comment, a tracked change, a field, a link, a picture) would leave something dangling or lost.
_REMOVABLE = frozenset(("bookmarkStart", "bookmarkEnd", "tab", "br"))


_BOOKMARK = re.compile(r'<w:bookmarkStart\b[^>]*\bw:name="([^"]+)"')


def _removable(xml: str, after: str) -> None:
    """A removed paragraph holds only words, bookmarks, tabs and breaks, and no bookmark of it that anything
    left in the document names (a cross-reference to a numbered paragraph, a page reference)."""
    held = sorted(set(_KEPT.findall(xml)) - _REMOVABLE)
    if held:
        raise Unproven("content_lost", f"a removed paragraph held {', '.join(held)}")
    named = [n for n in _BOOKMARK.findall(xml) if re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", after)]
    if named:
        raise Unproven(
            "content_lost", f"a removed paragraph held the bookmark {named[0]}, which the document refers to"
        )


#: What a changed part may never lose: what is not words (review 2026-12-07: a rewrite flattened italics
#: away, left a footnote's reference out, accepted a tracked insertion, and this proof did not notice).
_KEPT = re.compile(
    r"<w:(footnoteReference|endnoteReference|ins|del|moveFrom|moveTo|hyperlink|fldSimple|fldChar|instrText"
    r"|bookmarkStart|bookmarkEnd|commentRangeStart|commentRangeEnd|commentReference|sdt|drawing|object|pict"
    r"|tab|br)\b"
)


def _nothing_lost(was: str, now: str, own: list[tuple[str, str]] | None = None) -> None:
    """Every element of ``was`` that is not plain words is still in ``now``, as many times; and each changed
    paragraph kept its words' formatting (``_paragraph_kept``). Paragraphs are paired by their words (a
    withdrawn objection removes one, a multi-line answer adds some), and only a pair is compared."""
    before, after = Counter(_KEPT.findall(was)), Counter(_KEPT.findall(now))
    lost = sorted(k for k, n in before.items() if after[k] < n)
    if lost:
        raise Unproven("content_lost", f"a changed part lost {', '.join(lost)} it had")
    for old, new in own if own is not None else _paired(was, now):
        if old != new:
            _paragraph_kept(old, new)


def _paired(was: str, now: str) -> list[tuple[str, str]]:
    """The paragraphs of ``was`` and ``now`` that are one paragraph before and after: the same words, or one
    of a run of changed paragraphs as many before as after, in order."""
    olds = [was[p.start : p.end] for p in spans(was, "w:p")]
    news = [now[p.start : p.end] for p in spans(now, "w:p")]
    matcher = difflib.SequenceMatcher(None, [text_of(p) for p in olds], [text_of(p) for p in news], autojunk=False)
    out = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
            out += list(zip(olds[i1:i2], news[j1:j2]))
    return out


def _paragraph_kept(old: str, new: str) -> None:
    """One changed paragraph against what it was (runs.py's reading): its elements that are not plain words
    the same, in the same order, each after the same character it followed; every unchanged word in the
    formatting it had; every replacing word in the formatting of the words it replaced; and an insertion in
    the formatting runs.py gives it (``_inserted_format``)."""
    try:
        was_words, was_fmt = runs.formats(old)
        now_words, now_fmt = runs.formats(new)
        was_marks, now_marks = runs.anchors(old), runs.anchors(new)
    except runs.Locked as exc:
        raise Unproven("content_lost", f"a changed paragraph: {exc}") from exc
    codes = runs.opcodes(was_words, now_words)
    if [b for b, _, _ in was_marks] != [b for b, _, _ in now_marks] or any(
        _moved(codes, at, now_at, (len(was_words), len(now_words)), tag)
        for (_, at, tag), (_, now_at, _) in zip(was_marks, now_marks)
    ):
        raise Unproven("content_lost", "a changed paragraph's footnotes, fields, links or marks moved or went")
    for tag, i1, i2, j1, j2 in codes:
        if tag == "equal":
            ok = was_fmt[i1:i2] == now_fmt[j1:j2]
        elif tag == "replace":
            ok = set(now_fmt[j1:j2]) <= set(was_fmt[i1:i2])
        elif tag == "insert":
            ok = set(now_fmt[j1:j2]) == {_inserted_format(was_fmt, i1, now_words[j1:j2])}
        else:
            ok = True  # a deletion leaves nothing to format
        if not ok:
            raise Unproven("formatting_changed", "a changed paragraph's words are not in the formatting they had")


def _moved(codes: list[tuple[str, int, int, int, int]], at: int, now_at: int, lens: tuple[int, int], tag: str) -> bool:
    """Whether a mark ``at`` characters in (now ``now_at``) left the character it belongs to: the character
    after it for a range's start, the one before it for every other mark. That character must be unchanged
    and stand right beside the mark now; a mark at the paragraph's edge stays at that edge. A comment's
    marks may instead stand exactly at the edges of a change made wholly inside the commented words."""
    start = runs.is_start(tag)
    near = at if start else at - 1
    if near < 0:
        return now_at != 0
    if near >= lens[0]:
        return now_at != lens[1]
    for code, i1, i2, j1, j2 in codes:
        if i1 <= near < i2:
            if code != "equal" and runs.is_comment(tag):
                return not ((start and at == i1 and now_at == j1) or (not start and at == i2 and now_at == j2))
            return code != "equal" or now_at != j1 + at - i1
    return True


def _inserted_format(fmt: list[str | None], at: int, words: str) -> str | None:
    """The formatting inserted words take: a prefix of the next word (ending in a space) at a boundary of two
    formattings takes the following word's; any other insertion the preceding word's (the following word's at
    the start, or after something that is not plain words)."""
    before = fmt[at - 1] if at > 0 else None
    after = fmt[at] if at < len(fmt) else None
    if words[-1:].isspace() and after is not None and before != after:
        return after
    return before if before is not None else after


def _same_parts(was: dict[str, bytes], now: dict[str, bytes]) -> None:
    if set(was) != set(now):
        raise Unproven("part_changed", f"the package's parts differ: {sorted(set(was) ^ set(now))}")
    for name, data in was.items():
        if name != DOCUMENT and now[name] != data:
            raise Unproven("part_changed", f"{name} changed")


def _changed(changes: Sequence[Change]) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for c in changes:
        out.add((c.target, c.part))
        if c.part in ("objections", "answer", "request"):
            out.add((c.target, "whole"))
        if c.part == "whole":
            out.update({(c.target, "objections"), (c.target, "answer"), (c.target, "request")})
    return out


def _appended(ub: Units, changes: Sequence[Change]) -> str | None:
    adds = [c for c in changes if c.kind == "append_item"]
    if not adds:
        return None
    items = ub.items()
    if len(adds) > 1 or not items or not (items[-1].number or "").isdigit():
        raise Unproven("renumbered", "only one item is appended, after a plainly numbered last item")
    want = f"item:{int(items[-1].number or 0) + 1}"
    if adds[0].target != want:
        raise Unproven("renumbered", f"an appended item is {want}, not {adds[0].target}")
    return want


def _key(u: Unit) -> tuple[str, str, str | None]:
    """What must match unit for unit: a paragraph's number may move when a change adds lines above it."""
    return ("paragraph" if u.kind == "paragraph" else u.id, u.kind, u.number)


def _same_units(
    ub: Units,
    ua: Units,
    changed: set[tuple[str, str]],
    appended: str | None,
    removed: frozenset[str] | set[str] = frozenset(),
) -> dict[str, Unit]:
    """Each delivered unit's unit in the revised file, by the delivered id; or Unproven (module docstring)."""
    if any((u := ub.unit(r)) is None or u.kind != "paragraph" for r in removed):
        raise Unproven("units_changed", "only a paragraph is removed whole")
    after = list(ua.units)
    if appended is not None:
        at = [i for i, u in enumerate(after) if u.id == appended]
        last_item = max((i for i, u in enumerate(after) if u.kind == "item"), default=-1)
        if len(at) != 1 or at[0] != last_item:
            raise Unproven("renumbered", f"{appended} is not the one new item at the end of the items")
        del after[at[0]]
    kept = [u for u in ub.units if u.id not in removed]
    if [_key(u) for u in kept] != [_key(u) for u in after]:
        raise Unproven("units_changed", "the document's items, sections or paragraphs are not the ones it had")
    for b, a in zip(kept, after, strict=True):
        if b.label != a.label and (b.id, "heading") not in changed:
            raise Unproven("units_changed", f"{b.id}'s heading changed")
        if set(b.parts) != set(a.parts):
            raise Unproven("units_changed", f"{b.id}'s parts changed")
        for part, text in b.parts.items():
            if a.parts[part] != text and (b.id, part) not in changed:
                raise Unproven("unasked_change", f"{b.id}'s {part} changed and no change names it")
    return {b.id: a for b, a in zip(kept, after, strict=True)}


def _region(doc: Units, unit_id: str, part: str) -> Span:
    found = doc.pieces(unit_id, part)
    if not found:
        raise Unproven("units_changed", f"{unit_id} has no {part}")
    return Span(found[0].span.start, found[-1].span.end)


def _where_removed(ub: Units, ua: Units, unit_id: str, now_of: dict[str, Unit]) -> Span:
    """Where a removed paragraph stood in the revised file: an empty span, as far before the next kept unit
    (or after the one before it) as the paragraph's end was before it in the delivered file."""
    was = ub.region(unit_id)
    order = [u.id for u in ub.units]
    at = order.index(unit_id)
    nxt = next((i for i in order[at + 1 :] if i in now_of), None)
    if nxt is not None:
        x = ua.region(now_of[nxt].id).start - (ub.region(nxt).start - was.end)
        return Span(x, x)
    prev = next((i for i in reversed(order[:at]) if i in now_of), None)
    if prev is None:
        raise Unproven("units_changed", "a removed paragraph was the document's only unit")
    x = ua.region(now_of[prev].id).end + (was.start - ub.region(prev).end)
    return Span(x, x)


def _regions(
    ub: Units, ua: Units, changes: Sequence[Change], appended: str | None, now_of: dict[str, Unit] | None = None
) -> list[tuple[Span, Span, Span | None]]:
    """(the changed region before, after, the region whose formatting the after one must keep), in order."""
    pairs: list[tuple[Span, Span, Span | None]] = []
    now_of = now_of or {u.id: u for u in ub.units if ua.unit(u.id) is not None}
    for c in changes:
        if c.kind == "append_item":
            continue
        if c.kind == "remove_unit":
            pairs.append((ub.region(c.target), _where_removed(ub, ua, c.target, now_of), None))
            continue
        part, now_id = c.part, now_of[c.target].id
        if part in ("objections", "answer", "request") and not ua.pieces(now_id, part):
            part = "whole"  # a part the change emptied (objections withdrawn): proven over the item's whole
        pairs.append((_region(ub, c.target, part), _region(ua, now_id, part), None))
    if appended is not None:
        last = ub.items()[-1]
        end = ub.region(last.id).end
        pairs.append((Span(end, end), ua.region(appended), ub.region(last.id)))
    pairs.sort(key=lambda p: p[0].start)
    for (a, _, _), (b, _, _) in zip(pairs, pairs[1:]):
        if b.start < a.end:
            raise Unproven("overlapping", "two changes name the same paragraphs")
    return pairs


def _same_formatting(before: str, after: str, model: Span, region: Span) -> None:
    was, now = before[model.start : model.end], after[region.start : region.end]
    p_prs = {first(was[p.start : p.end], "w:pPr") for p in spans(was, "w:p")}
    r_prs = set(_RPR.findall(was)) | {""}
    for p in spans(now, "w:p"):
        p_xml = now[p.start : p.end]
        if first(p_xml, "w:pPr") not in p_prs:
            raise Unproven("formatting_changed", "a changed paragraph's properties are not the ones it had")
        for r in spans(p_xml, "w:r"):
            if first(p_xml[r.start : r.end], "w:rPr") not in r_prs:
                raise Unproven("formatting_changed", "a changed run's formatting is not one the part had")
    if [was[t.start : t.end] for t in spans(was, "w:tbl")] != [now[t.start : t.end] for t in spans(now, "w:tbl")]:
        raise Unproven("outside_changed", "a table inside a changed part changed")
