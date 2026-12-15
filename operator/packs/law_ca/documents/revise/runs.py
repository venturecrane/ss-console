"""One paragraph's words changed inside its own runs, everything that is not plain words left where it was.

A paragraph is read as ATOMS in order. Each text element (``w:t``) of a run is a PLAIN atom: its words, in
its run's formatting. Everything else is LOCKED and never changes: a tab, a break, a footnote or endnote
reference, a field's code and the visible result between its separate and end marks (Word writes that result
again on update), a hyperlink, a smart tag, a content control, a drawing; bookmarks and comment ranges are
ANCHORS between two characters; spelling marks (``w:proofErr``) and Word's own page-break marks are dropped
where a change passes over them. A tracked change in the paragraph (``w:ins``, ``w:del``) holds.

The change is found word by word (difflib). Words that stay keep their text elements byte for byte. A replaced
span is written into the text element its first character was in, in that run's formatting. An insertion
goes into the text element it lands in; at a boundary between two runs of different formatting, an insertion
that ends in a space (a prefix of the next word) goes into the run after, any other into the run before; at
a locked element or an anchor exactly where it lands, an insertion that begins with a space goes after it
(a sentence added after a footnote reference leaves the reference on its own sentence), any other holds. A run
left with no words and nothing else is dropped. A change that would cross or contain a locked element or an
anchor holds (``Locked``): never a flattening, never an approximation.

``formats`` and ``anchors`` give prove.py its reading of a paragraph: the words with each character's run
formatting (None for a locked character), and each locked element and anchor with the characters before it.
"""

from __future__ import annotations

import difflib
import html
import re
from dataclasses import dataclass

from packs.law_ca.wordxml import first, runs_text, spans

_TAG = re.compile(r"<(w:[A-Za-z]+)\b")
_ANCHORS = ("w:bookmarkStart", "w:bookmarkEnd", "w:commentRangeStart", "w:commentRangeEnd", "w:permStart", "w:permEnd")
_DROPPABLE = ("w:proofErr", "w:lastRenderedPageBreak")
_TRACKED = ("w:ins", "w:del", "w:moveFrom", "w:moveTo")
#: Marks that open a range: each belongs to the character after it, every other mark to the one before it.
_STARTS = ("w:bookmarkStart", "w:commentRangeStart", "w:permStart")
_HIDDEN_NAME = re.compile(r'w:name="_')
_MARK_ID = re.compile(r'w:id="([^"]*)"')
_TOKEN = re.compile(r"\s+|\w+|[^\w\s]")
_FIELD = re.compile(r'w:fldCharType="(begin|separate|end)"')


class Locked(ValueError):
    """The change would cross something that is not plain words, or the paragraph holds a tracked change."""


@dataclass
class Atom:
    start: int
    end: int
    kind: str  # plain | locked | anchor | droppable | hidden
    text: str
    run: int  # the index of its top-level element (a run, a hyperlink, a bookmark ...)
    r_pr: str | None = None
    tag: str = ""


@dataclass
class Top:
    start: int
    end: int
    tag: str


def _end_of(xml: str, at: int, tag: str) -> int:
    gt = xml.index(">", at)
    if xml[gt - 1] == "/":
        return gt + 1
    return spans(xml, tag, at)[0].end


def _elements(xml: str, start: int, end: int) -> list[tuple[int, int, str]]:
    """The elements directly between ``start`` and ``end``, in order: (start, end, tag)."""
    out = []
    at = start
    while True:
        m = _TAG.search(xml, at, end)
        if m is None:
            return out
        stop = _end_of(xml, m.start(), m.group(1))
        out.append((m.start(), stop, m.group(1)))
        at = stop


def _body(p_xml: str) -> tuple[int, int]:
    start = p_xml.index(">") + 1
    p_pr = first(p_xml[start:], "w:pPr")
    if p_pr and p_xml[start:].lstrip().startswith(p_pr):
        start = p_xml.index(p_pr, start) + len(p_pr)
    return start, p_xml.rindex("</w:p>")


def _run_atoms(p_xml: str, top: Top, k: int, field: list[str]) -> list[Atom]:
    """A run's atoms; ``field`` the open fields' states, updated as the run's field marks pass."""
    inner_start = p_xml.index(">", top.start) + 1
    if p_xml[top.end - 2] == "/":  # <w:r/>
        return []
    inner_end = p_xml.rindex("</w:r>", top.start, top.end)
    r_pr = first(p_xml[inner_start:inner_end], "w:rPr")
    out = []
    for s, e, tag in _elements(p_xml, inner_start, inner_end):
        piece = p_xml[s:e]
        if tag == "w:rPr":
            continue
        if tag == "w:fldChar":
            mark = _FIELD.search(piece)
            state = mark.group(1) if mark else ""
            if state == "begin":
                field.append("code")
            elif state == "separate" and field:
                field[-1] = "result"
            elif state == "end" and field:
                field.pop()
            out.append(Atom(s, e, "locked", "", k))
        elif tag == "w:t":
            text = runs_text(piece)
            out.append(Atom(s, e, "locked" if field else "plain", text, k, r_pr))
        elif tag in _DROPPABLE:
            out.append(Atom(s, e, "droppable", "", k))
        else:  # a tab, a break, a footnote reference, a field code, a drawing: never moved
            out.append(Atom(s, e, "locked", runs_text(piece), k, tag=tag))
    return out


def atoms(p_xml: str) -> tuple[list[Top], list[Atom]]:
    """The paragraph's top-level elements and its atoms in order; Locked for a tracked change."""
    start, end = _body(p_xml)
    tops: list[Top] = []
    out: list[Atom] = []
    field: list[str] = []
    for s, e, tag in _elements(p_xml, start, end):
        if tag in _TRACKED:
            raise Locked("the paragraph holds a tracked change")
        k = len(tops)
        tops.append(Top(s, e, tag))
        if tag == "w:r":
            out += _run_atoms(p_xml, tops[-1], k, field)
        elif tag in _ANCHORS:
            out.append(Atom(s, e, "anchor", "", k, tag=tag))
        elif tag in _DROPPABLE:
            out.append(Atom(s, e, "droppable", "", k))
        else:
            out.append(Atom(s, e, "locked", runs_text(p_xml[s:e]), k))
    _hide(p_xml, out)
    _tie(p_xml, out)
    return tops, out


def _hide(p_xml: str, found: list[Atom]) -> None:
    """Word's own hidden bookmark (``_GoBack``, where someone last edited: a start named "_..." directly
    followed by its end) marks no text: a change may pass over it, and it stays where it is."""
    for a, b in zip(found, found[1:]):
        if a.tag != "w:bookmarkStart" or b.tag != "w:bookmarkEnd":
            continue
        head, tail = p_xml[a.start : a.end], p_xml[b.start : b.end]
        mark, other = _MARK_ID.search(head), _MARK_ID.search(tail)
        if _HIDDEN_NAME.search(head) and mark and other and mark.group(1) == other.group(1):
            a.kind = b.kind = "hidden"


#: A firm's comment on words: the very words it may then ask to change (review 2026-12-07, fourth read).
_COMMENTS = ("w:commentRangeStart", "w:commentRangeEnd")


def _tie(p_xml: str, found: list[Atom]) -> None:
    """Word writes a comment's reference mark straight after the comment's end: it is part of that end
    (review 2026-12-07, last read: changing the commented word's last word met the reference and held)."""
    for a, b in zip(found, found[1:]):
        if a.tag == "w:commentRangeEnd" and b.tag == "w:commentReference" and not b.text:
            mark, other = _MARK_ID.search(p_xml[a.start : a.end]), _MARK_ID.search(p_xml[b.start : b.end])
            if mark and other and mark.group(1) == other.group(1):
                b.tag = "w:commentRangeEnd"


def is_comment(tag: str) -> bool:
    """Whether a mark (by the tag ``anchors`` gives it) starts or ends a Word comment's range."""
    return tag in _COMMENTS


def is_start(tag: str) -> bool:
    """Whether a mark (by the tag ``anchors`` gives it) opens a range: it belongs to the character after it."""
    return tag in _STARTS


def formats(p_xml: str) -> tuple[str, list[str | None]]:
    """The paragraph's words and, per character, its run's formatting (None: a locked character)."""
    _tops, found = atoms(p_xml)
    words, fmt = [], []
    for a in found:
        words.append(a.text)
        fmt += [a.r_pr if a.kind == "plain" else None] * len(a.text)
    return "".join(words), fmt


def anchors(p_xml: str) -> list[tuple[str, int, str]]:
    """Each locked element and anchor, in order: (its bytes, the number of characters before it, the tag it
    counts as: a comment's reference mark counts as the comment's end, ``_tie``); Word's hidden bookmarks
    are not among them (``_hide``)."""
    _tops, found = atoms(p_xml)
    out, at = [], 0
    for a in found:
        if a.kind in ("locked", "anchor"):
            out.append((p_xml[a.start : a.end], at, a.tag))
        at += len(a.text)
    return out


def opcodes(old: str, new: str) -> list[tuple[str, int, int, int, int]]:
    """The change from ``old`` to ``new`` word by word, as character spans of each."""
    a, b = _TOKEN.findall(old), _TOKEN.findall(new)
    pa, pb = [0], [0]
    for t in a:
        pa.append(pa[-1] + len(t))
    for t in b:
        pb.append(pb[-1] + len(t))
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    codes = [(tag, pa[i1], pa[i2], pb[j1], pb[j2]) for tag, i1, i2, j1, j2 in matcher.get_opcodes()]
    return [c for c in _slid(codes, new) if c[1] < c[2] or c[3] < c[4]]


def _slid(codes: list[tuple[str, int, int, int, int]], new: str) -> list[tuple[str, int, int, int, int]]:
    """Each insertion that begins with a space and is followed by an equal space moved one character on, so
    it ends in that space (" on March 3" before " Yes" is "on March 3 " before "Yes"): the same text, but
    written as a prefix of the next word it takes that word's formatting, whichever way difflib aligned it."""
    out = list(codes)
    for k in range(1, len(out) - 1):
        tag, i1, i2, j1, j2 = out[k]
        nxt = out[k + 1]
        if tag != "insert" or out[k - 1][0] != "equal" or nxt[0] != "equal":
            continue
        if new[j1 : j1 + 1].isspace() and not new[j2 - 1 : j2].isspace() and new[j1] == new[j2]:
            prev = out[k - 1]
            out[k - 1] = (prev[0], prev[1], prev[2] + 1, prev[3], prev[4] + 1)
            out[k] = (tag, i1 + 1, i2 + 1, j1 + 1, j2 + 1)
            out[k + 1] = (nxt[0], nxt[1] + 1, nxt[2], nxt[3] + 1, nxt[4])
    return out


@dataclass
class _Plan:
    texts: dict[int, list[str]]  # plain atom -> its new words, in order
    drop: set[int]  # droppable atoms a change passes over
    after: dict[int, list[tuple[str, str]]]  # atom -> (formatting, words) of new runs after its element
    before: dict[int, list[tuple[str, str]]]  # atom -> (formatting, words) of new runs before its element


def _owner(found: list[Atom]) -> list[int]:
    out: list[int] = []
    for i, a in enumerate(found):
        out += [i] * len(a.text)
    return out


def _zero(found: list[Atom]) -> list[tuple[int, int]]:
    """(atom, the characters before it) for every atom with no words: anchors, tabs, references, marks."""
    out, at = [], 0
    for i, a in enumerate(found):
        if not a.text:
            out.append((i, at))
        at += len(a.text)
    return out


def _crossed(found: list[Atom], zero: list[tuple[int, int]], i1: int, i2: int) -> set[int]:
    """The spelling marks a change over ``i1:i2`` drops; Locked where it would change the character a mark
    belongs to (the one after a range's start, the one before any other mark) or pass over a mark."""
    drop = set()
    for k, at in zero:
        kind = found[k].kind
        if kind in ("droppable", "hidden"):
            if kind == "droppable" and i1 < at < i2:
                drop.add(k)
            continue
        if found[k].tag in _COMMENTS:  # a change wholly inside the commented words keeps both marks outside it
            bad = i1 < at < i2
        else:
            bad = (i1 <= at < i2) if found[k].tag in _STARTS else (i1 < at <= i2)
        if bad:
            raise Locked("the change would alter the word a footnote reference, a tab, a field or a bookmark is on")
    return drop


def _format_of(found: list[Atom], before: int | None, after: int | None, words: str) -> str:
    """The formatting inserted words take, as prove._inserted_format reads it: a prefix of the next word
    (ending in a space) at a boundary of two formattings the following word's, any other the preceding's."""
    if after is not None and (before is None or (words[-1:].isspace() and found[before].r_pr != found[after].r_pr)):
        return found[after].r_pr or ""
    if before is None:
        raise Locked("words would be inserted beside something that is not plain words")
    return found[before].r_pr or ""


def _against_wall(
    found: list[Atom], walls: list[int], words: str, before: int | None, after: int | None, plan: _Plan
) -> None:
    """Words inserted exactly at marks: after every mark that belongs to the character before (a footnote
    reference, a field mark, a range's end) and before every range's start, so each mark keeps its
    character. Text that would join the word a mark belongs to is held: after such a mark it must begin with
    a space, before a range's start end with one."""
    starts = [k for k in walls if found[k].tag in _STARTS]
    ends = [k for k in walls if k not in starts]
    if starts and ends and max(ends) > min(starts):
        raise Locked("words would be inserted between a range's start and a mark before it")
    if ends and before is not None and not words[:1].isspace():
        raise Locked("words would be joined to the word a footnote reference, a field or a bookmark is on")
    if starts and after is not None and not words[-1:].isspace():
        raise Locked("words would be joined to the word a bookmark or a comment begins on")
    if starts:
        plan.before.setdefault(min(starts), []).append((_format_of(found, before, after, words), words))
        return
    if after is not None and (words[-1:].isspace() or before is None):
        plan.texts[after].append(words)
        return
    wall = ends[-1]
    if before is None or any(a.run == found[wall].run and a.text for a in found[wall + 1 :]):
        raise Locked("words would be inserted inside a run that holds a footnote reference, a tab or a field")
    plan.after.setdefault(wall, []).append((_format_of(found, before, after, words), words))


def _insertion(
    found: list[Atom], owner: list[int], zero: list[tuple[int, int]], at: int, words: str, plan: _Plan
) -> None:
    """Where words inserted at ``at`` go (module docstring); Locked where nowhere is right."""
    before = owner[at - 1] if at > 0 and found[owner[at - 1]].kind == "plain" else None
    after = owner[at] if at < len(owner) and found[owner[at]].kind == "plain" else None
    walls = [k for k, pos in zero if pos == at and found[k].kind not in ("droppable", "hidden")]
    if walls:
        _against_wall(found, walls, words, before, after, plan)
        return
    prefix = words[-1:].isspace() and after is not None and (before is None or found[before].r_pr != found[after].r_pr)
    target = after if prefix or before is None else before
    if target is None or found[target].kind != "plain":
        plain = [i for i, a in enumerate(found) if a.kind == "plain"]
        if owner or not plain:
            raise Locked("words would be inserted beside something that is not plain words")
        target = plain[0]
    plan.texts[target].append(words)


def _plan(found: list[Atom], old: str, new: str) -> _Plan:
    owner = _owner(found)
    zero = _zero(found)
    plan = _Plan({i: [] for i, a in enumerate(found) if a.kind == "plain"}, set(), {}, {})
    for tag, i1, i2, j1, j2 in opcodes(old, new):
        if tag == "equal":
            for k in range(i1, i2):
                if owner[k] in plan.texts:  # a locked element's own words stay in it
                    plan.texts[owner[k]].append(old[k])
            continue
        if tag == "insert":
            _insertion(found, owner, zero, i1, new[j1:j2], plan)
            continue
        if any(found[owner[k]].kind != "plain" for k in range(i1, i2)):
            raise Locked("the change would alter words of something that is not plain words")
        plan.drop |= _crossed(found, zero, i1, i2)
        plan.texts[owner[i1]].append(new[j1:j2])
    return plan


def _new_run(r_pr: str, words: str) -> str:
    return f'<w:r>{r_pr}<w:t xml:space="preserve">{html.escape(words, quote=False)}</w:t></w:r>'


def _rewritten(p_xml: str, tops: list[Top], found: list[Atom], plan: _Plan) -> str:
    """The paragraph with each text element's new words, emptied runs dropped, new runs after their anchors."""
    edits: list[tuple[int, int, str]] = []
    emptied: dict[int, bool] = {}
    for i, a in enumerate(found):
        if i in plan.drop:
            edits.append((a.start, a.end, ""))
        if a.kind == "plain":
            words = "".join(plan.texts[i])
            if words != a.text:
                body = f'<w:t xml:space="preserve">{html.escape(words, quote=False)}</w:t>' if words else ""
                edits.append((a.start, a.end, body))
            emptied[a.run] = emptied.get(a.run, True) and not words
        elif a.kind not in ("droppable", "hidden") or (a.kind == "droppable" and i not in plan.drop):
            emptied[a.run] = False
    for k, empty in emptied.items():
        if empty and tops[k].tag == "w:r":
            edits = [e for e in edits if not tops[k].start <= e[0] < tops[k].end]
            edits.append((tops[k].start, tops[k].end, ""))
    for i, made in plan.after.items():
        end = tops[found[i].run].end
        edits.append((end, end, "".join(_new_run(r_pr, w) for r_pr, w in made)))
    for i, made in plan.before.items():
        start = tops[found[i].run].start
        edits.append((start, start, "".join(_new_run(r_pr, w) for r_pr, w in made)))
    out = p_xml
    for s, e, text in sorted(edits, key=lambda x: (x[0], x[1]), reverse=True):
        out = out[:s] + text + out[e:]
    return out


def edit(p_xml: str, new: str) -> str:
    """The paragraph with its words made ``new``, inside its own runs; raises Locked (module docstring)."""
    tops, found = atoms(p_xml)
    old = "".join(a.text for a in found)
    if old == new:
        return p_xml
    if not any(a.kind == "plain" for a in found):
        raise Locked("the paragraph has no plain words to write into")
    return _rewritten(p_xml, tops, found, _plan(found, old, new))


def locked_parts(p_xml: str) -> list[str]:
    """The bytes of every locked element and anchor, in order: what a change may never move or drop."""
    return [b for b, _at, _tag in anchors(p_xml)]


__all__ = ["Locked", "anchors", "atoms", "edit", "formats", "locked_parts", "opcodes"]
