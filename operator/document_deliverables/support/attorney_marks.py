"""Whose name, bar number, email, phone and initials stand in a finished Word document, for ``row_tools check``.

WHY (2026-12-16). A new document starts as a copy of a finished example, and one attorney's letters are to be
everyone's example: a letter that another attorney signs could keep the first one's name, bar number, initials or
email, and nothing in the check read for it.

FACTS ONLY. Every place is said, whatever part of the page it is, and the lead judges: code that guessed which lines
are a signature block was thrown away (#4743). One line for each other attorney the document has details of, and one for
all whose full name is all it has, so a letterhead or a cc is short. A surname alone is not looked for: it stands in
the firm's own name, and a doctor may share it (review of #4761). Two sources:

* the firm's roster, read with the library (seat_calls.py ``op_lead_attorney``) and kept beside it (``PEOPLE``): each
  attorney but the one the last library call settled on (library_choice ``CHOICE``), by full name, bar number and email;
* every Word file the library laid out: the phone numbers, emails, bar numbers and initials lines (``AB:cd``) the
  document has too, where the example has them beside one other attorney's details (``_owner``): a clinic's phone is
  nobody's here. Initials are never searched for anywhere else. A phone or email with no known owner is said as that
  where the document says it in the signer's own voice ("call me directly at") or in its letterhead, unless the
  signer signed the example too, or two attorneys' examples have it (``_signed_by``).

THE FIRM'S IS NOBODY'S. A phone, fax or email a roster entry's caption block prints is the firm's, and so is a general
address (``info@``): never said of anybody, though the same email is in that attorney's own entry.

Notes, never findings: nothing here refuses, and no word of the document is kept or printed.
"""

from __future__ import annotations

import io
import json
import re
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

from packs.law_ca.documents import format_check as fc
from packs.law_ca.documents.chosen import CHOICE
from document_deliverables.library.by_hand import library_who
from document_deliverables.support.result_sweep import PARTS
from document_deliverables.support.tool_says import ATTORNEY_MARK, FULL_NAME_MARK

NAMED, LEFT, UNCHECKED = "attorney_identity", "left_from_example", "attorney_marks_unchecked"
#: What the check needs of each attorney, in the row's ``library`` folder: taken from the roster by its one reader
#: (operator_connector_sdk/library/roster.py, in ``people``) when the library was read. Never the roster itself.
PEOPLE = "attorney-marks.json"
BAR, EMAIL, PHONE, INITIALS = "bar number", "email address", "phone number", "initials"
_W, _FALLBACK = fc.W, "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<!\d)(?:\+?1[\s.-]*)?\(?(\d{3})\)?[\s.-]*(\d{3})[\s.-]+(\d{4})(?!\d)")
_BAR = re.compile(r"(?i)\b(?:c?sbn|bar\b)[^\d]{0,24}(\d{4,8})(?!\d)")
_INITIALS = re.compile(r"(?m)^[ \t]*((?:[A-Z]{2,4}[ ]?[:/][ ]?[A-Za-z]{1,4}|[a-z]{2,4}[:/][a-z]{1,4})(?:[:/][A-Za-z]{1,4})?)[ \t]*$")  # fmt: skip
#: An address a whole office reads, by what stands before its @.
_GENERAL = re.compile(
    r"(?:info|office|contact|admin|mail|email|reception|hello|intake|team|service|eservice|legal|support)@"
)
#: A line of details is short: a longer one is a sentence, and what it says is not a letterhead's or a signature's.
SHORT = 8
UNKNOWN = "left from the example, whose it is isn't known"
#: A sentence the signer says of themselves.
_VOICE = re.compile(r"(?i)\b(?:me|my|mine|direct|directly)\b")
_SPACES = str.maketrans({0xA0: " ", 0x202F: " ", 0x2019: "'", 0x2010: "-", 0x2011: "-", 0x2013: "-", 0x200B: None})
Place = tuple[str, str]  # ("body 12", that paragraph's words)
Mark = tuple[str, str]  # (the kind of thing, its value folded)


# -- the document's words ----------------------------------------------------------------------------------------


def places(data: bytes) -> list[Place]:
    """Every paragraph of a Word file with words, as (its part and its number there, its words): tables, text boxes,
    headers, footers and notes included, numbered as result_sweep.paragraphs numbers them (a text box's words are its
    paragraph's). A line break is kept; the copy of a text box saved for old readers is not read twice."""
    out: list[Place] = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for prefix, part in PARTS:
            n = 0
            for name in sorted(x for x in z.namelist() if x.startswith(prefix) and x.endswith(".xml")):
                if (root := fc.parse(fc.part(z, name))) is None:
                    raise ValueError("a part of the document that cannot be read")  # never read as "nobody named"
                for p in _paragraphs(root):
                    n += 1
                    if (words := _words(p).translate(_SPACES)).strip():
                        out.append((f"{part} {n}", words))
    return out


def _paragraphs(el: Any) -> Iterator[Any]:
    for child in el:
        if child.tag == f"{_W}p":
            yield child
        else:
            yield from _paragraphs(child)


def _words(el: Any) -> str:
    if el.tag == f"{_W}t":
        return el.text or ""
    if el.tag in (f"{_W}br", f"{_W}cr"):
        return "\n"
    if el.tag in (f"{_W}tab", f"{_W}noBreakHyphen"):
        return "\t" if el.tag == f"{_W}tab" else "-"
    text = "".join(_words(c) for c in el if c.tag not in (_FALLBACK, f"{_W}del"))
    return f"\n{text}\n" if el.tag == f"{_W}p" else text


# -- what is whose -----------------------------------------------------------------------------------------------


def _fold(kind: str, value: str) -> str:
    return "".join(re.findall(r"\d", value))[-10:] if kind == PHONE else re.sub(r"\s", "", value).casefold()


def _contacts(text: str) -> set[Mark]:
    """The email addresses, phone numbers, bar numbers and initials lines a text has."""
    return (
        {(EMAIL, _fold(EMAIL, m.group())) for m in _EMAIL.finditer(text)}
        | {(PHONE, "".join(m.groups())) for m in _PHONE.finditer(text)}
        | {(BAR, m.group(1)) for m in _BAR.finditer(text)}
        | {(INITIALS, _fold(INITIALS, m.group(1))) for m in _INITIALS.finditer(text)}
    )


def _first_last(name: str) -> tuple[str, str]:
    words = library_who.bare(name).casefold().split()
    return words[0], words[-1]


def people(roster_json: bytes) -> list[dict[str, Any]]:
    """Each attorney on the firm's roster: the full names they go by there, their own bar number and emails (``marks``),
    how their initials lines begin, and what their caption block prints, which is the firm's (``firm``). [] without a
    roster that can be read."""
    from operator_connector_sdk.library import roster as roster_mod  # pyright: ignore[reportMissingImports] - the tasks venv's

    roster = roster_mod.parse(roster_json.decode("utf-8", "replace")) if roster_json.strip() else None
    out = []
    for p in roster.attorneys if roster is not None else ():
        printed = _contacts("\n".join(p.caption_block).translate(_SPACES))
        marks = {(EMAIL, _fold(EMAIL, e)) for e in p.emails} | (
            {(BAR, _fold(BAR, p.bar_number))} if p.bar_number else set()
        )
        signs = [n for s in p.signs.values() if (n := s.get("signer") or s.get("name") or "").strip()]
        # Once for each first and last name: ``_name`` finds one with a middle name or without.
        names = {_first_last(n): library_who.bare(n) for n in (*signs, p.name)}
        letters = {
            re.split(r"[:/]", s["initials"])[0].strip().casefold() for s in p.signs.values() if s.get("initials")
        }
        letters |= {"".join(w[0] for w in library_who.bare(n).casefold().split()) for n in (*signs, p.name)}
        out.append({"name": p.name, "names": list(names.values()), "marks": sorted(map(list, marks)),
                    "letters": sorted(letters - {""}), "firm": sorted(map(list, printed))})  # fmt: skip
    return out


def keep(home: Path, got: dict[str, Any]) -> None:
    """The roster's attorneys, as the library call read them, for the check that follows."""
    if "attorneys" in got:
        (home / "library").mkdir(parents=True, exist_ok=True)
        (home / "library" / PEOPLE).write_text(json.dumps(got["attorneys"], indent=1), encoding="utf-8")


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def signer(home: Path) -> str:
    """The attorney the last ``row_tools library`` settled on, ``--for`` included; "" when it settled on nobody."""
    records = sorted((home / "library").glob(f"*/examples/{CHOICE}"), key=lambda p: p.stat().st_mtime_ns)
    who = ((_json(records[-1]) if records else None) or {}).get("attorney") or {}
    return "" if who.get("hold") else str(who.get("name") or "")


# -- the comparison ----------------------------------------------------------------------------------------------


def _name(full: str) -> re.Pattern[str]:
    """A name however it is typed, a middle name or initial the roster has or lacks included."""
    words = [re.escape(w) for w in full.translate(_SPACES).split()]
    middle = r"(?:\s+(?!(?:and|or)\b)[\w.'-]+){0,2}\s+" if len(words) > 1 else ""
    return re.compile(rf"(?i)\b{words[0]}{middle}{words[-1] if middle else ''}\b")


def _value(mark: Mark) -> re.Pattern[str]:
    kind, value = mark
    if kind == PHONE:
        return re.compile(rf"(?<!\d)\(?{value[:3]}\)?[\s.-]*{value[3:6]}[\s.-]*{value[6:]}(?!\d)")
    if kind == INITIALS:
        return re.compile(rf"(?im)^[ \t]*{r'[ ]?'.join(re.escape(c) for c in value)}[ \t]*$")
    if kind == BAR:
        return re.compile(rf"(?i)(?<!\d){re.escape(value)}(?!\w)")
    return re.compile(rf"(?i)(?<![\w.+-]){re.escape(value)}(?![\w-]|\.\w)")


def _hits(read: list[Place], found: re.Pattern[str]) -> list[str]:
    """Every place it stands."""
    return [where for where, words in read if found.search(words)]


class Firm:
    """The roster beside who signs: the other attorneys, and what is never said of one."""

    def __init__(self, roster: list[dict[str, Any]], who: str) -> None:
        self.roster, self.who = roster, who
        mine = library_who.bare(who).casefold()
        self.mine = next((p for p in roster if library_who.bare(p["name"]).casefold() == mine), None)
        self.me = str(self.mine["name"]) if self.mine else who
        self.others = [p for p in roster if p is not self.mine]
        # What the signer's own caption block prints is theirs to print, a colleague's bar number included.
        own = {tuple(m) for key in ("marks", "firm") for m in (self.mine or {}).get(key, [])}
        self.silent = own | {tuple(m) for p in roster for m in p["firm"] if m[0] in (PHONE, EMAIL)}

    def says(self, mark: Mark) -> bool:
        return mark not in self.silent and not (mark[0] == EMAIL and _GENERAL.match(mark[1]))

    def found_by(self, p: dict[str, Any]) -> Iterator[tuple[str, re.Pattern[str]]]:
        """Each thing an attorney is told by: their full name, and what of theirs may be said."""
        yield from (("name", _name(n)) for n in p["names"])
        yield from ((m[0], _value(m)) for m in map(tuple, p["marks"]) if self.says(m))

    def on(self, line: str) -> set[str]:
        """The attorneys, the signer included, whose details a line has."""
        return {p["name"] for p in self.roster if any(found.search(line) for _what, found in self._all(p))}

    def _all(self, p: dict[str, Any]) -> Iterator[tuple[str, re.Pattern[str]]]:
        yield from (("name", _name(n)) for n in p["names"])
        yield from ((m[0], _value(m)) for m in map(tuple, p["marks"]) if m[0] == BAR)


def _owner(firm: Firm, lines: list[tuple[str, str, set[str]]], i: int, mark: Mark) -> set[str]:
    """Whose an example's value is: the attorneys on its own line, else on the lines of details next to it, one other
    line between at most. For initials, the one attorney they begin like, else the last one named above them."""
    if mark[0] == INITIALS:
        begins = re.split(r"[:/]", mark[1])[0]
        like = {p["name"] for p in firm.roster if begins in p["letters"]}
        above = (names for _part, _line, names in reversed(lines[:i]) if names)
        return like or next(above, set())
    part, line, names = lines[i]
    if names or len(line.split()) > SHORT:
        return names
    out = set[str]()
    for step in (-1, 1):
        at, gap = i + step, 0
        while 0 <= at < len(lines) and gap < 2 and lines[at][0] == part and len(lines[at][1].split()) <= SHORT:
            found = lines[at][2]
            out |= found
            gap = 0 if found or _contacts(lines[at][1]) else gap + 1
            at += step
    return out


def _signed_by(firm: Firm, lines: list[tuple[str, str, set[str]]], path: Path) -> str:
    """Who signed an example: the signer, where the library holds it as their own; else the attorney its initials line
    begins like; else the last one named alone on a short line of its body, a cc's left out. "" when nobody is."""
    files = (_json(path.parent / CHOICE) or {}).get("examples") or []
    if firm.who and any(f.get("name") == path.name and str(f.get("tier")).startswith("attorney") for f in files):
        return firm.me
    for i, (_part, line, _names) in reversed(list(enumerate(lines))):
        for mark in (m for m in _contacts(line) if m[0] == INITIALS):
            if len(who := _owner(firm, lines, i, mark)) == 1:
                return next(iter(who))
    named = (names for part, line, names in reversed(lines) if part == "body" and len(names) == 1
             and len(line.split()) <= SHORT and not line.strip().casefold().startswith("cc"))  # fmt: skip
    return next(iter(next(named, {""})))


def _examples(home: Path, row: dict[str, Any]) -> Iterator[tuple[Path, list[Place]]]:
    """Every Word file the library laid out, whichever the lead copied, and its words."""
    from document_deliverables.support import result_format  # it imports seat_calls, which imports this module

    files = [p for sub in ("examples", "base", "others") for p in sorted((home / "library").glob(f"*/{sub}/*.docx"))]
    for path in dict.fromkeys([*files, *result_format.examples(home, row)]):
        try:
            yield path, _read(path.read_bytes())
        except ValueError:  # this example only: the document is still compared with the rest
            continue


def _read(data: bytes) -> list[Place]:
    try:
        return places(data)
    except (zipfile.BadZipFile, OSError):  # no Word file: the check refuses the lead's own, and names it
        return []


class Left(NamedTuple):
    """Whose a value of the examples is in them, and who signed the examples that have it, where that is known."""

    owners: set[str]
    signed: set[str]


def _owned(firm: Firm, examples: Iterator[tuple[Path, list[Place]]]) -> dict[Mark, Left]:
    """Each value the examples have that the roster does not settle."""
    out: dict[Mark, Left] = {}
    for path, read in examples:
        lines = [(where.split(" ")[0], line, firm.on(line)) for where, words in read
                 for line in words.splitlines() if line.strip()]  # fmt: skip
        signed = _signed_by(firm, lines, path)
        for i, (_part, line, _names) in enumerate(lines):
            for mark in _contacts(line):
                if firm.says(mark):
                    left = out.setdefault(mark, Left(set(), set()))
                    left.owners.update(_owner(firm, lines, i, mark))
                    left.signed.update({signed} - {""})
    return out


def _nobodys(firm: Firm, read: list[Place], owned: dict[Mark, Left]) -> list[tuple[str, list[str]]]:
    """(what, where) of each thing left from the example whose it is isn't known: a phone or email the document gives
    in the signer's own voice, or in its letterhead; with no roster, a bar number or initials line anywhere."""
    out = []
    for mark, left in sorted(owned.items()):
        found, at = _value(mark), list[str]()
        if mark[0] in (BAR, INITIALS):
            at = [] if firm.roster else _hits(read, found)
        elif len(left.owners) != 1 and len(left.signed) < 2 and not left.signed & {firm.me}:
            at = [where for where, words in read if any(
                found.search(x) and (_VOICE.search(x) or (where.startswith("header ") and not left.owners))
                for line in words.splitlines() for x in re.split(r"(?<=[.?!;])\s+", line)
            )]  # fmt: skip
        if at:
            out.append((mark[0], at))
    return out


def look(home: Path, row: dict[str, Any], made: list[tuple[str, bytes]]) -> tuple[list[dict[str, Any]], list[str]]:
    """(check.json's notes, the lines printed) for each Word file made (its name and bytes)."""
    if not made:
        return [], []
    try:
        return _look(home, row, made)
    except Exception as exc:  # noqa: BLE001 - its kind only is said: its words may be a client's
        print(f"attorney_marks: {type(exc).__name__}", file=sys.stderr)
        say = "Another attorney's name, bar number or contact details were not looked for: look yourself."
        return [{"code": UNCHECKED, "say": say}], [say]


def _look(home: Path, row: dict[str, Any], made: list[tuple[str, bytes]]) -> tuple[list[dict[str, Any]], list[str]]:
    firm = Firm(_json(home / "library" / PEOPLE) or [], signer(home))
    notes: list[dict[str, Any]] = []
    lines: list[str] = []
    if not firm.who:
        lines.append("WHO SIGNS IS NOT SETTLED (row_tools library, --for): every attorney found is named")
    if not firm.roster:
        lines.append("THE FIRM'S ATTORNEYS WERE NOT READ (row_tools library): compared with the examples only")
    owned = _owned(firm, _examples(home, row))
    for name, data in made:
        read = _read(data)
        found = [(p["name"], *_of(firm, p, read, owned)) for p in firm.others]
        if left := _nobodys(firm, read, owned):
            found.append(("", list(dict.fromkeys(what for what, _at in left)), _in_order(read, [a for _w, a in left])))
        signs = f"signs: {firm.who or 'not settled'}"
        for who, what, at in (f for f in found if f[1]):
            code = NAMED if who else LEFT
            notes.append(
                {
                    "code": code,
                    "file": name,
                    **({"who": who} if who else {}),
                    "what": what,
                    "at": at,
                    "signer": firm.who,
                }
            )
            if what != ["name"]:
                told = f"{who}: {', '.join(what)}" if who else f"{', '.join(what)} {UNKNOWN}"
                lines.append(f"{ATTORNEY_MARK} {name}: {told}; {signs}; {_at(at)}")
        if only := [f"{who} ({_at(at)})" for who, what, at in found if what == ["name"]]:
            lines.append(f"{ATTORNEY_MARK} {name}: {FULL_NAME_MARK}: {', '.join(only)}; {signs}")
    return notes, lines


def _of(firm: Firm, p: dict[str, Any], read: list[Place], owned: dict[Mark, Left]) -> tuple[list[str], list[str]]:
    """(what of an attorney's the document has, every place it stands)."""
    marks = [m for m in sorted(owned) if owned[m].owners == {p["name"]}]
    looked = [*firm.found_by(p), *((m[0], _value(m)) for m in marks)]
    hits = [(what, at) for what, found in looked if (at := _hits(read, found))]
    return list(dict.fromkeys(what for what, _at in hits)), _in_order(read, [at for _what, at in hits])


def _in_order(read: list[Place], found: list[list[str]]) -> list[str]:
    there = {where for at in found for where in at}
    return [where for where, _words in read if where in there]


def _at(at: list[str]) -> str:
    """``body 2, 5, header 1``: each part once, with its numbers."""
    parts: dict[str, list[str]] = {}
    for where in at:
        part, n = where.split(" ")
        parts.setdefault(part, []).append(n)
    return ", ".join(f"{part} {', '.join(ns)}" for part, ns in parts.items())


__all__ = ["LEFT", "NAMED", "PEOPLE", "UNCHECKED", "keep", "look", "people", "places", "signer"]
