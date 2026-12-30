"""The paragraphs of a Word file as a reader sees them (body, headers, footers, footnotes, endnotes), and one Word file
beside the one it was made from, a paragraph at a time."""

from __future__ import annotations

import difflib
import re
import zipfile
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

from records_contract import wordxml

#: The Word parts read, in this order, and the name each finding gives its part.
PARTS = (("word/document.xml", "body"), ("word/header", "header"), ("word/footer", "footer"),
         ("word/footnotes.xml", "footnote"), ("word/endnotes.xml", "endnote"))  # fmt: skip
_PLACEHOLDER = re.compile(r"\s*(?:[\[<{(][^\]>})]{0,60}[\]>})]|[_.\s\-–—]*)\s*")
#: How many pairs of equal paragraphs are looked through at once, and the neighbours that tell repeated ones apart
#: beyond that: a table of thousands of cells that say "Yes" or "0.00" would take minutes.
MOST_PAIRS, NEAR = 300_000, 3
#: How much of its words, the rarer the heavier, a paragraph shares with the one it corrects.
ALIKE = 0.5
#: How much of a corrected paragraph must be gone from it before the rest is looked for elsewhere: a word or two is not.
SPLIT = 0.25


@dataclass
class Paragraph:
    part: str
    n: int
    text: str


def _placeholder(text: str) -> bool:
    return bool(_PLACEHOLDER.fullmatch(text)) and len(text.split()) <= 6


def paragraphs(data: bytes) -> list[Paragraph] | None:
    """Every paragraph a reader sees, part by part: highlighted runs included unless a run is a placeholder left
    for a person (cited.py ``shown_text`` leaves every highlighted run out); None for a file that is no Word file."""
    try:
        wordxml.read_xml(data)
        names = zipfile.ZipFile(BytesIO(data)).namelist()
    except (wordxml.WordError, zipfile.BadZipFile):
        return None
    out: list[Paragraph] = []
    count: dict[str, int] = {}
    with zipfile.ZipFile(BytesIO(data)) as z:
        for prefix, part in PARTS:
            for name in sorted(n for n in names if n.startswith(prefix) and n.endswith(".xml")):
                xml = z.read(name).decode("utf-8", errors="replace")
                for p in wordxml.spans(xml, "w:p"):
                    text = ""
                    for r in wordxml.spans(xml, "w:r", p.start, p.end):
                        run = xml[r.start : r.end]
                        shown = wordxml.runs_text(run)
                        text += "" if "<w:highlight" in run and _placeholder(shown) else shown
                    count[part] = count.get(part, 0) + 1
                    out.append(Paragraph(part, count[part], text))
    return out


def text_of(data: bytes) -> str:
    return "\n".join(p.text for p in paragraphs(data) or [])


@dataclass
class Compared:
    """One Word file beside the one it was made from, by the words a reader sees."""

    kept: int
    was: int  # how many paragraphs each has
    now: int
    left_out: list[Paragraph] = field(default_factory=list)
    changed: list[tuple[Paragraph, Paragraph]] = field(default_factory=list)  # as it was, as it is: moved, or corrected
    replaced: list[tuple[Paragraph, Paragraph]] = field(default_factory=list)  # another in its place, little alike
    added: list[Paragraph] = field(default_factory=list)
    #: Each corrected paragraph's other parts, where it was made into several, by its (part, n) as it was.
    split: dict[tuple[str, int], list[Paragraph]] = field(default_factory=dict)

    @property
    def new(self) -> int:
        """How many of its paragraphs did not come from the other file."""
        return len(self.added) + len(self.replaced)

    @property
    def gone(self) -> list[Paragraph]:
        return [*self.left_out, *(was for was, _now in self.replaced)]

    @property
    def came(self) -> int:
        """How many of its paragraphs came from the other file, as they were or corrected."""
        return self.kept + len(self.changed)

    @property
    def made_from(self) -> bool:
        """Whether half of the other file is in it, or half of it is that file's: a longer draft, or a shorter one."""
        return self.came * 2 >= min(self.was, self.now) > 0

    def listed(self) -> list[str]:
        """:meth:`lines` with how many were changed first; [] when neither file holds a word."""
        n = len(self.replaced) + sum(not _moved(was, now) for was, now in self.changed)
        said = self.lines() or ["nothing changed"]
        return [f"{n} of its {self.was} paragraphs were changed", *said] if self.was + self.now else []

    def lines(self) -> list[str]:
        """Each difference with its words, for a reader to judge. One put in another's place is not a change to it: the
        words that went are said to be left out."""
        out = [f"LEFT OUT, {p.part} {p.n}: {_said(p)}" for p in self.gone]
        for was, now in self.changed:
            same = _moved(was, now)
            out.append(f"{'MOVED' if same else 'CHANGED'}, {now.part} {now.n}: {_said(was)}")
            out += [] if same else [f"  NOW: {_said(now)}"]
            out += [f"  AND NOW, {p.part} {p.n}: {_said(p)}" for p in self.split.get((was.part, was.n), [])]
        return out + [
            f"ADDED, {p.part} {p.n}: {_said(p)}" for p in [*self.added, *(now for _was, now in self.replaced)]
        ]


def _moved(was: Paragraph, now: Paragraph) -> bool:
    return _said(was).lower() == _said(now).lower()


def _said(p: Paragraph) -> str:
    return " ".join(p.text.split())


def compared(base: bytes, now: bytes) -> Compared:
    """``now`` beside ``base``. Capitals and the empty paragraphs are layout. A file that is no Word file has none."""
    was, new = ([p for p in paragraphs(data) or [] if _said(p)] for data in (base, now))
    blocks = _blocks(*([(p.part, _said(p).lower()) for p in paras] for paras in (was, new)))
    out = Compared(len(was) - sum(i2 - i1 for i1, i2, _j1, _j2 in blocks), len(was), len(new))
    like = _corrected(was, new, [i for b in blocks for i in range(*b[:2])], [j for b in blocks for j in range(*b[2:])])
    used = set(like.values())
    out.changed = [(was[i], new[j]) for j, i in sorted(like.items())]
    for i1, i2, j1, j2 in blocks:
        old = [was[i] for i in range(i1, i2) if i not in used]
        its = [new[j] for j in range(j1, j2) if j not in like]
        if len(old) == len(its):
            out.replaced += zip(old, its, strict=True)
        else:
            out.left_out += old
            out.added += its
    out.split = _split(was, out)
    return out


def made_from(now: bytes, those: Iterable[Path]) -> list[tuple[Compared, Path]]:
    """Those of the files that ``now`` was plainly made from, the one it keeps most of first, then the one it corrects most of."""
    found = ((compared(p.read_bytes(), now), p) for p in those)
    return sorted((x for x in found if x[0].made_from), key=lambda x: (-x[0].kept, -x[0].came))


_Block = tuple[int, int, int, int]


def _blocks(a: list[tuple[str, str]], b: list[tuple[str, str]]) -> list[_Block]:
    """The spans where they differ. Where too many repeat, by each one with its neighbours first, then inside each span
    by itself; and place by place in a span where that is still too many."""
    if _pairs(a, b) <= MOST_PAIRS:
        return _spans(a, b)
    near = [[tuple(x[max(0, i - NEAR) : i + NEAR + 1]) for i in range(len(x))] for x in (a, b)]
    out: list[_Block] = []
    for i1, i2, j1, j2 in _spans(*near, autojunk=True):
        old, new = a[i1:i2], b[j1:j2]
        if _pairs(old, new) <= MOST_PAIRS:
            inner = _spans(old, new)
        else:
            both = min(len(old), len(new))
            inner = [(k, k + 1, k, k + 1) for k in range(both) if old[k] != new[k]]
            inner += [(both, len(old), both, len(new))] if len(old) != len(new) else []
        out += [(i1 + i, i1 + ie, j1 + j, j1 + je) for i, ie, j, je in inner]
    return out


def _pairs(a: list[tuple[str, str]], b: list[tuple[str, str]]) -> int:
    there = Counter(b)
    return sum(n * there[key] for key, n in Counter(a).items())


def _spans(a: list, b: list, autojunk: bool = False) -> list[_Block]:
    codes = difflib.SequenceMatcher(None, a, b, autojunk=autojunk).get_opcodes()
    return [(i1, i2, j1, j2) for tag, i1, i2, j1, j2 in codes if tag != "equal"]


def _words(p: Paragraph) -> frozenset[str]:
    return frozenset(w for x in p.text.lower().split() if (w := x.strip(".,;:()[]\"'\u201c\u201d\u2018\u2019")))


def _weigher(was: list[Paragraph]) -> Callable[[frozenset[str]], float]:
    held = Counter(w for p in was for w in _words(p))
    return lambda words: sum(1 / (held[w] or 1) for w in words)


def _split(was: list[Paragraph], out: Compared) -> dict[tuple[str, int], list[Paragraph]]:
    """Each corrected paragraph's other parts, where it was made into several: the new ones that hold ``ALIKE`` of what
    its own correction no longer says. Beside it, what neither part kept shows."""
    weight, found = _weigher(was), dict[tuple[str, int], list[Paragraph]]()
    new = [(p, _words(p)) for p in (*out.added, *(now for _was, now in out.replaced))]
    for old, now in out.changed:
        rest = _words(old) - _words(now)
        if weight(rest) < weight(_words(old)) * SPLIT:
            continue
        its = [p for p, words in new if p.part == old.part and weight(words & rest) >= weight(rest) * ALIKE]
        found |= {(old.part, old.n): its} if its else {}
    return found


def _corrected(was: list[Paragraph], new: list[Paragraph], old: list[int], its: list[int]) -> dict[int, int]:
    """Which paragraph of ``was`` each one of ``new`` is a correction of, the most alike first: ``ALIKE`` of the words of
    both, a word weighing less the more paragraphs of ``was`` hold it. The words every entry of a list has say nothing."""
    weight = _weigher(was)
    by_word = defaultdict[str, list[int]](list)
    words = {i: _words(was[i]) for i in old}
    for i in old:
        for w in words[i]:
            by_word[w].append(i)
    found = []
    for j in its:
        mine = _words(new[j])
        for i in {i for w in mine if len(by_word.get(w, ())) <= 4 for i in by_word.get(w, ())}:
            if was[i].part == new[j].part:
                like = 2 * weight(mine & words[i]) / (weight(mine) + weight(words[i]))
                found += [(-like, abs(i - j), j, i)] if like >= ALIKE else []
    out: dict[int, int] = {}
    taken = set[int]()
    for _like, _far, j, i in sorted(found):
        if j not in out and i not in taken:
            out[j] = i
            taken.add(i)
    return out
