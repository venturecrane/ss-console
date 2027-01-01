"""The proof's strict rule, ported: every paragraph's whole formatting occurs, as written, in the firm's example.

WHY (2026-12-10). The $0 proof on the firm's propounded sets scored every drafted set with a script of its
own (strict.py, on the workspace), and the firm's accepted hand-corrected sets score 0 on it. That rule is a
second gate before filing, beside the spacing and underline check (format_check.py). A kind is held to it when its format.toml names its example files (``held``): no kind is named
in code, and a test proves each named example passes both checks (tests/test_format_kinds.py).

THE RULE, as strict.py has it. Every w:p under the body counts, table cells and text boxes included. A
paragraph's signature is (its pPr as a string, the sorted set of the rPr strings of its runs that carry words,
whether it holds a page break). Each string is the element serialized the way lxml does, after deleting any
sectPr inside it, every attribute whose name holds "rsid", and every noProof, lang, bCs, iCs and szCs inside
it; namespace declarations are stripped, "<w:rPr/>" is deleted, and an empty pPr or rPr counts as none. A
draft's paragraph keeps the firm's format when its signature occurs anywhere in the firm's examples, whatever
the role (the role only names it); an empty, unformatted paragraph with a page break always does. Styles are
invisible to it. ``serialize`` stands in for lxml's tostring (the tasks venv carries no lxml), and a test runs
strict.py itself on the same files for identical counts (tests/test_format_strict.py) with ``departures=()``.

FIVE NAMED DEPARTURES (``DEPARTURES``, on by default, each tested against strict.py on files that differ only
there). Under strict.py's letter each makes files formatted alike differ (the firm's own finals failed it,
proof 2 of #4523, 2026-12-10):

- ``numbering_by_definition``: a list paragraph's numId is read as its list's definition
  (format_numbering.py), since each file numbers its own lists.
- ``tracked_changes_dropped``: a tracked formatting change (pPrChange, rPrChange) is left out, as its id,
  author and date are the file's own.
- ``tables_apart``: a table cell's paragraph is compared only with table cells' (a memo's table of small
  cells was held against its body's paragraphs, 124 of one final's 168 offenders).
- ``run_formats_as_set``: a paragraph keeps the firm's format when its paragraph formatting occurs in the
  example and every format its word runs use occurs there with that paragraph formatting; how its words are
  split into runs is not compared (an extra run carrying a format the example uses is no offender, a run
  format the example never uses with it still is).
- ``attorney_marker_highlight``: a run's highlight is left out. It marks a blank for the attorney to fill (a
  field the record lacks, a demand's highlighted blank), never the firm's format, in every kind; the rest of
  the run's formatting is still compared.

The standard library only, as format_check.py; every part is read through format_check.part().
"""

from __future__ import annotations

import copy
import io
import re
import tomllib
import zipfile
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# stdlib ElementTree for the reason format_check.py gives; every part is read through format_check.part().
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents import format_check as fc
from packs.law_ca.documents import format_numbering as fn

_W = fc.W
STYLES = "word/styles.xml"
#: Beside a kind's kind.toml: the example files that prove the rule on the kind (``held``).
FORMAT = "format.toml"
XML_URI = "http://www.w3.org/XML/1998/namespace"
DROPPED = ("noProof", "lang", "bCs", "iCs", "szCs")
NUMBERING, TRACKED = "numbering_by_definition", "tracked_changes_dropped"
TABLES, RUN_SET = "tables_apart", "run_formats_as_set"
MARKER = "attorney_marker_highlight"
#: Where this rule departs from strict.py's letter (the module's docstring); ``()`` is strict.py exactly.
DEPARTURES: tuple[str, ...] = (NUMBERING, TRACKED, TABLES, RUN_SET, MARKER)
#: A table cell's paragraph formatting, kept apart from the body's (``tables_apart``).
IN_TABLE = "table|"
CHANGES = ("pPrChange", "rPrChange")
_NUM_ID = re.compile(r'<w:numId w:val="([^"]*)"/>')
LABEL = re.compile(r"(REQUEST|SPECIAL INTERROGATORY).*NO\.")
Sig = tuple[str, tuple[str, ...], bool]
#: A blank paragraph with a page break and nothing else: always the firm's (strict.py's ``ref`` seed).
PAGE_BREAK: Sig = ("", (), True)
_ATTR = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "\r": "&#13;", "\n": "&#10;", "\t": "&#9;"}
_TEXT = {"&": "&amp;", "<": "&lt;", ">": "&gt;", "\r": "&#13;"}
_XMLNS = re.compile(r' xmlns:\w+="[^"]+"')


def examples_named(kind_dir: Path) -> tuple[str, ...]:
    """The example files a kind names in its format.toml ([format] examples), or none when it has no file.

    Each is a fixture of the pack's tests (tests/fixtures/format/<kind>/), standing for the firm's own accepted
    documents of the kind; a test scores each against the others and must find no offender
    (tests/test_format_kinds.py), so the rule is never held to a kind whose own format it would hold."""
    try:
        raw = tomllib.loads((kind_dir / FORMAT).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return ()
    named = raw.get("format", {}).get("examples", [])
    return tuple(str(n) for n in named) if isinstance(named, list) else ()


def held(kind_dir: Path) -> bool:
    """Whether a kind's documents are held to this rule before filing: the kind names its example files. A kind that names
    none keeps the format check alone (format_check.py)."""
    return bool(examples_named(kind_dir))


def prefixes(raw: bytes) -> dict[str, str]:
    """Each namespace's prefix as the part declares it (the first, where one has two)."""
    found: dict[str, str] = {XML_URI: "xml"}
    try:
        for _event, item in ElementTree.iterparse(io.BytesIO(raw), events=("start-ns",)):
            if isinstance(item, tuple):
                found.setdefault(str(item[1]), str(item[0]))
    except ElementTree.ParseError:
        pass
    return found


def _name(tag: str, names: dict[str, str]) -> str:
    if not tag.startswith("{"):
        return tag
    uri, local = tag[1:].split("}", 1)
    prefix = names.get(uri, "")
    return f"{prefix}:{local}" if prefix else local


def _escape(text: str, table: dict[str, str]) -> str:
    return "".join(table.get(c, c) for c in text)


def serialize(el: ElementTree.Element, names: dict[str, str]) -> str:
    """``el`` as lxml writes it, with no namespace declarations and no tail: its own prefixes, its attributes
    in document order, an empty element closed as ``<x/>``."""
    attrs = "".join(f' {_name(k, names)}="{_escape(v, _ATTR)}"' for k, v in el.attrib.items())
    inner = _escape(el.text or "", _TEXT) + "".join(serialize(c, names) + _escape(c.tail or "", _TEXT) for c in el)
    tag = _name(el.tag, names)
    return f"<{tag}{attrs}>{inner}</{tag}>" if inner else f"<{tag}{attrs}/>"


def clean(el: ElementTree.Element | None, names: dict[str, str], departures: tuple[str, ...] = DEPARTURES) -> str:
    """strict.py's ``clean``: the element's string after its deletions, or "" for none or an empty one."""
    if el is None:
        return ""
    el = copy.deepcopy(el)  # the deletions never touch the document
    _drop(el, ("sectPr",))
    for x in el.iter():
        for a in [a for a in x.attrib if "rsid" in a]:
            del x.attrib[a]
    _drop(el, DROPPED + (CHANGES if TRACKED in departures else ()) + (("highlight",) if MARKER in departures else ()))
    s = _XMLNS.sub("", serialize(el, names)).replace("<w:rPr/>", "")
    return "" if s in ("<w:rPr></w:rPr>", "<w:pPr></w:pPr>", "<w:pPr/>") else s


def _drop(el: ElementTree.Element, tags: tuple[str, ...]) -> None:
    """Every descendant of ``el`` (never ``el`` itself) named in ``tags``, removed with its tail."""
    for parent in list(el.iter()):
        for child in [c for c in parent if c.tag in {f"{_W}{t}" for t in tags}]:
            parent.remove(child)


def words(el: ElementTree.Element) -> str:
    return "".join(t.text or "" for t in el.iter(f"{_W}t"))


def word_runs(p: ElementTree.Element) -> list[ElementTree.Element]:
    """Every run under the paragraph that carries words, as strict.py reads them (a text box's too)."""
    return [r for r in p.iter(f"{_W}r") if words(r).strip()]


def role(p: ElementTree.Element) -> str:
    """strict.py's name for a paragraph: blank, label, caps or text. It names; it never decides a match."""
    txt = words(p).strip()
    return "blank" if not txt else ("label" if LABEL.match(txt) else ("caps" if txt.isupper() else "text"))


def page_break(p: ElementTree.Element) -> bool:
    return any(br.get(f"{_W}type") == "page" for br in p.iter(f"{_W}br"))


def signature(
    p: ElementTree.Element,
    names: dict[str, str],
    lists: dict[str, str] | None = None,
    departures: tuple[str, ...] = DEPARTURES,
    in_table: bool = False,
) -> Sig:
    """``lists``: each numId of the paragraph's file as its list's definition (format_numbering.Numbering.keys);
    ``in_table``: the paragraph is in a table cell."""
    runs = sorted({clean(r.find(f"{_W}rPr"), names, departures) for r in word_runs(p)})
    p_pr = clean(p.find(f"{_W}pPr"), names, departures)
    if NUMBERING in departures:
        known = lists or {}
        p_pr = _NUM_ID.sub(lambda m: f'<w:numId w:val="{known.get(m.group(1), fn.NONE)}"/>', p_pr)
    if TABLES in departures and in_table:
        p_pr = IN_TABLE + p_pr
    return (p_pr, tuple(runs), page_break(p))


def fits(sig: Sig, ref: set[Sig], departures: tuple[str, ...] = DEPARTURES) -> bool:
    """Whether a paragraph keeps the firm's format: its signature is the examples' (strict.py), or, with
    ``run_formats_as_set``, its paragraph formatting is and every run format it uses occurs there with it."""
    if sig in ref:
        return True
    if RUN_SET not in departures:
        return False
    used = set(sig[1])
    seen: set[str] = set()
    for p_pr, runs, brk in ref:
        if p_pr == sig[0] and brk == sig[2]:
            seen |= set(runs)
            if used <= seen:
                return True
    return False


@dataclass
class Doc:
    root: ElementTree.Element
    names: dict[str, str]
    numbering: fn.Numbering = field(default_factory=fn.Numbering)
    _tables: set[int] | None = None

    def sig(self, p: ElementTree.Element, departures: tuple[str, ...] = DEPARTURES) -> Sig:
        if self._tables is None:
            self._tables = _in_tables(self.root)
        return signature(p, self.names, self.numbering.keys(), departures, id(p) in self._tables)


def read(data: bytes) -> Doc | None:
    """A Word file's parsed document part with its prefixes, or None when it cannot be read."""
    try:
        parts = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError):
        return None
    raw = fc.part(parts, "word/document.xml")
    root = fc.parse(raw)
    if raw is None or root is None or root.find(f"{_W}body") is None:
        return None
    return Doc(root, prefixes(raw), fn.Numbering.of(parts))


def paragraphs(doc: Doc) -> list[ElementTree.Element]:
    body = doc.root.find(f"{_W}body")
    return list(body.iter(f"{_W}p")) if body is not None else []


def reference(examples: Iterable[bytes], departures: tuple[str, ...] = DEPARTURES) -> set[Sig]:
    """Every signature in the firm's examples, and strict.py's page-break seed."""
    ref = {PAGE_BREAK}
    for data in examples:
        doc = read(data)
        ref |= {doc.sig(p, departures) for p in paragraphs(doc)} if doc is not None else set()
    return ref


def offenders(
    data: bytes, ref: set[Sig], departures: tuple[str, ...] = DEPARTURES
) -> tuple[Counter[str], dict[str, list[int]]]:
    """strict.py's output: each role's count of paragraphs whose signature the examples never have, and the
    index of each (every w:p under the body, from 0)."""
    bad: Counter[str] = Counter()
    first: dict[str, list[int]] = {}
    doc = read(data)
    if doc is None:
        return bad, first
    for i, p in enumerate(paragraphs(doc)):
        if not fits(doc.sig(p, departures), ref, departures):
            bad[role(p)] += 1
            first.setdefault(role(p), []).append(i)
    return bad, first


SAY = (
    "{count} paragraphs ({roles}) carry a paragraph or word formatting that occurs nowhere in the firm's "
    "example for this kind. Give each paragraph the whole pPr, and each run its rPr, of a paragraph of the same "
    "kind in the firm's example in examples/, copied as they are."
)


def finding(name: str, data: bytes, lib: Library) -> dict[str, Any] | None:
    """strict.py's rule on one made Word file against a library (reference.py chose it): the finding, or None."""
    bad, _first = offenders(data, lib.ref)
    if not bad:
        return None
    roles = ", ".join(f"{n} {r}" for r, n in sorted(bad.items()))
    say = SAY.format(count=sum(bad.values()), roles=roles)
    return {"file": name, "request": None, "code": fc.CODE, "rule": None, "say": say}


# -- the firm's example, as a library of its paragraphs -------------------------------------------------------


@dataclass
class Entry:
    """One shape of paragraph in the firm's example: its signature, where it sits, and its own elements."""

    sig: Sig
    role: str  # strict.py's name
    fc_role: str | None  # the format check's role (format_check.roles), None outside its walk
    in_table: bool
    p_pr: ElementTree.Element | None
    r_pr: dict[str, ElementTree.Element | None]  # each word run's rPr by its string
    usual: str  # the rPr string most of its word runs carry
    count: int = 1
    #: What the format check reads on it in its example (format_check.Para): its line spacing, and for a
    #: heading whether its words are underlined. None outside the check's walk.
    spacing: float | None = None
    underline: bool | None = None
    #: Its example's lists, so a copy points at the draft's own number for the same list (format_numbering).
    lists: fn.Numbering = field(default_factory=fn.Numbering)


@dataclass
class Library:
    ref: set[Sig]
    entries: list[Entry]
    names: dict[str, str]  # every prefix the examples declare, by namespace
    #: What the format check settles from the same examples, beside them.
    firm: fc.Firm = field(default_factory=lambda: fc.Firm({}, ()))
    #: The first example's styles part as written: what a paragraph's inherited formatting comes from.
    styles_xml: bytes | None = None


def _in_tables(root: ElementTree.Element) -> set[int]:
    return {id(p) for tbl in root.iter(f"{_W}tbl") for p in tbl.iter(f"{_W}p")}


def _fc_paras(root: ElementTree.Element, styles: fc.Styles) -> dict[int, fc.Para]:
    return {id(p): para for p, para in fc.roles(root, styles)}


def library(examples: Iterable[bytes]) -> Library:
    """The firm's example as strict.py reads it, with one element of each shape to copy from."""
    examples = list(examples)
    lib = Library({PAGE_BREAK}, [], {}, fc.firm_uses(examples))
    seen: dict[tuple[Any, ...], Entry] = {}
    for data in examples:
        doc = read(data)
        if doc is None:
            continue
        for uri, prefix in doc.names.items():
            lib.names.setdefault(uri, prefix)
        if lib.styles_xml is None:
            lib.styles_xml = fc.part(zipfile.ZipFile(io.BytesIO(data)), STYLES)
        styles = _styles(data, doc.root)
        paras, tables = _fc_paras(doc.root, styles), _in_tables(doc.root)
        for p in paragraphs(doc):
            sig = doc.sig(p)
            lib.ref.add(sig)
            para = paras.get(id(p))
            key = (sig, para.role if para else None, id(p) in tables)
            if key in seen:
                seen[key].count += 1
                continue
            runs = word_runs(p)
            strings = [clean(r.find(f"{_W}rPr"), doc.names) for r in runs]
            made = {s: r.find(f"{_W}rPr") for s, r in reversed(list(zip(strings, runs, strict=True)))}
            usual = Counter(strings).most_common(1)[0][0] if strings else ""
            seen[key] = Entry(sig, role(p), key[1], key[2], p.find(f"{_W}pPr"), made, usual)
            if para is not None:
                seen[key].spacing, seen[key].underline = para.spacing, para.underline
            seen[key].lists = doc.numbering
            lib.entries.append(seen[key])
    return lib


def _styles(data: bytes, root: ElementTree.Element) -> fc.Styles:
    """The file's styles with its numbered paragraphs' labels (format_check.of_file) for ``root``."""
    try:
        return fc.of_file(zipfile.ZipFile(io.BytesIO(data)), root)
    except (zipfile.BadZipFile, OSError):
        return fc.Styles()
