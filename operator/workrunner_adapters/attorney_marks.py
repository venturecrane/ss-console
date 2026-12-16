"""Whose name, bar number, email, phone and initials stand in a finished Word document, for ``row_tools check``.

WHY (2026-12-16). A new document starts as a copy of a finished example, and one attorney's letters are to be
everyone's example: a letter that another attorney signs could keep the first one's name, bar number, initials or
email, and nothing in the check read for it.

FACTS ONLY. Every place is said, whatever part of the page it is, and the lead judges: code that guessed which lines
are a signature block was thrown away (#4743). An attorney properly named in the text is one line to look at. Two
sources:

* the firm's roster, read with the library (seat_calls.py ``op_lead_attorney``) and kept beside it (``PEOPLE``): each
  attorney but the one the last library call settled on (library_choice ``CHOICE``), by what is theirs alone;
* every Word file the library laid out: the bar numbers, email addresses, phone numbers and initials lines the document
  has too, as left from the example. Initials are never searched for anywhere else. What the roster gives the signer is
  left out.

Notes, never findings: nothing here refuses. check.json gets the kind of thing, the attorney's name and the places;
the words of the line are only printed.
"""

from __future__ import annotations

import io
import json
import re
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from packs.law_ca.documents import format_check as fc
from packs.law_ca.documents.chosen import CHOICE
from workrunner_adapters import library_who
from workrunner_adapters.result_sweep import PARTS

NAMED, LEFT, UNCHECKED = "attorney_identity", "left_from_example", "attorney_marks_unchecked"
#: The firm's attorneys as the roster gives them, in the row's ``library`` folder.
PEOPLE = "attorneys.json"
BAR, EMAIL, PHONE, INITIALS = "bar number", "email address", "phone number", "initials"
_W, _FALLBACK = fc.W, "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<!\d)(?:\+?1[\s.-]*)?\(?(\d{3})\)?[\s.-]*(\d{3})[\s.-]+(\d{4})(?!\d)")
_BAR = re.compile(r"(?i)\b(?:c?sbn|bar\b)[^\d]{0,24}(\d{4,8})(?!\d)")
_INITIALS = re.compile(r"(?m)^[ \t]*((?:[A-Z]{2,4}[ ]?[:/][ ]?[A-Za-z]{1,4}|[a-z]{2,4}[:/][a-z]{1,4})(?:[:/][A-Za-z]{1,4})?)[ \t]*$")  # fmt: skip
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


def people(roster_json: bytes) -> list[dict[str, Any]]:
    """Each attorney on the firm's roster: the names they go by there and what else it gives of theirs. [] without a
    roster that can be read."""
    from operator_connector_sdk.library import roster as roster_mod  # pyright: ignore[reportMissingImports] - the jobs venv's

    roster = roster_mod.parse(roster_json.decode("utf-8", "replace")) if roster_json.strip() else None
    out = []
    for p in roster.attorneys if roster is not None else ():
        block = "\n".join([*p.caption_block, *p.emails]).translate(_SPACES)
        marks = _contacts(block) | ({(BAR, _fold(BAR, p.bar_number))} if p.bar_number else set())
        marks |= {(INITIALS, _fold(INITIALS, s["initials"])) for s in p.signs.values() if s.get("initials")}
        signs = [s.get("signer") or s.get("name") or "" for s in p.signs.values()]
        # Once for each first and last name: ``_name`` finds one with a middle name or without.
        names = {(w[0].casefold(), w[-1].casefold()): " ".join(w) for n in (*signs, p.name)
                 if (w := library_who.bare(n).split())}  # fmt: skip
        out.append({"name": p.name, "names": list(names.values()), "marks": sorted(map(list, marks))})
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


def _surname(full: str) -> re.Pattern[str]:
    last = re.escape(full.translate(_SPACES).split()[-1])
    return re.compile(rf"(?<![@.\w-])(?:{last[:1].upper()}{last[1:]}|{last.upper()})(?![@\w])")


def _value(mark: Mark) -> re.Pattern[str]:
    kind, value = mark
    if kind == PHONE:
        return re.compile(rf"(?<!\d)\(?{value[:3]}\)?[\s.-]*{value[3:6]}[\s.-]*{value[6:]}(?!\d)")
    if kind == INITIALS:
        return re.compile(rf"(?im)^[ \t]*{r'[ ]?'.join(re.escape(c) for c in value)}[ \t]*$")
    if kind == BAR:
        return re.compile(rf"(?i)(?<!\d){re.escape(value)}(?!\w)")
    return re.compile(rf"(?i)(?<![\w.+-]){re.escape(value)}(?![\w-]|\.\w)")


def _hits(read: list[Place], found: re.Pattern[str]) -> tuple[list[str], str]:
    """(every place it stands, the words of the first one's line)."""
    at, line = [], ""
    for where, words in read:
        if m := found.search(words):
            at.append(where)
            line = line or " ".join((words[: m.end()].split("\n")[-1] + words[m.end() :].partition("\n")[0]).split())
    return at, line


def _of_others(read: list[Place], who: str, roster: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """Each attorney but the signer whose name, or what is theirs alone, the document has."""
    mine = next((p for p in roster if library_who.bare(p["name"]).casefold() == library_who.bare(who).casefold()), None)
    for p in roster:
        if p is mine:
            continue
        shared = {tuple(m) for q in roster if q is not p for m in q["marks"]}
        rest = read
        for full in p["names"]:
            at, line = _hits(read, _name(full))
            yield {"who": p["name"], "what": "name", "at": at, "line": line}
            rest = [(where, _name(full).sub(" ", words)) for where, words in rest]
        if library_who.bare(p["name"]).casefold().split()[-1:] != library_who.bare(who).casefold().split()[-1:]:
            at, line = _hits(rest, _surname(library_who.bare(p["name"])))
            yield {"who": p["name"], "what": "surname alone", "at": at, "line": line}
        for mark in (tuple(m) for m in p["marks"]):
            if mark[0] != INITIALS and mark not in shared:
                at, line = _hits(read, _value(mark))
                yield {"who": p["name"], "what": mark[0], "at": at, "line": line}


def _laid_out(home: Path, row: dict[str, Any]) -> list[tuple[str, set[Mark]]]:
    """Every Word file the library laid out, whichever the lead copied: (its folder and name, what it has)."""
    from workrunner_adapters import result_format  # it imports seat_calls, which imports this module

    files = [p for sub in ("examples", "base", "others") for p in sorted((home / "library").glob(f"*/{sub}/*.docx"))]
    out = []
    for path in dict.fromkeys([*files, *result_format.examples(home, row)]):
        folder = path.parent.parent if path.parent.name in ("examples", "base", "others") else path.parent
        try:
            read = _read(path.read_bytes())
        except ValueError:  # this example only: the document is still compared with the rest
            continue
        if read:
            out.append((f"{folder.name}/{path.name}", _contacts("\n".join(words for _at, words in read))))
    return out


def _read(data: bytes) -> list[Place]:
    try:
        return places(data)
    except (zipfile.BadZipFile, OSError):  # no Word file: the check refuses the lead's own, and names it
        return []


def _left(read: list[Place], laid: list[tuple[str, set[Mark]]], known: set[Mark]) -> Iterator[dict[str, Any]]:
    """Each value the document and an example both have, once, but for what the roster says whose it is."""
    own = _contacts("\n".join(words for _at, words in read))
    first = {mark: name for name, marks in reversed(laid) for mark in marks}
    for mark in sorted(set(first) - known):
        if mark in own or mark[0] == BAR:  # a bar number is told by its label in one of the two
            at, line = _hits(read, _value(mark))
            yield {"what": mark[0], "reference": first[mark], "at": at, "line": line}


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
    roster, who, laid = _json(home / "library" / PEOPLE) or [], signer(home), _laid_out(home, row)
    notes: list[dict[str, Any]] = []
    lines: list[str] = []
    if not who:
        lines.append("WHO SIGNS IS NOT SETTLED (row_tools library, --for): every attorney found is named")
    if not roster:
        lines.append("THE FIRM'S ATTORNEYS WERE NOT READ (row_tools library): compared with the examples only")
    marks = [(library_who.bare(p["name"]).casefold(), {tuple(m) for m in p["marks"]}) for p in roster]
    every = [m for _n, theirs in marks for m in theirs]
    # The signer's own, and what one other attorney alone has, which is named as theirs.
    known = {m for m in every if every.count(m) == 1 and m[0] != INITIALS}
    known |= {m for n, theirs in marks if n == library_who.bare(who).casefold() for m in theirs}
    for name, data in made:
        read = _read(data)
        for code, hits in ((NAMED, _of_others(read, who, roster)), (LEFT, _left(read, laid, known))):
            for hit in (h for h in hits if h["at"]):
                notes.append(
                    {"code": code, "file": name, "signer": who, **{k: v for k, v in hit.items() if k != "line"}}
                )
                lines.append(_said(code, name, who, hit))
    return notes, lines


def _said(code: str, name: str, who: str, hit: dict[str, Any]) -> str:
    signs = who or "not settled"
    what = (
        f"{hit['who']}'s {hit['what']}; signs: {signs}"
        if code == NAMED
        else f"{hit['what']} left from the example {hit['reference']}: check it's the signer's ({signs})"
    )
    line = hit["line"] if len(hit["line"]) <= 90 else f"{hit['line'][:90]}..."
    return f"ATTORNEY in {name}: {what}; {', '.join(hit['at'])}: {line}"


__all__ = ["LEFT", "NAMED", "PEOPLE", "UNCHECKED", "keep", "look", "people", "places", "signer"]
