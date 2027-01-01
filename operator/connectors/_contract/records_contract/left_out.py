"""What a new Word document leaves out of the Library paper it was started from, and what of it the Worker's note does not
account for. Code finds the places; whether each belongs in the work is the Worker's to say and the Checker's to judge."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from itertools import accumulate
from pathlib import Path
from typing import Any

from records_contract.word_compare import PARTS, Compared, Paragraph, compared, made_from, paragraphs

#: In the Worker's folder: its note of where each fact came from and of what it left out.
NOTE = "sources.md"
#: Under a request's home: the Library's papers as they were laid, and whatever else a document can have been made from.
LAID = ("library/*/examples/*.docx", "library/*/base/*.docx")
ELSE = ("*/*/filed/*.docx", "case-files/as-fetched/*")  # a ready-made run's, and the client's own
#: Of one paragraph's words, and of all that goes back to the Worker: an agent is started with its message as one argument,
#: which the system refuses at 131,072 bytes.
MOST_CHARACTERS, MOST_BYTES = 160, 40_000

_PART = "|".join(name for _prefix, name in PARTS)
_START = r"^[^\w\n]*(?:\d+[.)][^\w\n]*)?"
#: One line of the note: ``body 14-22: <reason>``, or ``body 14, 16-18 of <document>: <reason>`` where there are several.
ACCOUNTED = re.compile(
    rf"{_START}(?P<part>{_PART})[ \t]+(?P<places>\d+(?:[ \t,;&–—-]+(?:(?:to|and|{_PART})[ \t]+)*\d+)*)"
    r"(?:[ \t]*\([^)\n]*\))?(?:[^\w\n:|]*\bof[ \t]+(?P<paper>[^:|\n]+)[:|]"
    r"|[^\w\n:|–—-]*(?:[:|]|[–—-](?![ \t]*\d)))(?P<why>[^\n]*\w)", re.M | re.I)  # fmt: skip
#: A line that looks meant as one.
MEANT = re.compile(rf"{_START}(?:{_PART}|para(?:graph)?s?)\b[^\n]*\d[^\n]*$", re.M | re.I)
_RUN = re.compile(r"(\d+)(?:[ \t]*(?:[–—-]|to\b)[ \t]*(\d+))?", re.I)
#: In a reason: a limit on how many the work may have, as how many it has / how many are allowed. After what sets it and a
#: semicolon, why those left out are not among the ones there is still room for.
LIMIT = re.compile(r"\bLIMIT\W+(\d+)\s*/\s*(\d+)(?P<rest>.*)")


def _bare(text: str) -> str:
    """Its words without numbers and marks: an item's label that only moved up says nothing, and so does a blank line."""
    return " ".join(re.sub(r"[\W\d_]+", " ", text).split()).casefold()


#: An item's number as typed at the start of its paragraph: "7.", "(7)", "1.7", "REQUEST NO. 7:", or a label by itself. The
#: first number of the paragraph, near its start, that a mark or the paragraph's end closes; the words before it stay, so
#: no list of what a label may be called is needed. Letters, "(a)", are not told from words.
_NUMBER = re.compile(r"^(\D{0,80})(?:\d+(?:\.\d+)+(?=[.):\s])|\d+(?=[.):]|\s*$))")


def _unnumbered(text: str) -> str:
    """Set aside in both papers before they are compared: one item dropped renumbers all after it, and each would look
    changed, with nothing between them to tell the place of a drop from the place of something new."""
    return _NUMBER.sub(r"\1", text, count=1)


def _named(document: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", document.casefold()))


def started_from(work: bytes, home: Path) -> tuple[Compared, Path] | None:
    """The laid paper that ``work`` holds the most of, and the two beside each other with their items' numbers set aside;
    None where it holds more of something else, or was made from none."""
    laid = [p for pattern in LAID for p in sorted(home.glob(pattern))]
    found = made_from(work, [*laid, *(p for pattern in ELSE for p in sorted(home.glob(pattern)))])
    if not found or (paper := found[0][1]) not in laid:
        return None
    return compared(paper.read_bytes(), work, _unnumbered), paper


def gone(came: Compared, paper: bytes, work: bytes) -> list[Paragraph]:
    """The paragraphs of ``paper`` plainly dropped from ``work``, in its order: their words are nowhere in it, and fewer
    paragraphs are in their place now, or the one there is another of the paper's own, moved up under this one's number.
    Where as much new text stands there, code cannot tell a drop from this matter's own facts, and says nothing."""
    every = {(p.part, p.n): p for p in paragraphs(paper) or []}
    theirs, ours = (Counter(_bare(p.text) for p in paras) for paras in (every.values(), paragraphs(work) or []))
    pairs = [*came.changed, *came.replaced]
    moved = [was for was, now in pairs if (t := _bare(now.text)) and t != _bare(was.text) and 0 < ours[t] <= theirs[t]]
    order = [name for _prefix, name in PARTS]
    out = {(p.part, p.n) for p in [*came.fewer, *moved] if (words := _bare(p.text)) and not ours[words]}
    return [every[at] for at in sorted(out, key=lambda at: (order.index(at[0]), at[1]))]


@dataclass
class _Line:
    """A line of the note that accounts for places of one document."""

    part: str
    runs: list[tuple[int, int]]
    at: str  # as written
    room: int  # how many more the limit it gives allows
    reason: bool  # whether it says why, a limit with room under it apart

    def covers(self, p: Paragraph) -> bool:
        return p.part == self.part and any(a <= p.n <= b for a, b in self.runs)


def _line(m: re.Match[str]) -> _Line:
    runs, part = [sorted((int(a), int(b or a))) for a, b in _RUN.findall(m["places"])], m["part"].lower()
    limit = LIMIT.search(m["why"])
    room = max(0, int(limit[2]) - int(limit[1])) if limit else 0
    reason = not limit or bool(re.search(r";[^\n]*\w", limit["rest"]))
    return _Line(part, [(a, b) for a, b in runs], f"{part} {m['places']}", room, reason)


def _of(note: str, stem: str) -> list[_Line]:
    """The lines of the note for this document: those that name it, whole words of it, and those that name none."""
    mine = _named(stem)
    named = ((m, _named(m["paper"] or "")) for m in ACCOUNTED.finditer(note))
    return [_line(m) for m, n in named if not (n and mine) or f" {n} " in f" {mine} " or f" {mine} " in f" {n} "]


def _beside(f: dict[str, Any], home: Path, note: Path) -> tuple[str, list[str], list[str]]:
    """(the paper a document of the hand-back was started from, each place with no line in the note, each limit given with
    room under it and no reason for what is out). Nothing for a new version: what the version before it left out was
    accounted for then."""
    path = Path(str(f.get("path")))
    if f.get("file_id") or not path.is_file() or not (found := started_from(data := path.read_bytes(), home)):
        return "", [], []
    left = gone(found[0], found[1].read_bytes(), data)
    said = _of(note.read_text(encoding="utf-8", errors="replace") if note.exists() else "", path.stem)
    places = [f"{p.part} {p.n}: {_short(p.text)}" for p in left if not any(x.covers(p) for x in said)]
    open_ = [p for p in left if not any(x.covers(p) for x in said if x.reason)]
    rooms = [f"room for {x.room} more under the limit given for {x.at}: keep those that fit this matter, or say on that "
             "line, after a semicolon, why they do not" for x in said if x.room and any(map(x.covers, open_))]  # fmt: skip
    return found[1].name, places, rooms


def _quietly(f: dict[str, Any], home: Path, note: Path) -> tuple[str, list[str], list[str]]:
    """:func:`_beside`, where whatever cannot be read or compared, the note too, holds no request: the Checker reads both."""
    try:
        return _beside(f, home, note)
    except Exception:  # noqa: BLE001 - a paper or note that cannot be read must not end the request
        return "", [], []


def _short(text: str) -> str:
    words = " ".join(text.split())
    return words if len(words) <= MOST_CHARACTERS else f"{words[:MOST_CHARACTERS]}..."


def owed(f: dict[str, Any], home: Path, work: Path) -> list[str]:
    """What the note in ``work`` still owes for one document of the hand-back, a line each, for the Checker's list."""
    _paper, places, rooms = _quietly(f, home, work / NOTE)
    no_line = f"{f.get('path')}, no line under 'Left out' for what is not there word for word"
    return [*(f"{no_line}: {x}" for x in places), *(f"{f.get('path')}: {x}" for x in rooms)]


def _told(path: str, paper: str, note: Path, lines: list[str]) -> str:
    of = f"of {Path(path).stem}"
    return "\n".join([
        f"{path} was started from {paper}, and your note does not account for all it leaves out. Keep each thing that fits "
        f"this matter. For the rest, write under \"Left out\" in {note} one line for each place or run of places: `body "
        f"14-22 {of}: <the reason>`. Where the reason is a limit on how many: `body 14-22 {of}: LIMIT <how many it has>/"
        "<how many are allowed>, <what sets it>; <why no more of them fit, where there is room>`. What is there in other "
        "words, or was replaced, needs only its line saying so.", *lines])  # fmt: skip


def asks(files: Iterable[dict[str, Any]], home: Path, work: Path) -> list[str]:
    """For each document that owes any, what the Worker is told: the places, and the line that settles each. All of it
    together stays under ``MOST_BYTES``, shared among them. One saved in several folders is handed back once for each, and
    is told of once."""
    note = work / NOTE
    each = {(str(f.get("path")), f.get("file_id")): f for f in files}
    found = [(path, *_quietly(f, home, note)) for (path, _id), f in each.items()]
    owing = [(path, paper, [*rooms, *places]) for path, paper, places, rooms in found if places or rooms]
    out = list[str]()
    for n, (path, paper, lines) in enumerate(owing):
        room = (MOST_BYTES - sum(len(x.encode()) for x in out)) // (len(owing) - n)
        room -= len(_told(path, paper, note, []).encode())
        if room < 0:
            return [*out, f"{len(owing) - n} more documents leave things out with no line: run `left` on each."]
        fits = [
            x for x, upto in zip(lines, accumulate(len(x.encode()) + 1 for x in lines), strict=True) if upto <= room
        ]
        more = [f"and {len(lines) - len(fits)} more: run `left` to see them all"] if len(fits) < len(lines) else []
        out.append(_told(path, paper, note, [*fits, *more]))
    return out


def tell(home: Path, document: str, say: Callable[[str], None]) -> bool:
    """The Worker's ``left`` verb, on one document and the request's note. What cannot be read breaks it, and is said."""
    path = Path(document).resolve()
    if not path.is_file():
        say(f"There is no document at {path}.")
        return False
    note = (
        next((p for p in path.parents if p.name == f"handover-{home.name}"), path.parent) / NOTE
    )  # as the save reads it
    paper, places, rooms = _beside({"path": str(path)}, home, note)
    if not places and not rooms:
        say(
            "Nothing to account for: nothing was plainly dropped from a Library paper with no line for it in your note."
        )
        return True
    say(_told(str(path), paper, note, [*rooms, *places]))
    text = (
        re.split("left out", note.read_text(encoding="utf-8", errors="replace"), maxsplit=1, flags=re.I)[-1]
        if note.exists()
        else ""
    )
    if unread := [m.group().strip() for m in MEANT.finditer(text) if not ACCOUNTED.match(m.group())]:
        say("\n".join(["These lines of your note are not read as places. Write each in the form above:", *unread]))
    return True
