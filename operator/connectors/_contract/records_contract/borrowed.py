"""Nothing a filed Word file carries comes from the document it was built from: one reset, one refusal.

A draft is often built by starting from one of the firm's own filed documents: a form, or a finished example
from another matter. The words are rewritten; the file's hidden data is not. Word and the firm's case system
keep that data beside the words: the document properties (title, subject, author, company, a template path,
a hyperlink base), the case system's custom properties (the source matter's ids), the document variables a
form's answers are stored in, and custom XML data parts. Drafts built that way were filed carrying another
matter's case-system ids (2026-12-23), because the filing scrub (``file_marks.scrub``) removed only marks of
ours, and nothing in the drafting or filing path set the properties of a borrowed file.

The principle, not a list of names. Nothing in this job writes a custom property, a document variable or a
custom XML part into a document it files (the drafting renderer and the filing path set none; the form
builder empties them, ``smokeball_connector/form_docx.py``), so every one a filed file holds came from the
document it was built from:

* :func:`reset` removes every custom property, every document variable, the attached template, the mail-merge
  link and every custom XML part (with each relationship and content type that names one), and empties every
  describing word of the core and app properties. What stays is said, not what goes: the clock stamps and the
  revision count (:data:`KEPT_CORE`), and the program's name and the document's counts and flags
  (:data:`KEPT_APP`). A field that reads a document variable or a property (DOCVARIABLE, DOCPROPERTY) is
  locked, so it keeps showing the words it shows and never re-reads data the file no longer has. The words a
  reader sees, and every style and format part, are not touched. A file with nothing to reset comes back
  byte for byte.
* :func:`another_matter` is what refuses: a document whose hidden data names a case-system id, none of them
  the row's own matter, that shows that data in its words (a DOCVARIABLE or DOCPROPERTY field whose shown
  words are a value the hidden data holds). Its words are another matter's, visible; no scrub can fix words.
  And, after :func:`reset`, any id left in a property part that is not the row's matter (a part this reset did
  not know). The only identifiers code has to compare with are the row's own matter id: no list of the firm's
  other matters reaches the check, so "another matter" is "a case-system id that is not this one".

Stdlib only, as the whole package is; parts are read with ``safe_xml`` and changed as bytes, so every part
this does not change is copied byte for byte.
"""

from __future__ import annotations

import html
import io
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from dataclasses import field as dc_field

from records_contract import safe_xml

#: The stop code a filing holds with when a file shows another matter's data, or keeps an id of one.
CODE = "another_matter_in_file"

CORE, APP, CUSTOM = "docProps/core.xml", "docProps/app.xml", "docProps/custom.xml"
SETTINGS, SETTINGS_RELS, TYPES = "word/settings.xml", "word/_rels/settings.xml.rels", "[Content_Types].xml"
CUSTOM_XML = "customXml/"
#: The core properties that stay: when the file was made, saved and printed, and how often it was saved.
KEPT_CORE = frozenset({"created", "modified", "lastPrinted", "revision"})
#: The app properties that stay: the program that saved it and the document's own counts, flags and links.
KEPT_APP = frozenset(
    {
        "Application", "AppVersion", "DocSecurity", "ScaleCrop", "LinksUpToDate", "SharedDoc",
        "HyperlinksChanged", "HeadingPairs", "HLinks", "TotalTime", "Pages", "Words", "Characters",
        "CharactersWithSpaces", "Lines", "Paragraphs",
    }
)  # fmt: skip
#: The settings that link a file to data outside its words: a form's stored answers, its template, a merge.
LINK_SETTINGS = ("docVars", "attachedTemplate", "mailMerge")
#: The fields that read a document variable or a property.
READING_FIELDS = frozenset({"DOCVARIABLE", "DOCPROPERTY"})
#: A case-system id as the firm's system writes one: a GUID, with or without braces, any case.
CASE_ID = re.compile(r"(?i)(?<![0-9a-f-])[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?![0-9a-f-])")
#: The parts whose words a reader sees.
_STORY = re.compile(r"word/(?:document|header\d*|footer\d*|footnotes|endnotes)\.xml$")
_TEXT = re.compile(rb">([^<]+)<")
_PROPERTY = re.compile(rb"<property\b[^>]*>.*?</property>|<property\b[^>]*/>", re.S)
_REL = re.compile(rb"<Relationship\b[^>]*?/>|<Relationship\b[^>]*>.*?</Relationship>", re.S)
_TYPE_ENTRY = re.compile(rb"<Override\b[^>]*?/>")
_TOKEN = re.compile(
    rb"<w:fldChar\b[^>]*>|<w:instrText\b[^>]*>([^<]*)</w:instrText>|<w:fldSimple\b[^>]*?/>"
    rb"|<w:fldSimple\b[^>]*>|</w:fldSimple>|<w:t(?:\s[^>]*)?>([^<]*)</w:t>"
)
_KIND = re.compile(rb'w:fldCharType="(\w+)"')
_INSTR = re.compile(rb'w:instr="([^"]*)"')


def _setting(name: str) -> re.Pattern[bytes]:
    return re.compile(
        rb"<w:" + name.encode() + rb"\b[^>]*?/>|<w:" + name.encode() + rb"\b[^>]*>.*?</w:" + name.encode() + rb">", re.S
    )


_SETTINGS = [_setting(n) for n in LINK_SETTINGS]


def _blank_children(xml: bytes, kept: frozenset[str]) -> bytes:
    """Every top-level child of the part's root whose name is not in ``kept`` keeps its tag and loses its words."""
    try:
        names = {el.tag.rsplit("}", 1)[-1] for el in safe_xml.parse(xml)}
    except safe_xml.Refused:
        return xml
    for name in sorted(names - kept):
        child = re.compile(rb"(<((?:\w+:)?" + re.escape(name.encode()) + rb")(?:\s[^>]*)?>)(.*?)(</\2>)", re.S)
        xml = child.sub(lambda m: m.group(1) + _TEXT.sub(b"><", b">" + m.group(3) + b"<")[1:-1] + m.group(4), xml)
    return xml


def _drop_rels(xml: bytes, gone: "re.Pattern[bytes] | None" = None, used: bytes | None = None) -> bytes:
    """A relationships part without each relationship that targets a custom XML part, or (``used``: the part
    the relationships belong to) that the part no longer names by its id."""

    def keep(m: re.Match[bytes]) -> bytes:
        rel = m.group(0)
        target = re.search(rb'\sTarget="([^"]*)"', rel)
        if target and CUSTOM_XML.encode() in target.group(1):
            return b""
        rid = re.search(rb'\sId="([^"]*)"', rel)
        if used is not None and rid and b'"' + rid.group(1) + b'"' not in used:
            return b""
        return rel

    return _REL.sub(keep, xml)


@dataclass(frozen=True)
class Field:
    """One field that reads a document variable or a property: the part, where its tag starts, the name it
    reads, and the words it shows."""

    part: str
    at: int
    end: int
    kind: str
    reads: str
    shows: str


@dataclass
class _Open:
    """A field being read: where its opening tag is, its code so far, the words it shows so far."""

    at: int
    end: int
    code: list[str] = dc_field(default_factory=list)
    shows: list[str] = dc_field(default_factory=list)
    result: bool = False


def _text(raw: bytes) -> str:
    return html.unescape(raw.decode("utf-8", "replace"))


def _fields(part: str, xml: bytes) -> Iterator[Field]:
    """Each DOCVARIABLE or DOCPROPERTY field of one story part, complex or simple, outermost and nested alike."""
    open_: list[_Open] = []
    simple: list[_Open] = []
    for m in _TOKEN.finditer(xml):
        tag = m.group(0)
        if tag.startswith(b"<w:fldChar"):
            kind = _KIND.search(tag)
            what = kind.group(1) if kind else b""
            if what == b"begin":
                open_.append(_Open(m.start(), m.end()))
            elif what == b"separate" and open_:
                open_[-1].result = True
            elif what == b"end" and open_:
                yield from _field(part, open_.pop())
        elif tag.startswith(b"<w:instrText"):
            if open_ and not open_[-1].result:
                open_[-1].code.append(_text(m.group(1)))
        elif tag.startswith(b"<w:fldSimple"):
            instr = _INSTR.search(tag)
            f = _Open(m.start(), m.end(), [_text(instr.group(1))] if instr else [], result=True)
            if tag.endswith(b"/>"):
                yield from _field(part, f)
            else:
                simple.append(f)
        elif tag == b"</w:fldSimple>" and simple:
            yield from _field(part, simple.pop())
        elif m.group(2) is not None:
            for f in [*open_, *simple]:
                if f.result:
                    f.shows.append(_text(m.group(2)))


def _field(part: str, f: _Open) -> Iterator[Field]:
    words = " ".join(f.code).replace('"', " ").split()
    if words and words[0].upper() in READING_FIELDS:
        reads = words[1] if len(words) > 1 else ""
        yield Field(part, f.at, f.end, words[0].upper(), reads, "".join(f.shows))


def _lock(xml: bytes, fields: list[Field]) -> bytes:
    """Each field's opening tag with ``w:fldLock`` set, so Word never re-reads the data it named."""
    for f in sorted(fields, key=lambda f: f.at, reverse=True):
        tag = xml[f.at : f.end]
        if b"w:fldLock=" in tag:
            continue
        cut = len(tag) - (2 if tag.endswith(b"/>") else 1)
        xml = xml[: f.at] + tag[:cut].rstrip() + b' w:fldLock="1"' + tag[cut:] + xml[f.end :]
    return xml


def _reset_part(name: str, xml: bytes) -> bytes | None:
    """The part as filed, or None when it goes."""
    if name.startswith(CUSTOM_XML):
        return None
    if name == CORE:
        return _blank_children(xml, KEPT_CORE)
    if name == APP:
        return _blank_children(xml, KEPT_APP)
    if name == CUSTOM:
        return _PROPERTY.sub(b"", xml)
    if name == SETTINGS:
        for pattern in _SETTINGS:
            xml = pattern.sub(b"", xml)
        return xml
    if name == TYPES:
        return _TYPE_ENTRY.sub(lambda m: b"" if b'PartName="/' + CUSTOM_XML.encode() in m.group(0) else m.group(0), xml)
    if name.endswith(".rels") and name != SETTINGS_RELS:
        return _drop_rels(xml)
    if _STORY.match(name):
        return _lock(xml, list(_fields(name, xml)))
    return xml


def reset(data: bytes) -> bytes:
    """The Word file with nothing of the document it was built from left in its hidden data; the same bytes
    when there is nothing to reset, or when the bytes are not a readable zip. Every other part is copied byte
    for byte, in its order."""
    try:
        src = zipfile.ZipFile(io.BytesIO(data))
        infos = src.infolist()
        parts = {i.filename: src.read(i.filename) for i in infos}
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError):
        return data
    if "word/document.xml" not in parts:
        return data
    fixed = {n: _reset_part(n, b) if n.endswith((".xml", ".rels")) else b for n, b in parts.items()}
    if SETTINGS_RELS in fixed and fixed[SETTINGS_RELS] is not None:
        fixed[SETTINGS_RELS] = _drop_rels(fixed[SETTINGS_RELS] or b"", used=fixed.get(SETTINGS) or b"")
    if all(fixed[n] == parts[n] for n in parts):
        return data
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for info in infos:
            part = fixed[info.filename]
            if part is not None:
                out.writestr(info, part, compress_type=info.compress_type)
    return buf.getvalue()


def _texts(el: safe_xml.Element) -> list[str]:
    return [(e.text or "").strip() for e in el.iter() if (e.text or "").strip()]


def _hidden(parts: dict[str, bytes]) -> list[str]:
    """Every value the file's hidden data holds: its describing properties (not a kept stamp or count), its
    custom properties, document variables and custom XML data."""
    out: list[str] = []
    for name, xml in parts.items():
        kept = {CORE: KEPT_CORE, APP: KEPT_APP}.get(name, frozenset())
        try:
            if name in (CORE, APP, CUSTOM) or name.startswith(CUSTOM_XML):
                root = safe_xml.parse(xml)
                out += [t for el in root if el.tag.rsplit("}", 1)[-1] not in kept for t in _texts(el)]
            elif name == SETTINGS:
                out += [
                    v
                    for el in safe_xml.parse(xml).iter()
                    if el.tag.endswith("}docVar")
                    for k, v in el.attrib.items()
                    if k.endswith("}val") and v.strip()
                ]
        except safe_xml.Refused:
            continue
    return [v.strip() for v in out if v.strip()]


def _parts_of(data: bytes) -> dict[str, bytes]:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        return {n: z.read(n) for n in z.namelist() if n.endswith(".xml")}
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError):
        return {}


def _fold(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def another_matter(data: bytes, matter: str) -> list[str]:
    """Why this Word file shows or keeps another matter's data, one plain line each; [] when it does not, when
    the row names no matter, or when the bytes are not a Word file. ``data``: the file as the lead made it,
    before the filing scrub."""
    own = matter.strip().strip("{}").casefold()
    parts = _parts_of(data)
    if not own or "word/document.xml" not in parts:
        return []
    out: list[str] = []
    hidden = _hidden(parts)
    ids = {m.group(0).casefold() for v in hidden for m in CASE_ID.finditer(v)}
    if ids and own not in ids:
        values = {_fold(v) for v in hidden}
        for name, xml in parts.items():
            if _STORY.match(name):
                out += [
                    f"{name}: a {f.kind} field shows {f.reads or 'a value'} from the document it was built from"
                    for f in _fields(name, xml)
                    if _fold(f.shows) and _fold(f.shows) in values
                ]
    after = _parts_of(reset(data))
    left = {m.group(0).casefold() for v in _hidden(after) for m in CASE_ID.finditer(v)} - {own}
    out += [
        f"a case-system id that is not this matter's is left in the file's properties: {i[:8]}..." for i in sorted(left)
    ]
    return out


__all__ = ["CASE_ID", "CODE", "KEPT_APP", "KEPT_CORE", "LINK_SETTINGS", "READING_FIELDS", "another_matter", "reset"]
