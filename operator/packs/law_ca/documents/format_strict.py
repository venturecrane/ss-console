"""The proof's strict rule, ported: every paragraph's whole formatting occurs, as written, in the firm's example.

WHY (2026-12-10). The $0 proof on the firm's propounded sets scored every drafted set with a script of its
own (strict.py, on the workspace), and the firm's accepted hand-corrected sets score 0 on it. That rule is a
second gate before filing (documents/job.py, documents/revise/flow.py), beside the spacing and underline check
(format_check.py), and the writer (format_apply.py) copies the firm's own elements so a draft meets both by
construction. A kind is held to it when its format.toml names its example files (``held``): no kind is named
in code, and a test proves each named example passes both checks (tests/test_format_kinds.py).

THE RULE, as strict.py has it. Every w:p under the body counts, table cells and text boxes included. A
paragraph's signature is (its pPr as a string, the sorted set of the rPr strings of its runs that carry words,
whether it holds a page break). Each string is the element serialized the way lxml does, after deleting any
sectPr inside it, every attribute whose name holds "rsid", and every noProof, lang, bCs, iCs and szCs inside
it; namespace declarations are stripped, "<w:rPr/>" is deleted, and an empty pPr or rPr counts as none. A
draft's paragraph keeps the firm's format when its signature occurs anywhere in the firm's examples, whatever
the role (the role only names it); an empty, unformatted paragraph with a page break always does. Styles are
invisible to it. ``serialize`` stands in for lxml's tostring (the jobs venv carries no lxml), and a test runs
strict.py itself on the same files for identical counts (tests/test_format_strict.py) with ``departures=()``.

FOUR NAMED DEPARTURES (``DEPARTURES``, on by default, each tested against strict.py on files that differ only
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

The standard library only, as format_check.py; every part is read through format_check.part().
"""

from __future__ import annotations

import copy
import io
import re
import tomllib
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# stdlib ElementTree for the reason format_check.py gives; every part is read through format_check.part().
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents import subkinds
from packs.law_ca.documents import format_check as fc
from packs.law_ca.documents import format_numbering as fn

_W = fc.W
#: Beside a kind's kind.toml: the example files that prove the rule on the kind (``held``).
FORMAT = "format.toml"
#: A document of a held kind with no example of its own kind of set among the firm's (``Examples``): written
#: and checked by the format check alone, and recorded in the step's result under this code, never a hold.
NO_EXAMPLE_OF_ITS_TYPE = "format_no_example_of_its_type"
XML_URI = "http://www.w3.org/XML/1998/namespace"
DROPPED = ("noProof", "lang", "bCs", "iCs", "szCs")
NUMBERING, TRACKED = "numbering_by_definition", "tracked_changes_dropped"
TABLES, RUN_SET = "tables_apart", "run_formats_as_set"
#: Where this rule departs from strict.py's letter (the module's docstring); ``()`` is strict.py exactly.
DEPARTURES: tuple[str, ...] = (NUMBERING, TRACKED, TABLES, RUN_SET)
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
    """Whether a kind's drafts are written as copies of the firm's paragraphs and held to this rule before
    filing (documents/job.py, documents/revise/flow.py): the kind names its example files. A kind that names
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
    _drop(el, DROPPED + (CHANGES if TRACKED in departures else ()))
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


def readable(examples: Iterable[bytes]) -> bool:
    """Whether any of the firm's examples is a Word file code can read: none means no reference, so no copy
    and no gate (a reference of the page-break seed alone would hold every paragraph)."""
    return any(read(data) is not None for data in examples)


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


#: The kind of set a Word file is, from its own request labels (subkinds.py); None for one that names none.
subkind = subkinds.of


class Examples:
    """The firm's readable examples grouped by their kind of set (``subkind``), and one copy library for each
    group, made when first asked for.

    WHY (2026-12-10, the proof of #4523). strict.py is run per kind of set, one example file per set type; a
    reference pooled over every type lets one type's formatting pass in another, and the writer copy a
    paragraph from another type's example. A document is held to, and copied from, the examples of its own
    kind of set only; with none, the format check alone (``NO_EXAMPLE_OF_ITS_TYPE``)."""

    def __init__(self, examples: Iterable[bytes]) -> None:
        self.by: dict[str | None, list[bytes]] = {}
        for data in examples:
            if read(data) is not None:
                self.by.setdefault(subkind(data), []).append(data)
        self._libs: dict[str | None, Library] = {}

    def library(self, data: bytes) -> Library | None:
        """The copy library of the examples of ``data``'s own kind of set, else of those that name none
        (subkinds.group_for, the falling order both routes take), or None when the firm has neither."""
        kind = subkinds.group_for(subkind(data), self.by)
        if kind is False:
            return None
        if kind not in self._libs:
            self._libs[kind] = library(self.by[kind])
        return self._libs[kind]


def fallbacks(documents: list[dict[str, Any]], read_doc: Any, examples: list[bytes]) -> list[dict[str, Any]]:
    """Each made Word file with no example of its own kind of set (``NO_EXAMPLE_OF_ITS_TYPE``): the record of
    the documents the rule did not write or check, for a held kind's step result."""
    if not readable(examples):
        return []
    pools = Examples(examples)
    return [
        {"file": str(d["name"]), "code": NO_EXAMPLE_OF_ITS_TYPE}
        for d in documents
        if str(d.get("name", "")).lower().endswith(".docx") and pools.library(read_doc(d)) is None
    ]


def document_findings(documents: list[dict[str, Any]], read_doc: Any, examples: list[bytes]) -> list[dict[str, Any]]:
    """strict.py's rule on every made Word file, against the examples of its own kind of set, one finding per
    file it fails; ``read_doc(ref)`` gives bytes. A file with no example of its kind is the format check's."""
    if not readable(examples):
        return []  # no example code can read: nothing to hold a draft to, as the format check
    pools = Examples(examples)
    out = []
    for d in documents:
        if not str(d.get("name", "")).lower().endswith(".docx"):
            continue
        data = read_doc(d)
        lib = pools.library(data)
        if lib is None:
            continue  # recorded by ``fallbacks``; the format check reads it
        bad, _first = offenders(data, lib.ref)
        if bad:
            roles = ", ".join(f"{n} {r}" for r, n in sorted(bad.items()))
            say = SAY.format(count=sum(bad.values()), roles=roles)
            out.append({"file": str(d["name"]), "request": None, "code": fc.CODE, "rule": None, "say": say})
    return out


# -- writing: each paragraph becomes a copy of the firm's own -------------------------------------------------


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
    #: What the format check settles from the same examples, which the writer meets too (``_by_role``).
    firm: fc.Firm = field(default_factory=lambda: fc.Firm({}, ()))


def _in_tables(root: ElementTree.Element) -> set[int]:
    return {id(p) for tbl in root.iter(f"{_W}tbl") for p in tbl.iter(f"{_W}p")}


def _fc_paras(root: ElementTree.Element, styles: fc.Styles) -> dict[int, fc.Para]:
    return {id(p): para for p, para in fc.roles(root, styles)}


def _fc_roles(root: ElementTree.Element, styles: fc.Styles) -> dict[int, str]:
    return {k: para.role for k, para in _fc_paras(root, styles).items()}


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
        styles = _styles(data)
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


def _styles(data: bytes) -> fc.Styles:
    try:
        return fc.styles_of(fc.parse(fc.part(zipfile.ZipFile(io.BytesIO(data)), "word/styles.xml")))
    except (zipfile.BadZipFile, OSError):
        return fc.Styles()


def assign(values: list[str], wanted: tuple[str, ...], usual: str) -> list[str] | None:
    """Each word run's rPr string so that together they are exactly ``wanted``: a run already one of them keeps
    it, the others take a missing one, then the usual one. None when it cannot be done."""
    if len(values) < len(wanted) or (values and not wanted):
        return None
    out: list[str | None] = [v if v in wanted else None for v in values]
    missing = [w for w in wanted if w not in out]
    filled = [v if v is not None else (missing.pop(0) if missing else usual) for v in out]
    for want in list(missing):
        counts = Counter(filled)
        at = next((i for i, v in enumerate(filled) if counts[v] > 1), None)
        if at is None:
            return None
        filled[at] = want
        missing.remove(want)
    return filled if set(filled) == set(wanted) else None


def _named_styles(el: ElementTree.Element | None) -> list[str]:
    if el is None:
        return []
    return [s.get(f"{_W}val") or "" for s in el.iter() if s.tag in (f"{_W}pStyle", f"{_W}rStyle")]


def _usable(entry: Entry, styles: fc.Styles) -> bool:
    """Every style the entry's elements name is one the draft defines (Word would drop an unknown one)."""
    named = _named_styles(entry.p_pr) + [n for el in entry.r_pr.values() for n in _named_styles(el)]
    return all(n in styles.by_id for n in named)


def _choose(
    p: ElementTree.Element,
    values: list[str],
    mine: tuple[str, str | None, bool],
    lib: Library,
    styles: fc.Styles,
    only: Callable[[Entry], bool] | None = None,
) -> tuple[Entry, list[str]] | None:
    """The firm paragraph to copy: strict.py's own name first, then the format check's role, then table or not,
    then the fewest word runs to change, then the most used. ``only``: the entries it may be."""
    best: tuple[tuple[Any, ...], Entry, list[str]] | None = None
    for i, entry in enumerate(lib.entries):
        if entry.sig[2] != page_break(p) or not _usable(entry, styles) or (only is not None and not only(entry)):
            continue
        if TABLES in DEPARTURES and entry.in_table != mine[2]:
            continue  # a table cell is copied only from a table cell, a body paragraph only from the body
        got = assign(values, entry.sig[1], entry.usual)
        if got is None:
            continue
        changes = sum(a != b for a, b in zip(values, got, strict=True))
        rank = (entry.role != mine[0], entry.fc_role != mine[1], entry.in_table != mine[2], changes, -entry.count, i)
        if best is None or rank < best[0]:
            best = (rank, entry, got)
    return None if best is None else (best[1], best[2])


def _copy_p_pr(p: ElementTree.Element, made: ElementTree.Element | None) -> None:
    """``p``'s pPr made a verbatim copy of ``made`` (or none), keeping only its own section break."""
    old = p.find(f"{_W}pPr")
    section = old.find(f"{_W}sectPr") if old is not None else None
    if old is not None:
        p.remove(old)
    new = copy.deepcopy(made) if made is not None else ElementTree.Element(f"{_W}pPr")
    for theirs in new.findall(f"{_W}sectPr"):
        new.remove(theirs)  # never the example's section break
    _drop(new, CHANGES)  # never the example's tracked changes: their author and date are the firm's own
    if section is not None:
        at = next((i for i, c in enumerate(new) if c.tag in (f"{_W}pPrChange",)), len(new))
        new.insert(at, section)
    if len(new) or new.attrib:
        p.insert(0, new)


def _copy_r_pr(r: ElementTree.Element, made: ElementTree.Element | None) -> None:
    old = r.find(f"{_W}rPr")
    if old is not None:
        r.remove(old)
    if made is not None:
        made = copy.deepcopy(made)
        _drop(made, CHANGES)
        r.insert(0, made)


def _lift_break(p: ElementTree.Element, parent: ElementTree.Element) -> bool:
    """A page break that shares its paragraph with words, moved into an empty paragraph of its own beside it
    (strict.py's always-allowed shape): True when moved. A break inside a run with words is left."""
    breaks = [r for r in p if r.tag == f"{_W}r" and page_break(r) and not words(r).strip()]
    if not breaks or any(page_break(r) for r in word_runs(p)):
        return False
    first_word = next((i for i, c in enumerate(p) if c in word_runs(p)), len(p))
    before = list(p).index(breaks[0]) < first_word
    own = ElementTree.Element(f"{_W}p")
    for r in breaks:
        p.remove(r)
        own.append(r)
    at = list(parent).index(p)
    parent.insert(at if before else at + 1, own)
    return True


def write(
    root: ElementTree.Element,
    names: dict[str, str],
    styles: fc.Styles,
    lib: Library,
    mine: fn.Numbering | None = None,
) -> bool:
    """Make every paragraph strict.py would count a copy of the firm's: its whole pPr and each word run's rPr
    taken verbatim from the chosen paragraph of the firm's example, but for a list's number, which is the
    draft's own for the same list (``mine``, the draft's numbering, added to where it has none like it).
    Words never change. True when anything changed. A paragraph holding another (a text box) is left."""
    mine = mine if mine is not None else fn.Numbering()
    changed = False
    roles, tables = _fc_roles(root, styles), _in_tables(root)
    parents = {id(c): parent for parent in root.iter() for c in parent}
    for p in list(paragraphs(Doc(root, names))):
        if any(inner is not p for inner in p.iter(f"{_W}p")) or fits(_sig(p, names, mine, tables), lib.ref):
            continue
        runs = word_runs(p)
        if page_break(p) and not runs:
            _copy_p_pr(p, None)  # strict.py's page-break paragraph: nothing else on it
            changed = True
            continue
        if page_break(p) and id(p) in parents and _lift_break(p, parents[id(p)]):
            changed = True
            if fits(_sig(p, names, mine, tables), lib.ref):
                continue
        values = [clean(r.find(f"{_W}rPr"), names) for r in runs]
        found = _choose(p, values, (role(p), roles.get(id(p)), id(p) in tables), lib, styles)
        if found is None:
            continue  # nothing of the firm's fits: the check holds it
        _copy(p, runs, *found, mine)
        changed = True
    return _by_role(root, names, styles, lib, mine) or changed


def _sig(p: ElementTree.Element, names: dict[str, str], mine: fn.Numbering, tables: set[int]) -> Sig:
    return signature(p, names, mine.keys(), DEPARTURES, id(p) in tables)


def _copy(
    p: ElementTree.Element, runs: list[ElementTree.Element], entry: Entry, got: list[str], mine: fn.Numbering
) -> None:
    _copy_p_pr(p, entry.p_pr)
    fn.remap(p.find(f"{_W}pPr"), entry.lists, mine)  # never the example's own list number
    for r, value in zip(runs, got, strict=True):
        _copy_r_pr(r, entry.r_pr[value])


def _settled_in(entry: Entry, fc_role: str, firm: fc.Firm) -> bool:
    """A firm paragraph of the role that carries every value the examples settle for it."""
    have = {fc.SPACING: entry.spacing, fc.UNDERLINE: entry.underline}
    return entry.fc_role == fc_role and all(
        have[prop] == firm.settled[(fc_role, prop)] for prop in have if (fc_role, prop) in firm.settled
    )


def _by_role(
    root: ElementTree.Element, names: dict[str, str], styles: fc.Styles, lib: Library, numbering: fn.Numbering
) -> bool:
    """Where the format check would still hold the draft (a role spaced or underlined unlike what the firm's
    examples settle, format_check.off), each paragraph it reads there copied again from a firm paragraph of
    the same role that carries the settled value. Only such a role is touched, and only the paragraphs
    format_apply would write: every one of a role read paragraph by paragraph, else those carrying the
    draft's own usual value. The copy is the firm's own, so strict.py's rule still holds; a paragraph no firm
    paragraph of its role fits is left for the check. True when anything changed."""
    walked = fc.roles(root, styles)
    off = fc.off([para for _p, para in walked], lib.firm)  # the check's own comparison
    if not off:
        return False
    changed = False
    tables = _in_tables(root)
    for fc_role, prop in off:
        want = lib.firm.settled[(fc_role, prop)]
        members = [(p, para) for p, para in walked if para.role == fc_role]
        values = [para.spacing if prop == fc.SPACING else para.underline for _p, para in members]
        usual = None if fc_role in fc.STRICT else fc.majority(Counter(values))
        for (p, para), value in zip(members, values, strict=True):
            if value == want or (usual is not None and value != usual) or any(i is not p for i in p.iter(f"{_W}p")):
                continue
            runs = word_runs(p)
            rprs = [clean(r.find(f"{_W}rPr"), names) for r in runs]
            mine = (role(p), fc_role, id(p) in tables)
            found = _choose(p, rprs, mine, lib, styles, lambda e, r=fc_role: _settled_in(e, r, lib.firm))
            if found is not None:
                _copy(p, runs, *found, numbering)
                changed = True
            elif RUN_SET in DEPARTURES:
                changed |= _copy_layout(p, runs, rprs, mine, lib, styles, fc_role, numbering)
    return changed


def _copy_layout(
    p: ElementTree.Element,
    runs: list[ElementTree.Element],
    rprs: list[str],
    mine: tuple[str, str | None, bool],
    lib: Library,
    styles: fc.Styles,
    fc_role: str,
    numbering: fn.Numbering,
) -> bool:
    """A paragraph no firm paragraph of its role matches run for run (proof 3 of #4523: the firm's body
    paragraphs carry a bold lead-in and a plain run, the draft's one plain run, so ``_choose`` found none and the
    check held 9 to 13 body paragraphs of 13 drafts): the role's settled paragraph formatting copied, and each
    word run keeping a format the firm uses with that paragraph formatting, else taking its usual one. Under
    ``run_formats_as_set`` the result is the firm's by construction. True when copied."""
    fits_role = [
        e
        for e in lib.entries
        if _settled_in(e, fc_role, lib.firm)
        and e.sig[2] == page_break(p)
        and e.in_table == mine[2]
        and (e.sig[1] or not runs)
        and _usable(e, styles)
    ]
    if not fits_role:
        return False
    entry = max(fits_role, key=lambda e: e.count)
    used = _formats_with(lib, entry.sig[0])
    _copy_p_pr(p, entry.p_pr)
    fn.remap(p.find(f"{_W}pPr"), entry.lists, numbering)
    for r, value in zip(runs, rprs, strict=True):
        if value not in used:
            _copy_r_pr(r, entry.r_pr.get(entry.usual))
    return True


def _formats_with(lib: Library, p_pr: str) -> set[str]:
    """Every run format the firm's examples use with this paragraph formatting."""
    return {s for e in lib.entries if e.sig[0] == p_pr for s in e.sig[1]}
