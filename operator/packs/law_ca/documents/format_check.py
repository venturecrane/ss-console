"""Whether a drafted document keeps the firm's own formatting: code's check, never an agent's judgment.

WHY (2026-12-09). The first live discovery responses on the workspace route came back from the attorney:
some paragraphs were not double spaced where required, and the headings were not underlined. The drafter
builds the Word file itself on the firm's base, and a paragraph added with python-docx's default takes the
Normal style, so it loses the line spacing and underline the base set on the paragraph itself. Nothing
checked it. Every drafting kind builds its files the same way, so the check is every kind's
(documents/job.py), not one kind's.

WHAT IT CHECKS. Each body paragraph (tables, the caption and signature, are left out) is given a role by
code from its own pattern and style, the same way in the examples and in the draft, so no kind lists its
own roles:

- a numbered heading: a request's ("SPECIAL INTERROGATORY NO. 3:", "REQUEST FOR ADMISSION NO. 2") or a
  response's ("RESPONSE TO ..."), and the text under each up to the next heading. These are checked
  paragraph by paragraph: each must be as the examples have them.
- a heading by its style's level ("heading 1", or an outline level), a heading in capitals (a title, a
  section heading such as "DEFINITIONS" or "ARGUMENT"), and every other body paragraph. These are checked
  by the draft's own most common value for the role, so a block quote or a single spaced address line
  beside double spaced body text is no finding, and a whole role that lost its formatting is.

Nothing after the closing ("DATED", the verification, the proof of service or the index of exhibits) is
given a role. For each paragraph, its effective line spacing in lines (direct formatting, then the paragraph
style and the styles it is based on, then the document's defaults) and for a heading whether its words are
underlined (the run, its character style, the paragraph style, the defaults). A role the firm's examples
never show is not checked. A firm whose examples are single spaced passes single spaced.

THE EXAMPLES ARE THE REFERENCE, NOT THE BASE (measured on the firm's workspace, 2026-12-09): the base for
responses is a frame (caption and frame, no request or response items, its headings not underlined), and
the firm's finished examples are double spaced where required with underlined headings. So each role's
value is the one most of the examples use; examples split evenly on a role are settled by one rule
(format_tie.py: the requesting attorney's own examples, else the newest), recorded with the rule used, never a
hold and never a role left unchecked: no misformatted document reaches the firm.

The standard library only: the pack may not import python-docx (code_checks.py).
"""

from __future__ import annotations

import io
import re
import zipfile
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# stdlib ElementTree because the jobs venv carries no defusedxml: _xml refuses any DOCTYPE or ENTITY and caps
# each part's size before parsing, and expat resolves no external entity (as hermes-smd-overlay safe_package.py).
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents import format_tie, rendered
from packs.law_ca.documents.word_parts import MAX_PART_BYTES as MAX_PART_BYTES
from packs.law_ca.documents.word_parts import parse, part

CODE = "format_differs"
#: A role code could not settle: held before any paid run (the library step). format_tie settles every even split.
UNSETTLED = "format_role_ambiguous"
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
W = _W
#: Word's single line, in twentieths of a point.
SINGLE = 240
#: A request's or a response's heading, at the start of its paragraph.
HEADING = re.compile(
    r"^\s*(RESPONSE\s+TO\s+)?((SPECIAL|FORM|SUPPLEMENTAL)\s+)?"
    r"(INTERROGATOR(?:Y|IES)|REQUESTS?\s+FOR\s+(?:PRODUCTION|ADMISSION|INSPECTION)(?:\s+OF\s+DOCUMENTS)?"
    r"|DEMAND\s+FOR\s+(?:PRODUCTION|INSPECTION))"
    r"\s*(?:NO\.?|NUMBER)\s*[\d.]*\d\s*:?",
    re.IGNORECASE,
)
#: Where the items end: nothing after these is given a role.
CLOSING = re.compile(r"^\s*(DATED|VERIFICATION|PROOF\s+OF\s+SERVICE|INDEX\s+OF\s+EXHIBITS)\b", re.IGNORECASE)
REQUEST_HEADING, RESPONSE_HEADING, REQUEST_TEXT, RESPONSE_TEXT = (
    "request headings",
    "response headings",
    "request text",
    "response paragraphs",
)
HEADINGS = (REQUEST_HEADING, RESPONSE_HEADING)
#: The roles checked paragraph by paragraph; every other role by the draft's own most common value.
STRICT = (REQUEST_HEADING, RESPONSE_HEADING, REQUEST_TEXT, RESPONSE_TEXT)
CAPS_HEADING, BODY = "headings in capitals", "body paragraphs"
#: A numbered heading of any set in capitals: "<WORDS IN CAPITALS> NO. <n>".
NUMBERED = re.compile(r"^\s*(RESPONSE\s+TO\s+)?[A-Z][A-Z'\u2019 ]{2,60}?\s+(?:NO\.?|NUMBER)\s*[\d.]*\d\s*:?")
_LEVEL_NAME = re.compile(r"(?i)^heading\s*([1-9])$")
#: The most words a heading in capitals has; a longer paragraph in capitals is body text.
CAPS_WORDS = 20
SPACING, UNDERLINE = "spacing", "underline"
#: How many items a say names before "and N more".
NAMED = 4
FIX = (
    " Give every paragraph the paragraph properties (pPr) and run properties (rPr) of the same kind of "
    "paragraph in the firm's example in examples/ (the base gives only the caption and frame); never add a "
    "paragraph in python-docx's default style."
)


@dataclass
class Para:
    role: str
    item: str  # the heading of the item it is under, as written
    spacing: float
    underline: bool | None  # a heading's words underlined; None for any other role

    @property
    def strict(self) -> bool:
        return self.role in STRICT


@dataclass
class Styles:
    by_id: dict[str, ElementTree.Element] = field(default_factory=dict)
    p_default: ElementTree.Element | None = None
    r_default: ElementTree.Element | None = None
    para_default: str | None = None
    #: Each numbered paragraph's label as Word shows it (rendered.py), by the paragraph's id(): set by
    #: ``of_file`` for the document part it was read with, so the role walk reads what Word shows.
    labels: dict[int, rendered.Label] = field(default_factory=dict)


def _xml(parts: zipfile.ZipFile, name: str) -> ElementTree.Element | None:
    return parse(part(parts, name))


def of_file(
    parts: zipfile.ZipFile, root: ElementTree.Element, styles_root: ElementTree.Element | None = None
) -> Styles:
    """A Word file's styles, with the labels its numbered paragraphs show (rendered.py), for ``root``, the
    document part read from the same file: what every reader of roles takes. ``styles_root``: the styles part
    as code is about to write it (format_apply brings the firm's definitions across), in place of the file's."""
    styles = styles_of(styles_root if styles_root is not None else parse(part(parts, "word/styles.xml")))
    numbering = part(parts, rendered.PART)
    styles.labels = rendered.of_root(root, numbering)
    return styles


def styles_of(root: ElementTree.Element | None) -> Styles:
    out = Styles()
    if root is None:
        return out
    defaults = root.find(f"{_W}docDefaults")
    if defaults is not None:
        out.p_default = defaults.find(f"{_W}pPrDefault/{_W}pPr")
        out.r_default = defaults.find(f"{_W}rPrDefault/{_W}rPr")
    for style in root.findall(f"{_W}style"):
        sid = style.get(f"{_W}styleId")
        if sid:
            out.by_id[sid] = style
            if style.get(f"{_W}type") == "paragraph" and style.get(f"{_W}default") in ("1", "true", "on"):
                out.para_default = sid
    return out


def _chain(styles: Styles, sid: str | None) -> Iterator[ElementTree.Element]:
    """A style and every style it is based on, nearest first; a loop ends the chain."""
    seen: set[str] = set()
    while sid and sid not in seen and sid in styles.by_id:
        seen.add(sid)
        style = styles.by_id[sid]
        yield style
        based = style.find(f"{_W}basedOn")
        sid = based.get(f"{_W}val") if based is not None else None


def _val(el: ElementTree.Element | None, tag: str, attr: str) -> str | None:
    found = el.find(f"{_W}{tag}") if el is not None else None
    return found.get(f"{_W}{attr}") if found is not None else None


def _para_style(p: ElementTree.Element, styles: Styles) -> str | None:
    return _val(p.find(f"{_W}pPr"), "pStyle", "val") or styles.para_default


def spacing_of(p: ElementTree.Element, styles: Styles) -> float:
    """A paragraph's line spacing in lines, to the half line (an exact 24 point line is two at 12 point)."""
    for layer in _p_layers(p, styles):
        lines = lines_of(_val(layer, "spacing", "line"))
        if lines is not None:
            return lines
    return 1.0


def lines_of(line: str | None) -> float | None:
    """A spacing element's line value in lines, to the half line, or None when it is not a number."""
    if line is None or not line.lstrip("-").isdigit():
        return None
    return round(abs(int(line)) / SINGLE * 2) / 2


def run_layers(r: ElementTree.Element, p: ElementTree.Element, styles: Styles) -> list[ElementTree.Element | None]:
    """Where a run's properties come from, nearest first: its own, its character style's, the paragraph
    style's, the defaults."""
    r_pr = r.find(f"{_W}rPr")
    chains = [*_chain(styles, _val(r_pr, "rStyle", "val")), *_chain(styles, _para_style(p, styles))]
    return [r_pr, *(s.find(f"{_W}rPr") for s in chains), styles.r_default]


def _underline_val(r: ElementTree.Element, p: ElementTree.Element, styles: Styles) -> str | None:
    """A run's underline as Word resolves it, or None when no layer sets one."""
    for layer in run_layers(r, p, styles):
        u = layer.find(f"{_W}u") if layer is not None else None
        if u is not None:
            return u.get(f"{_W}val") or "single"
    return None


def _underlined(r: ElementTree.Element, p: ElementTree.Element, styles: Styles) -> bool:
    return (_underline_val(r, p, styles) or "none") not in ("none", "0", "false", "off")


def _p_layers(p: ElementTree.Element, styles: Styles) -> list[ElementTree.Element | None]:
    """Where a paragraph's properties come from, nearest first: its own, its style chain's, the defaults."""
    own = [p.find(f"{_W}pPr")] + [s.find(f"{_W}pPr") for s in _chain(styles, _para_style(p, styles))]
    return [*own, styles.p_default]


def _first(layers: list[ElementTree.Element | None], tag: str, *attrs: str) -> tuple[str, str] | None:
    """The nearest layer's value of the first of ``attrs`` it sets on ``tag``, with the attribute's name."""
    for layer in layers:
        el = layer.find(f"{_W}{tag}") if layer is not None else None
        if el is None:
            continue
        for attr in attrs:
            value = el.get(f"{_W}{attr}")
            if value is not None:
                return attr, value
    return None


#: The paragraph layout code writes for a role (format_apply.py), each as Word resolves it, with Word's own
#: value where no layer sets it: before and after the paragraph, the line and its rule, the indents, the
#: alignment. ``first`` is the first line's indent, a hanging indent negative.
LAYOUT = ("before", "after", "line", "lineRule", "left", "right", "first", "jc")


def layout_of(p: ElementTree.Element, styles: Styles) -> dict[str, str]:
    """A paragraph's effective layout, by LAYOUT's names, every value a string as Word writes it."""
    layers = _p_layers(p, styles)
    out: dict[str, str] = {}
    for key in ("before", "after", "line", "lineRule"):
        found = _first(layers, "spacing", key)
        out[key] = found[1] if found else {"line": str(SINGLE), "lineRule": "auto"}.get(key, "0")
    for key, attrs in (("left", ("left", "start")), ("right", ("right", "end"))):
        found = _first(layers, "ind", *attrs)
        out[key] = found[1] if found else "0"
    first = _first(layers, "ind", "hanging", "firstLine")
    out["first"] = "0" if first is None else (f"-{first[1]}" if first[0] == "hanging" else first[1])
    found = _first(layers, "jc", "val")
    out["jc"] = found[1] if found else "left"
    return out


def _runs(p: ElementTree.Element) -> list[tuple[ElementTree.Element, str]]:
    return [(r, "".join(t.text or "" for t in r.iter(f"{_W}t"))) for r in p.iter(f"{_W}r")]


def _heading_underlined(p: ElementTree.Element, styles: Styles, end: int) -> bool:
    """Whether every run carrying the heading's words (its first ``end`` characters) is underlined."""
    at, words = 0, []
    for r, text in _runs(p):
        if at < end and text.strip():
            words.append(_underlined(r, p, styles))
        at += len(text)
    return bool(words) and all(words)


def _body_paragraphs(el: ElementTree.Element) -> Iterator[ElementTree.Element]:
    """The body's paragraphs in order, outside tables (a content control's are its own)."""
    for child in el:
        if child.tag == f"{_W}p":
            yield child
        elif child.tag != f"{_W}tbl":
            yield from _body_paragraphs(child)


def paragraphs(data: bytes) -> list[Para] | None:
    """Each body paragraph that has a role, in order; None when ``data`` is not a readable Word file."""
    read = _read(data)
    return None if read is None else [para for _p, para in roles(read[0], read[1])]


def _read(data: bytes) -> tuple[ElementTree.Element, Styles] | None:
    """A Word file's document part and its styles, or None when it is not a readable Word file."""
    try:
        parts = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError):
        return None
    root = _xml(parts, "word/document.xml")
    if root is None or root.find(f"{_W}body") is None:
        return None
    return root, of_file(parts, root)


NUMBERED_LABELS, TYPED_LABELS = "numbered", "typed"


def label_structure(data: bytes) -> set[str]:
    """How a Word file shows its request and response labels: by Word's list numbering on the request's own
    paragraph (``numbered``, rendered.py), typed as words (``typed``), both, or neither (no labels, or a file
    code cannot read). The writer never converts one into the other (format_strict.numbered)."""
    read = _read(data)
    body = read[0].find(f"{_W}body") if read is not None else None
    if read is None or body is None:
        return set()
    out: set[str] = set()
    for p in _body_paragraphs(body):
        label = read[1].labels.get(id(p))
        if label is not None and (HEADING.match(label.text) or NUMBERED.match(label.text)):
            out.add(NUMBERED_LABELS)
        elif HEADING.match("".join(t for _r, t in _runs(p))):
            out.add(TYPED_LABELS)
    return out


def roles(root: ElementTree.Element, styles: Styles) -> list[tuple[ElementTree.Element, Para]]:
    """Each body paragraph of a parsed document part that has a role, with its role, in order: the one role
    walk the check and the code that writes the firm's formatting (format_apply.py) both use."""
    body = root.find(f"{_W}body")
    out: list[tuple[ElementTree.Element, Para]] = []
    if body is None:
        return out
    item, under = "", ""
    for p in _body_paragraphs(body):
        label = styles.labels.get(id(p))
        words = "".join(t for _r, t in _runs(p))
        text = f"{label.text}{rendered.GAP}{words}" if label is not None else words
        if not text.strip():
            continue
        if CLOSING.match(text):
            break
        head = HEADING.match(text) or NUMBERED.match(text)
        level = None if head else _level(p, styles)
        if head:
            item = " ".join(head.group(0).split()).rstrip(":")
            role = RESPONSE_HEADING if head.group(1) else REQUEST_HEADING
            under = RESPONSE_TEXT if head.group(1) else REQUEST_TEXT
            if label is not None and head.end() <= len(label.text) + len(rendered.GAP):
                underlined = bool(label.underline)  # a heading Word numbers: its level's own underline
            else:
                underlined = _heading_underlined(
                    p, styles, head.end() - (len(label.text) + len(rendered.GAP) if label else 0)
                )
            out.append((p, Para(role, item, spacing_of(p, styles), underlined)))
        elif level is not None or _in_capitals(text):
            item, under = " ".join(text.split())[:60], ""
            role = f"level {level} headings" if level is not None else CAPS_HEADING
            out.append((p, Para(role, item, spacing_of(p, styles), _heading_underlined(p, styles, len(text)))))
        else:
            out.append((p, Para(under or BODY, item, spacing_of(p, styles), None)))
    return out


def _in_capitals(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return len(letters) >= 3 and all(c.isupper() for c in letters) and len(text.split()) <= CAPS_WORDS


def _level(p: ElementTree.Element, styles: Styles) -> int | None:
    """A heading's level by its paragraph style's name ("heading 2") or an outline level, else None."""
    p_pr = p.find(f"{_W}pPr")
    outline = _val(p_pr, "outlineLvl", "val")
    for style in _chain(styles, _para_style(p, styles)):
        named = _LEVEL_NAME.match(_val(style, "name", "val") or "")
        if named:
            return int(named.group(1))
        outline = outline or _val(style.find(f"{_W}pPr"), "outlineLvl", "val")
    return int(outline) + 1 if outline is not None and outline.isdigit() and int(outline) < 9 else None


def _uses(paras: list[Para]) -> dict[tuple[str, str], Any]:
    """One document's own most common value for each role and property; a document tied within itself on
    one has no value for it."""
    counts: dict[tuple[str, str], Counter[Any]] = {}
    for para in paras:
        counts.setdefault((para.role, SPACING), Counter())[para.spacing] += 1
        if para.underline is not None:
            counts.setdefault((para.role, UNDERLINE), Counter())[para.underline] += 1
    return {key: top for key, counter in counts.items() if (top := majority(counter)) is not None}


def majority(counter: Counter[Any]) -> Any:
    """The one value counted more than any other, or None when two share the most."""
    ranked = counter.most_common(2)
    if not ranked or (len(ranked) == 2 and ranked[0][1] == ranked[1][1]):
        return None
    return ranked[0][0]


@dataclass(frozen=True)
class Firm:
    """What the firm's examples settle for each role and property, and what they leave unsettled."""

    settled: dict[tuple[str, str], Any]
    unsettled: tuple[tuple[str, str], ...]  # a role code could not settle (none since format_tie): held
    #: Each role's paragraph layout by LAYOUT's names, and a heading role's underline as "u", each the value
    #: most examples use; a name they split on is absent. Code writes it (format_apply.py), never checks it.
    layout: dict[str, dict[str, str]] = field(default_factory=dict)
    #: Each role the examples split evenly on, settled by format_tie's rule: (role, property, rule used).
    decided: tuple[tuple[str, str, str], ...] = ()


def firm_uses(examples: Iterable[bytes]) -> Firm:
    """Each role's value as the firm's examples give it: the value most of them use (each example's own most
    common one). A role they split evenly on is settled by one rule, never held (format_tie.py): the requesting
    attorney's own examples, else the newest; each such role is in ``decided`` with the rule used."""
    given = list(examples)
    votes: dict[tuple[str, str], list[tuple[Any, int]]] = {}
    shapes: dict[tuple[str, str], list[tuple[Any, int]]] = {}
    for i, data in enumerate(given):
        read = _read(data)
        walked = roles(*read) if read is not None else []
        for key, value in _uses([para for _p, para in walked]).items():
            votes.setdefault(key, []).append((value, i))
        for key, value in _layouts(walked, read[1] if read is not None else Styles()).items():
            shapes.setdefault(key, []).append((value, i))
    settled, decided = format_tie.settle(votes, given)
    layout: dict[str, dict[str, str]] = {}  # a name the examples split on stays absent: never settled by rule
    for (role, name), cast in shapes.items():
        if (top := majority(Counter(v for v, _i in cast))) is not None:
            layout.setdefault(role, {})[name] = top
    return Firm(settled, tuple(sorted(k for k in votes if k not in settled)), layout, decided)


def _layouts(walked: list[tuple[ElementTree.Element, Para]], styles: Styles) -> dict[tuple[str, str], str]:
    """One example's own most common layout value for each role and name, as _uses counts the check's."""
    counts: dict[tuple[str, str], Counter[str]] = {}
    for p, para in walked:
        for name, value in layout_of(p, styles).items():
            counts.setdefault((para.role, name), Counter())[value] += 1
        if para.underline:  # the kind of underline an underlined heading carries
            kind = next((u for r, t in _runs(p) if t.strip() and (u := _underline_val(r, p, styles))), None)
            if kind:
                counts.setdefault((para.role, "u"), Counter())[kind] += 1
    return {key: top for key, counter in counts.items() if (top := majority(counter)) is not None}


def unsettled_why(firm: Firm) -> str:
    """The roles the examples disagree on, in words, for a job held before any paid run."""
    said = ", ".join(f"{prop} of the {role}" for role, prop in firm.unsettled)
    return f"the firm's examples disagree on the {said}, with no majority"


def _spacing(value: float) -> str:
    return {1.0: "single", 1.5: "one and a half", 2.0: "double"}.get(value, f"{value:g}-line") + " spacing"


def _say(role: str, prop: str, items: list[str], firm: Any) -> str:
    named = list(dict.fromkeys(items))
    more = f" and {len(named) - NAMED} more" if len(named) > NAMED else ""
    where = "; ".join(named[:NAMED]) + more
    if prop == UNDERLINE:
        firm_does = "underline them" if firm else "do not underline them"
        wrong = "are not underlined" if firm else "are underlined"
        return f"The {role} at {where} {wrong}; the firm's finished examples {firm_does}.{FIX}"
    return (
        f"The {role} under {where} do not use the firm's line spacing: its finished examples use {_spacing(firm)}.{FIX}"
    )


def off(paras: list[Para], firm: Firm) -> dict[tuple[str, str], list[str]]:
    """Where a draft differs from the firm: each strict paragraph unlike the examples, and each other role whose
    own most common value is unlike them (named by the paragraphs that carry it)."""
    off: dict[tuple[str, str], list[str]] = {}
    mine = _uses([para for para in paras if not para.strict])
    for para in paras:
        for prop, value in ((SPACING, para.spacing), (UNDERLINE, para.underline)):
            want = firm.settled.get((para.role, prop))
            if value is None or want is None or value == want:
                continue
            if para.strict or mine.get((para.role, prop), want) != want:
                off.setdefault((para.role, prop), []).append(para.item or "the opening")
    return off


def findings(file: str, data: bytes, firm: Firm) -> list[dict[str, Any]]:
    """One finding per role and property of a drafted Word file that differs from what the examples settle."""
    found = off(paragraphs(data) or [], firm)
    return [
        {
            "file": file,
            "request": None,
            "code": CODE,
            "rule": None,
            "say": _say(role, prop, items, firm.settled[(role, prop)]),
        }
        for (role, prop), items in found.items()
    ]


def references(*folders: Path | None) -> list[bytes]:
    """The Word files in the given folders (the firm's examples), each marked whether it is the requesting
    attorney's own (format_tie.Example); a folder that cannot be read gives none."""
    out: list[bytes] = []
    for folder in folders:
        try:
            files = sorted(folder.iterdir()) if folder is not None else []
        except OSError:
            continue
        own = format_tie.own_names(folder) if folder is not None else set()
        out += [format_tie.Example(p.read_bytes(), p.name in own) for p in files
                if p.suffix.lower() == ".docx" and p.is_file()]  # fmt: skip
    return out
