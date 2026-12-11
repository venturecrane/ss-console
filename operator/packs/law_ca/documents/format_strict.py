"""The proof's strict rule, ported: every paragraph's whole formatting occurs, as written, in the firm's example.

WHY (2026-12-10). The $0 proof on the firm's propounded sets scored every drafted set with a script of its
own (strict.py, on the workspace), and the firm's accepted hand-corrected sets score 0 on it. That rule is the
second gate before filing (documents/job.py), beside the role check (format_signature.py), and the writer
(format_apply.py) copies the firm's own elements so a draft meets it by construction.

THE RULE, as strict.py has it. Every w:p under the body counts, table cells and text boxes included. A
paragraph's signature is (its pPr as a string, the sorted set of the rPr strings of its runs that carry words,
whether it holds a page break). Each string is the element serialized the way lxml does, after deleting any
sectPr inside it, every attribute whose name holds "rsid", and every noProof, lang, bCs, iCs and szCs inside
it; namespace declarations are stripped, "<w:rPr/>" is deleted, and an empty pPr or rPr counts as none. A
draft's paragraph keeps the firm's format when its signature occurs anywhere in the firm's examples, whatever
the role (the role only names it); an empty, unformatted paragraph with a page break always does. Styles are
invisible to it. ``serialize`` stands in for lxml's tostring (the jobs venv carries no lxml), and a test runs
strict.py itself on the same files for identical counts (tests/test_format_strict.py) with ``departures=()``.

TWO NAMED DEPARTURES, which the writer's list fix needs (``DEPARTURES``, on by default, each tested against
strict.py on files that differ only there). ``numbering_by_definition``: a list paragraph's numId is read as
its list's definition (format_numbering.py), since each file numbers its own lists and the writer gives a
copied list paragraph the draft's own number for the example's list. ``tracked_changes_dropped``: a tracked
formatting change (pPrChange, rPrChange) is left out, as its id, author and date are the file's own and the
writer never copies one into a draft.

The standard library only, as format_check.py; every part is read through format_check.part().
"""

from __future__ import annotations

import copy
import io
import re
import zipfile
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

# stdlib ElementTree for the reason format_check.py gives; every part is read through format_check.part().
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents import format_check as fc
from packs.law_ca.documents import format_numbering as fn

_W = fc.W
#: The kinds held to this rule, where the firm's accepted documents are proven to pass it (its sets, 0 of 8
#: held); every other kind keeps the format check alone (format_check.py).
KINDS = ("discovery_set",)
XML_URI = "http://www.w3.org/XML/1998/namespace"
DROPPED = ("noProof", "lang", "bCs", "iCs", "szCs")
NUMBERING, TRACKED = "numbering_by_definition", "tracked_changes_dropped"
#: Where this rule departs from strict.py's letter (the module's docstring); ``()`` is strict.py exactly.
DEPARTURES: tuple[str, ...] = (NUMBERING, TRACKED)
CHANGES = ("pPrChange", "rPrChange")
_NUM_ID = re.compile(r'<w:numId w:val="([^"]*)"/>')
LABEL = re.compile(r"(REQUEST|SPECIAL INTERROGATORY).*NO\.")
Sig = tuple[str, tuple[str, ...], bool]
#: A blank paragraph with a page break and nothing else: always the firm's (strict.py's ``ref`` seed).
PAGE_BREAK: Sig = ("", (), True)
_ATTR = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "\r": "&#13;", "\n": "&#10;", "\t": "&#9;"}
_TEXT = {"&": "&amp;", "<": "&lt;", ">": "&gt;", "\r": "&#13;"}
_XMLNS = re.compile(r' xmlns:\w+="[^"]+"')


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
) -> Sig:
    """``lists``: each numId of the paragraph's file as its list's definition (format_numbering.Numbering.keys)."""
    runs = sorted({clean(r.find(f"{_W}rPr"), names, departures) for r in word_runs(p)})
    p_pr = clean(p.find(f"{_W}pPr"), names, departures)
    if NUMBERING in departures:
        known = lists or {}
        p_pr = _NUM_ID.sub(lambda m: f'<w:numId w:val="{known.get(m.group(1), fn.NONE)}"/>', p_pr)
    return (p_pr, tuple(runs), page_break(p))


@dataclass
class Doc:
    root: ElementTree.Element
    names: dict[str, str]
    numbering: fn.Numbering = field(default_factory=fn.Numbering)

    def sig(self, p: ElementTree.Element, departures: tuple[str, ...] = DEPARTURES) -> Sig:
        return signature(p, self.names, self.numbering.keys(), departures)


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
        if doc.sig(p, departures) not in ref:
            bad[role(p)] += 1
            first.setdefault(role(p), []).append(i)
    return bad, first


SAY = (
    "{count} paragraphs ({roles}) carry a paragraph or word formatting that occurs nowhere in the firm's "
    "example for this kind. Give each paragraph the whole pPr, and each run its rPr, of a paragraph of the same "
    "kind in the firm's example in examples/, copied as they are."
)


def document_findings(documents: list[dict[str, Any]], read_doc: Any, examples: list[bytes]) -> list[dict[str, Any]]:
    """strict.py's rule on every made Word file, one finding per file it fails; ``read_doc(ref)`` gives bytes."""
    if not examples:
        return []
    ref = reference(examples)
    out = []
    for d in documents:
        if not str(d.get("name", "")).lower().endswith(".docx"):
            continue
        bad, _first = offenders(read_doc(d), ref)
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
    #: Its example's lists, so a copy points at the draft's own number for the same list (format_numbering).
    lists: fn.Numbering = field(default_factory=fn.Numbering)


@dataclass
class Library:
    ref: set[Sig]
    entries: list[Entry]
    names: dict[str, str]  # every prefix the examples declare, by namespace


def _in_tables(root: ElementTree.Element) -> set[int]:
    return {id(p) for tbl in root.iter(f"{_W}tbl") for p in tbl.iter(f"{_W}p")}


def _fc_roles(root: ElementTree.Element, styles: fc.Styles) -> dict[int, str]:
    return {id(p): para.role for p, para in fc.roles(root, styles)}


def library(examples: Iterable[bytes]) -> Library:
    """The firm's example as strict.py reads it, with one element of each shape to copy from."""
    lib = Library({PAGE_BREAK}, [], {})
    seen: dict[tuple[Any, ...], Entry] = {}
    for data in examples:
        doc = read(data)
        if doc is None:
            continue
        for uri, prefix in doc.names.items():
            lib.names.setdefault(uri, prefix)
        styles = _styles(data)
        roles, tables = _fc_roles(doc.root, styles), _in_tables(doc.root)
        for p in paragraphs(doc):
            sig = doc.sig(p)
            lib.ref.add(sig)
            key = (sig, roles.get(id(p)), id(p) in tables)
            if key in seen:
                seen[key].count += 1
                continue
            runs = word_runs(p)
            strings = [clean(r.find(f"{_W}rPr"), doc.names) for r in runs]
            made = {s: r.find(f"{_W}rPr") for s, r in reversed(list(zip(strings, runs, strict=True)))}
            usual = Counter(strings).most_common(1)[0][0] if strings else ""
            seen[key] = Entry(sig, role(p), key[1], key[2], p.find(f"{_W}pPr"), made, usual, lists=doc.numbering)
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
    p: ElementTree.Element, values: list[str], mine: tuple[str, str | None, bool], lib: Library, styles: fc.Styles
) -> tuple[Entry, list[str]] | None:
    """The firm paragraph to copy: strict.py's own name first, then the format check's role, then table or not,
    then the fewest word runs to change, then the most used."""
    best: tuple[tuple[Any, ...], Entry, list[str]] | None = None
    for i, entry in enumerate(lib.entries):
        if entry.sig[2] != page_break(p) or not _usable(entry, styles):
            continue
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
        if any(inner is not p for inner in p.iter(f"{_W}p")) or signature(p, names, mine.keys()) in lib.ref:
            continue
        runs = word_runs(p)
        if page_break(p) and not runs:
            _copy_p_pr(p, None)  # strict.py's page-break paragraph: nothing else on it
            changed = True
            continue
        if page_break(p) and id(p) in parents and _lift_break(p, parents[id(p)]):
            changed = True
            if signature(p, names, mine.keys()) in lib.ref:
                continue
        values = [clean(r.find(f"{_W}rPr"), names) for r in runs]
        found = _choose(p, values, (role(p), roles.get(id(p)), id(p) in tables), lib, styles)
        if found is None:
            continue  # nothing of the firm's fits: the check holds it
        entry, got = found
        _copy_p_pr(p, entry.p_pr)
        fn.remap(p.find(f"{_W}pPr"), entry.lists, mine)  # never the example's own list number
        for r, value in zip(runs, got, strict=True):
            _copy_r_pr(r, entry.r_pr[value])
        changed = True
    return changed
