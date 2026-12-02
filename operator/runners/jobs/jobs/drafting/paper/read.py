"""Blocks to a ``Paper``, or ``Unread`` (design.md section 2).

The reader tries its generic detectors (``detect.TITLE`` x ``detect.ITEMS``)
and keeps the first pair that reads the document with every invariant
holding; a profile may pin either. The invariants are the fail-closed test:

* every body block is assigned to exactly one region;
* items are numbered with no gap and no repeat, from 1 (a later set, by its
  "SET NO." line, may start where the last set ended);
* a response heading under an item names that item's number;
* every count the declaration states equals the item count;
* every declaration list names only numbers the set has.

``unfinished`` names a paper that must never be carried or re-filed: one
holding a tracked change not yet accepted or rejected (``tracked_changes``:
its words are neither the change nor the text before it) or an unfilled
``{{...}}`` template field (``unfilled_placeholder``; the markers a delivered
draft carries on purpose, ``outcome.DRAFT_MARKER_WORDS``, are not one). Every
caller that carries or re-files a paper asks it; ``read`` does not, so a reader
of regions only still finds them. Comments alone change no words and read as
the paper without them. A paper whose title names a set or a response, with no
response heading and no item any detector finds, is ``not_a_set`` (an
attorney's note or summary about the paper), told apart from a set the reader
failed on.

When no pair holds, the Unread returned is the one from the pair that got
furthest (items found, then regions assigned, then numbering, then the
declaration), since that is the one that names the paper's real problem.

With a ``profile.StyleProfile`` the reader reads with each of the profile's
detector pairs, keeps one reading by a fixed rule (the first, in the
profile's order, whose type agrees with its items), and holds that reading to
the firm's templates (``profile.check``): a departure is
``Unread(region, block, "profile: ...")``. When only an unpinned detector can
read the paper, the Unread names the pin ("profile: title detector caps not
among [bold]"). With no profile the reader behaves exactly as without one. A
plain dict still pins a detector by name (``{"items": "label"}``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .. import outcome
from . import decl, detect, terms, vocab
from .model import Block, Declaration, Item, Paper, Region, Unread
from .profile import StyleProfile, check as check_profile

#: How far a read got: an Unread from a later stage names the real problem.
_FOUND, _ASSIGNED, _NUMBERED, _DECLARED = 1, 2, 3, 4
#: A response block that objects: "Responding Party objects ..." or one opening "Objection(s)".
_OBJECTS = re.compile(r"(?i)\bobjects?\b|^\W*objections?\b")
_CITE = re.compile(r"(?i)\b(?:bates|exhibit|ex\.)\s*(?:no\.?\s*)?[\w-]*\d")
#: A template field never filled in ("{{client_name}}"): the paper is not finished.
#: The markers a delivered draft carries on purpose (``outcome.DRAFT_MARKER_WORDS``:
#: the lane's ATTORNEY, NOT IN RECORD and CLIENT, the renderer's FILL) are not this.
_MARKER_ALT = "|".join(w.replace(" ", r"\s+") for w in outcome.DRAFT_MARKER_WORDS)
_PLACEHOLDER = re.compile(rf"\{{\{{(?!\s*(?:{_MARKER_ALT})\s*[:}}])[^{{}}]*\}}\}}", re.IGNORECASE)
#: A title about a set or a response to one ("Responses to Requests, Set Two").
_RESPONSE_SET = re.compile(r"(?i)\bRESPONSES?\s+TO\b.*\bSET\b")
_short_marked = detect.TITLE["any"]


@dataclass
class _Failed(Exception):
    stage: int
    unread: Unread


def unfinished(blocks: list[Block]) -> Unread | None:
    """Why this paper is not one to carry or re-file, whatever its layout: a
    tracked change not yet accepted or rejected (``tracked_changes``), or a
    template field never filled in (``unfilled_placeholder``); else None.

    Kept out of ``read``: a reader of regions only (the finisher's protected
    regions) must still find the caption and the service on such a paper, so
    each caller that carries or re-files a paper asks this first."""
    revised = [b for b in blocks if b.revised]
    if revised:
        why = f"tracked_changes: {len(revised)} block(s) carry tracked changes not yet accepted or rejected"
        return Unread("revisions", revised[0].id, why)
    unfilled = [b for b in blocks if _PLACEHOLDER.search(b.text)]
    if unfilled:
        why = f"unfilled_placeholder: {len(unfilled)} block(s) hold a {{{{...}}}} placeholder never filled in"
        return Unread("placeholder", unfilled[0].id, why)
    return None


def read(blocks: list[Block], profile: StyleProfile | dict[str, str] | None = None) -> Paper | Unread:
    """The paper these blocks are, or why they could not be read. It does not
    ask ``unfinished``: a caller that carries or re-files the paper does."""
    if isinstance(profile, StyleProfile):
        return _read_profiled(blocks, profile)
    pins = profile or {}
    title_names = [pins["title"]] if "title" in pins else _by_titles_found(blocks)
    item_names = [pins["items"]] if "items" in pins else list(detect.ITEMS)
    best: _Failed | None = None
    for t in title_names:
        for it in item_names:
            try:
                return _read_with(blocks, t, it)
            except _Failed as f:
                if best is None or f.stage > best.stage:
                    best = f
    if best is not None and best.stage == _FOUND:
        alone = _index_alone(blocks)
        if alone is not None:
            return alone
        return _not_a_set(blocks) or best.unread
    return best.unread if best else Unread("items", None, "no detector to try")


def _not_a_set(blocks: list[Block]) -> Unread | None:
    """No detector found a single item, yet a title names a set or a response
    to one: an attorney's note or summary about the paper, not the paper. Its
    own Unread so a caller can tell it from a set the reader failed on. This
    only names a failure; it never makes a paper read."""
    if any(detect.heads(name, blocks, -1) for name in detect.ITEMS):
        return None  # a paper with labels a pin excluded is a set read wrongly, not a note
    if any(vocab.ANY_RESPONSE.match(b.text) for b in blocks):
        return None  # response headings: a response the detectors failed on, not a note
    title = next((b for b in blocks if _short_marked(b) and (_names_type(b) or _RESPONSE_SET.search(b.text))), None)
    if title is None:
        return None
    return Unread("items", title.id, "not_a_set: a title names a set or response but no paragraph is an item label")


def _agrees(paper: Paper) -> bool:
    """The type the title gave agrees with the items: a response has response
    headings under its items, a set has none."""
    return paper.type.startswith("responses_to_") == any(it.response_head for it in paper.items)


def _read_profiled(blocks: list[Block], prof: StyleProfile) -> Paper | Unread:
    """Read with only the profile's detectors, then hold the paper to the
    profile. Every pinned pair is read, and the reading kept is chosen by a
    fixed rule that no edit to the body's wording can flip: the first whose
    type agrees with its items, in the profile's detector order, else the
    first. Its style departures are reported; another pair is never tried
    because this one departed."""
    titles = prof.detectors.get("title") or _by_titles_found(blocks)
    items = prof.detectors.get("items") or list(detect.ITEMS)
    readings: list[Paper] = []
    best: _Failed | None = None
    for t in titles:
        for it in items:
            try:
                readings.append(_read_with(blocks, t, it))
            except _Failed as f:
                if best is None or f.stage > best.stage:
                    best = f
    if readings:
        chosen = next((p for p in readings if _agrees(p)), readings[0])
        return check_profile(prof, chosen) or chosen
    return _unread_pinned(blocks, prof, best)


def _unread_pinned(blocks: list[Block], prof: StyleProfile, best: _Failed | None) -> Paper | Unread:
    """No pinned pair read the paper. When an unpinned detector does, the pin
    is the reason, and the Unread says so rather than citing a later region."""
    plain = read(blocks)
    if isinstance(plain, Paper):
        if plain.type == "index_of_exhibits":
            return check_profile(prof, plain) or plain
        for kind in ("title", "items"):
            pinned = prof.detectors.get(kind) or []
            got = plain.detectors.get(kind)
            if pinned and got not in pinned:
                return Unread(kind, None, f"profile: {kind} detector {got} not among [{', '.join(pinned)}]")
    elif plain.why.startswith("not_a_set:"):
        return plain
    return best.unread if best else Unread("items", None, "no detector to try")


def _index_alone(blocks: list[Block]) -> Paper | None:
    """An index of exhibits filed as its own document: no items, an index
    title (bold or not); what precedes the title is its caption. A paper with
    a response heading anywhere answers numbered requests the detectors could
    not find: it is never read as an index alone."""
    at = next((i for i, b in enumerate(blocks) if detect.plain_title(b) == "index"), None)
    if at is None or any(vocab.ANY_RESPONSE.match(b.text) for b in blocks):
        return None
    empty = {name: Region(name) for name in ("title", "ident", "front", "definitions", "instructions")}
    return Paper(
        type="index_of_exhibits",
        caption=Region("caption", [b.id for b in blocks[:at]]),
        title=empty["title"],
        ident=empty["ident"],
        front=empty["front"],
        definitions_region=empty["definitions"],
        definitions=[],
        instructions=empty["instructions"],
        items=[],
        closing=Region("closing"),
        declaration=None,
        verification=Region("verification"),
        index=Region("index", [b.id for b in blocks[at:]]),
        service=Region("service"),
        notes=Region("notes"),
        blocks=blocks,
        detectors={"title": "plain", "items": "none"},
    )


def _by_titles_found(blocks: list[Block]) -> list[str]:
    """Title detectors, the one that marks the most known titles first (a
    detector that misses a title breaks no invariant, so it must not win by
    order); on a tie the narrower detector, in ``detect.TITLE`` order."""
    names = list(detect.TITLE)
    return sorted(names, key=lambda n: -len(detect.titles(n, blocks)))


def _fail(stage: int, region: str, block: Block | None, why: str) -> _Failed:
    return _Failed(stage, Unread(region, None if block is None else block.id, why))


def _read_with(blocks: list[Block], title_det: str, item_det: str) -> Paper:
    titles = detect.titles(title_det, blocks)
    titles.update({i: "notes" for i, b in enumerate(blocks) if detect.notes_title(b)})
    front_titles = [i for i, r in titles.items() if r in vocab.FRONT]
    found = detect.heads(item_det, blocks, max(front_titles, default=-1))
    if not found:
        raise _fail(_FOUND, "items", None, f"no items found by the {item_det} detector")
    first = found[0].index
    attach = sorted(i for i, r in titles.items() if r in vocab.ATTACHMENTS and i > first)
    zone_end = attach[0] if attach else len(blocks)
    found = [h for h in found if h.index < zone_end]
    caption, title, ident, header_end = _header(blocks, first, titles)
    fronts = _front(blocks, header_end + 1, first, titles)
    close_at = _closing_start(blocks, found[-1].index + 1, zone_end)
    closing = _closing(blocks, close_at, zone_end)
    items = [_item(blocks, h, (found[k + 1].index if k + 1 < len(found) else close_at)) for k, h in enumerate(found)]
    atts = _attachments(blocks, attach, titles)
    defs_blocks = [blocks[i] for i in _ids_to_idx(blocks, fronts["definitions"].ids)]
    definitions, _ = terms.read([b for b in defs_blocks if b.id not in _title_ids(blocks, titles)])
    declaration = decl.read(atts["declaration"]) if atts["declaration"] else None
    paper = Paper(
        type=_type(blocks, title, items),
        caption=caption,
        title=title,
        ident=ident,
        front=fronts["front"],
        definitions_region=fronts["definitions"],
        definitions=definitions,
        instructions=fronts["instructions"],
        items=items,
        closing=closing,
        declaration=declaration,
        verification=Region("verification", [b.id for b in atts["verification"]]),
        index=Region("index", [b.id for b in atts["index"]]),
        service=Region("service", [b.id for b in atts["service"]]),
        notes=Region("notes", [b.id for b in atts["notes"]]),
        blocks=blocks,
        detectors={"title": title_det, "items": item_det},
    )
    _check(paper, blocks, ident)
    return paper


def _title_ids(blocks: list[Block], titles: dict[int, str]) -> set[str]:
    return {blocks[i].id for i in titles}


def _ids_to_idx(blocks: list[Block], ids: list[str]) -> list[int]:
    want = set(ids)
    return [i for i, b in enumerate(blocks) if b.id in want]


def _names_type(b: Block) -> bool:
    t = vocab.norm(b.text)
    return any(w in t for _, words in vocab.TYPES for w in words)


def _is_type_title(b: Block) -> bool:
    return _names_type(b) and (b.caps or b.bold or b.heading > 0)


def _header(blocks: list[Block], first: int, titles: dict[int, str]) -> tuple[Region, Region, Region, int]:
    """Caption, title, identification, and the last header index: the header
    runs to the last identification line, or the title when there is none,
    before the first front title or item."""
    stop = min([i for i, r in titles.items() if r in vocab.FRONT and i < first] + [first])
    title_at = next((i for i in range(stop) if _is_type_title(blocks[i]) and not blocks[i].in_table), None)
    if title_at is None:  # the title written in a caption table cell
        title_at = next((i for i in range(stop) if blocks[i].in_table and _names_type(blocks[i])), None)
    ident_at = [i for i in range(stop) if vocab.IDENT.match(blocks[i].text)]
    end = max(ident_at + ([title_at] if title_at is not None else []), default=-1)
    caption, title, ident = Region("caption"), Region("title"), Region("ident")
    for i in range(end + 1):
        reg = ident if i in ident_at else title if i == title_at else caption
        reg.ids.append(blocks[i].id)
    return caption, title, ident, end


def _front(blocks: list[Block], start: int, stop: int, titles: dict[int, str]) -> dict[str, Region]:
    """The front between the header and the first item, split at its titles;
    untitled text goes to the general front."""
    regions = {name: Region(name) for name in vocab.FRONT}
    current = "front"
    for i in range(start, stop):
        r = titles.get(i)
        if r in vocab.FRONT:
            current = r
        regions[current].ids.append(blocks[i].id)
    return regions


def _closing_start(blocks: list[Block], start: int, stop: int) -> int:
    for i in range(start, stop):
        b = blocks[i]
        if b.in_table or b.in_textbox or vocab.CLOSING.match(b.text):
            return i
    return stop


def _closing(blocks: list[Block], start: int, stop: int) -> Region:
    reg = Region("closing")
    for i in range(start, stop):
        b = blocks[i]
        if not (
            b.in_table or b.in_textbox or vocab.CLOSING.match(b.text) or len(b.text.split()) <= vocab.CLOSING_MAX_WORDS
        ):
            raise _fail(_ASSIGNED, "closing", b, "a block after the signature belongs to no region")
        reg.ids.append(b.id)
    return reg


def _attachments(blocks: list[Block], starts: list[int], titles: dict[int, str]) -> dict[str, list[Block]]:
    out: dict[str, list[Block]] = {name: [] for name in vocab.ATTACHMENTS}
    for k, s in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(blocks)
        out[titles[s]] += blocks[s:end]
    return out


def _item(blocks: list[Block], head: detect.Head, end: int) -> Item:
    own = blocks[head.index : end]
    it = Item(number=head.number, label=head.label, ids=[b.id for b in own], sub=head.sub)
    pattern = vocab.RESPONSE if head.sub is None else vocab.DOTTED_RESPONSE
    resp = next((k for k, b in enumerate(own) if pattern.match(b.text)), None)
    if resp is None:
        it.request = list(it.ids)
        return it
    m = pattern.match(own[resp].text)
    assert m is not None
    named = str(int(m.group(2))) if head.sub is None else f"{int(m.group(2))}.{int(m.group(3))}"
    if named != it.key:
        raise _fail(_NUMBERED, "items", own[resp], f"response heading No. {named} under item {it.key}")
    it.request = [b.id for b in own[:resp]]
    it.response_head = own[resp].id
    rest = own[resp + 1 :]
    k = 0
    while k < len(rest) and _OBJECTS.search(rest[k].text):
        k += 1
    it.objections = [b.id for b in rest[:k]]
    it.answer = [b.id for b in rest[k:]]
    it.cites = [b.id for b in rest[k:] if _CITE.search(b.text)]
    return it


def _title_text(blocks: list[Block], title: Region) -> str:
    return vocab.norm(" ".join(b.text for b in blocks if b.id in set(title.ids)))


def _type(blocks: list[Block], title: Region, items: list[Item]) -> str:
    """The type the title names; a typed label ("REQUEST FOR ADMISSION NO.")
    naming another type is a type_conflict, never a guess. A generic label
    ("REQUEST NO.") takes the title's type."""
    text = _title_text(blocks, title)
    by_title = next((name for name, words in vocab.TYPES if any(w in text for w in words)), None)
    typed = [it for it in items if it.label in vocab.LABEL_TYPES and it.label not in vocab.GENERIC_LABELS]
    clash = next((it for it in typed if by_title and vocab.LABEL_TYPES[it.label] != by_title), None)
    if clash is not None:
        b = next(x for x in blocks if x.id == clash.ids[0])
        why = f"type_conflict: the title names {by_title}, item {clash.number} is labelled {clash.label}"
        raise _fail(_NUMBERED, "type", b, why)
    base = by_title or next((vocab.LABEL_TYPES[it.label] for it in typed), None)
    if base is None and any(it.sub is not None for it in items):
        base = "form_interrogatories"  # a dotted number is a form interrogatory's
    if base is None:
        base = next((vocab.LABEL_TYPES[it.label] for it in items if it.label in vocab.LABEL_TYPES), None)
    if base is None:  # neither the title nor a label names a type: never a read
        b = next((x for x in blocks if x.id in set(title.ids)), None) or next(
            x for x in blocks if x.id == items[0].ids[0]
        )
        raise _fail(_NUMBERED, "type", b, "type_unknown: neither the title nor any item label names a type")
    response = "RESPONSE" in text or any(it.response_head for it in items)
    return f"responses_to_{base}" if response else base


def _set_number(blocks: list[Block], ident: Region) -> int | None:
    for b in blocks:
        if b.id in set(ident.ids):
            n = vocab.set_number(b.text)
            if n is not None:
                return n
    return None


def _check(paper: Paper, blocks: list[Block], ident: Region) -> None:
    by_id = {b.id: b for b in blocks}
    seen: dict[str, str] = {}
    for bid, region in paper.assignment():
        if bid in seen:
            raise _fail(_ASSIGNED, region, by_id.get(bid), f"block in both {seen[bid]} and {region}")
        seen[bid] = region
    for b in blocks:
        if b.id not in seen:
            raise _fail(_ASSIGNED, "unassigned", b, "block belongs to no region")
    partial = bool(vocab.PARTIAL.search(_title_text(blocks, paper.title)))
    _check_numbers(paper, by_id, _set_number(blocks, ident), partial)
    if paper.declaration is not None:
        _check_declaration(paper.declaration, paper.items, by_id)


def _check_numbers(paper: Paper, by_id: dict[str, Block], set_no: int | None, partial: bool) -> None:
    """Items 1..n with no gap; a later set may start past 1; an amended or
    supplemental paper answers only the challenged items, so its numbers need
    only rise. A repeat or a fall is never read."""
    nums = [it.number for it in paper.items]
    start = nums[0]
    if any(it.sub is not None for it in paper.items):
        _check_dotted(paper, by_id)
        return
    if partial:
        for prev, it in zip(paper.items, paper.items[1:], strict=False):
            if it.number <= prev.number:
                why = f"item {it.number} follows item {prev.number}: a repeat or a fall"
                raise _fail(_NUMBERED, "items", by_id[it.ids[0]], why)
        return
    if start != 1 and (set_no is None or set_no <= 1):
        raise _fail(_NUMBERED, "items", by_id[paper.items[0].ids[0]], f"the first item is numbered {start}, not 1")
    for prev, it in zip(paper.items, paper.items[1:], strict=False):
        if it.number != prev.number + 1:
            why = "a repeat" if it.number <= prev.number else "a gap"
            raise _fail(_NUMBERED, "items", by_id[it.ids[0]], f"item {it.number} follows item {prev.number}: {why}")


def _check_dotted(paper: Paper, by_id: dict[str, Block]) -> None:
    """A form interrogatory paper answers only the form numbers served, so its
    numbers may skip; they rise by (section, subpart). A repeat or a fall is
    never read."""
    for prev, it in zip(paper.items, paper.items[1:], strict=False):
        if (it.number, it.sub or 0) <= (prev.number, prev.sub or 0):
            why = f"item {it.key} follows item {prev.key}: a repeat or a fall"
            raise _fail(_NUMBERED, "items", by_id[it.ids[0]], why)


def _check_declaration(d: Declaration, items: list[Item], by_id: dict[str, Block]) -> None:
    n = len(items)
    have = {it.number for it in items}
    for c in d.count_mentions:
        if c.value != n:
            raise _fail(_DECLARED, "declaration", by_id[c.id], f"the declaration states {c.value}; the set has {n}")
    for rl in d.reason_lists:
        extra = sorted(set(rl.numbers) - have)
        if extra:
            reason = f"({rl.reason})" if rl.reason else "the whole-set"
            raise _fail(_DECLARED, "declaration", by_id[rl.id], f"{reason} list names {extra}, not in the set")
