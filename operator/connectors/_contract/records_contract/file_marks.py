"""No mark of ours inside a Word file or an Excel workbook a lane files: one check, one scrub, every route.

A firm's document is the firm's. Nothing of ours may ride in it, in ANY part of the file, not only the words
a reader sees: shape and style names, field codes, headers and footers and the document properties travel
with the file into the firm's system and out to opposing counsel. A real brief carried "SMD Pleading Line
Numbers" as the name of its line-number box (2026-12-09), and an index of exhibits carried our file ids in
its text (#4496).

A mark is ours only in the form our own writers give it (2026-12-10: a $0 proof on 19 real files held four
for marks that were not ours, and three of seven untouched firm library examples the same way). The firm's
own automation writes GUIDs and ids into its documents (document variables, a merge field's data source,
bookmarks), and a person may be named Claude; so no broad pattern is read, only:

* our domain and handles (:data:`HANDLES`), wherever they stand;
* the old head our writers gave the names of the styles and shapes they made (:data:`OLD_NAME_HEAD`), in a
  style's or a drawn shape's name only, DrawingML and VML alike;
* the whole value of a document property our writers or their libraries write (:data:`MAKER_VALUES`);
* our ids in the words a reader sees, in the forms our writers emit them (the job's own layout record, a ULID, a sha256).

* :func:`marks_in` lists every mark: the part, where in it, and the words found.
* :func:`scrub` fixes the marks that are ours to fix without touching a word the firm reads: the document
  properties (blanked), a custom property of ours (removed), a drawn shape's name in DrawingML and in its
  VML fallback (:data:`RENAMED_SHAPES`, or the mark taken out of it), and the role styles our starter once
  named after us (:data:`RENAMED_STYLES`). A file with nothing to fix comes back byte for byte.
  :func:`scrub` also resets a Word file's hidden data (``borrowed.reset``): a draft built from another
  matter's filed document carries none of that document's properties, variables or custom XML.
* :func:`left_after_scrub` is what a filing holds on: the marks :func:`scrub` cannot fix (the document's
  words, a style's name), each one a defect in the code that made the file, held with :data:`CODE`.

An Excel workbook (a billing worksheet, a litigation list) is read in its properties and its sheet and
defined names (for our handles only: a sheet named for a person is the firm's); its cells are the firm's
data and are not read.

Used by the seat's filing (``jobs/filing.py``, every lane that files a new file or a new version) and by
the workspace route's own code check (``packs/law_ca/documents/code_checks.py``); a filled court form's
document properties are held to :func:`property_marks` too (``jobs/drafting/forms/form_fill.py``). Stdlib only, as the
whole package is; every part is read with ``safe_xml``, which expands and fetches nothing.
"""

from __future__ import annotations

import io
import json
import os
import re

import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from records_contract import borrowed, safe_xml

#: The stop code a filing holds with when a mark is left that code cannot scrub.
CODE = "internal_mark_in_file"

#: Our domain and handles: strings that exist in a file only because of us, wherever they stand (a workbook's
#: cells excepted, which are the firm's data and never read).
HANDLES = re.compile(r"(?i:smd\.services|smdurgan|venturecrane|hermes-smd)|\bSMD Services\b")

#: The role styles the renderer's starter once named after us, each with its plain name now (the renderer's
#: ``NAMED_STYLES``). A template filed from that starter still carries them, and so does every document
#: delivered on one; :func:`scrub` renames each, its id and every reference to it.
RENAMED_STYLES: dict[str, str] = {
    "SMD Body": "Document Body",
    "SMD Item Label": "Item Label",
    "SMD Item Text": "Item Text",
    "SMD Heading 1": "Document Heading 1",
    "SMD Heading 2": "Document Heading 2",
    "SMD Heading 3": "Document Heading 3",
    "SMD Caption": "Case Caption",
    "SMD Signature": "Signature Block",
}
#: The shapes our pleading paper draws, the old name each carried and its plain name now. The one home of
#: these names: ``jobs/drafting/pleading.py`` draws the new names and reads the old ones as its own paper.
#: Word saves each shape twice, as DrawingML (``wp:docPr/@name``) and as a VML fallback (``v:shape/@id``,
#: ``@alt``, ``@title``); :func:`scrub` renames both.
RENAMED_SHAPES: dict[str, str] = {
    "SMD Pleading Line Numbers": "Pleading Line Numbers",
    "SMD Pleading Left Rule 1": "Pleading Rule Left 1",
    "SMD Pleading Left Rule 2": "Pleading Rule Left 2",
    "SMD Pleading Right Rule": "Pleading Rule Right",
}
#: The head our writers gave every style and shape they named before the rename (each old name above starts
#: so; the test pins it): "SMD Body", styleId "SMDBody", "SMD Pleading Line Numbers". Read only in the name
#: of a style or a drawn shape, never in the firm's words (SMD is also a provider's or a diagnosis's letters).
OLD_NAME_HEAD = "SMD"
_OLD_NAME = re.compile(rf"^{OLD_NAME_HEAD}(?=[\s_\-]|[A-Z]|$)")

#: The whole values our writers and their libraries put in a document's properties: python-docx's and
#: openpyxl's defaults, the old workbook creator (``xlsx_io.LEGACY_OPERATOR_CREATOR``), the old starter's
#: marker and comment (``docx_format_types``), and our product and model names. A maker word is ours only as
#: the WHOLE value of a property; "Claude Price" as an author is a person.
MAKER_VALUES = re.compile(
    r"(?is:python-docx|generated by python-docx|openpyxl|microsoft excel compatible / openpyxl[\s\d.]*"
    r"|docx4j|workrunner|smd|smd operator|smd-starter-template|smd starter template\..*"
    r"|operator|the operator|claude|anthropic|hermes)"
)

#: Our own ids, in the forms our writers emit them into a document's words:
#: * a matter file as the seat laid it out for the job: :func:`laid_name` ("<file id> <name>", written by
#:   ``workrunner_adapters/seat_calls.py`` ``op_pull_matter``). An index of exhibits carried 15 of these into a
#:   firm's document (#4496). No name is guessed from the text's shape: the layout writes down every string it
#:   laid (:func:`write_layout`), and only those exact strings are held, plus a bare file id of that same job.
#:   Without the job's record, no file id or name is read at all: a firm's own GUID is the firm's.
#: * a job or ledger id: a ULID, 26 :data:`CROCKFORD` characters (``workspace_broker`` ``_ulid``, the
#:   overlay's ``shared/ids.ulid``).
#: * a sha256 as our ledgers and the filing record it: 64 lowercase hex.
CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
#: The case system's file id as the seat lays files out under it: always a 36-character lowercase canonical
#: GUID (the listing's ``id``, ``jobs/matter/pull.py`` ``target``).
SEAT_FILE_ID = re.compile(
    r"(?<![0-9A-Za-z-])[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?![0-9A-Za-z-])"
)
_ULID = r"(?=[0-9A-Z]*[A-Z])(?=[0-9A-Z]*[0-9])[0-7][0-9A-HJKMNP-TV-Z]{25}"
_OTHER_IDS = re.compile(rf"\b{_ULID}\b|\b[0-9a-f]{{64}}\b")
#: The layout record beside the folder the seat laid out: ``<folder>.laid.json``.
LAYOUT_SUFFIX = ".laid.json"


def laid_name(file_id: str, name: str) -> str:
    """A matter file's name as the seat lays it out for a workspace: "<file id> <name>"."""
    return f"{file_id} {name}"


@dataclass(frozen=True)
class Layout:
    """What one job's layout wrote: each exact laid string, and the file ids it laid them under."""

    laid: frozenset[str]
    file_ids: frozenset[str]


def layout_record(folder: Path | str) -> Path:
    """Where the layout of ``folder`` is recorded: beside it, never among the files it holds."""
    folder = Path(folder)
    return folder.with_name(folder.name + LAYOUT_SUFFIX)


def write_layout(folder: Path | str, laid: list[tuple[str, str]]) -> Path:
    """Record (file id, the exact name written) for every file laid out in ``folder``; replaced whole."""
    path = layout_record(folder)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps({"laid": [{"id": i, "name": n} for i, n in laid]}, ensure_ascii=False))
    os.replace(tmp, path)
    return path


def read_layout(folder: Path | str) -> Layout | None:
    """The layout recorded for ``folder``, or None when there is none (nothing laid out, nothing to hold)."""
    try:
        rows = json.loads(layout_record(folder).read_text(encoding="utf-8"))["laid"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    pairs = [(str(r["id"]), str(r["name"])) for r in rows if isinstance(r, dict) and "id" in r and "name" in r]
    return Layout(frozenset(n for _, n in pairs), frozenset(i for i, _ in pairs))


def our_ids(words: str, layout: Layout | None = None) -> list[str]:
    """Our ids in one paragraph's words: each exact string the job laid out (the longest at each place), a
    bare file id of the job, a ULID, a sha256."""
    found: list[str] = []
    if layout is not None:
        for m in SEAT_FILE_ID.finditer(words):
            if m.group(0) not in layout.file_ids:
                continue
            here = [n for n in layout.laid if words.startswith(n, m.start())]
            found.append(max(here, key=len) if here else m.group(0))
    return found + _hits(_OTHER_IDS, words)


#: The parts whose words a reader sees.
_TEXT_PART = re.compile(r"word/(?:document|header\d*|footer\d*|footnotes|endnotes|comments\w*)\.xml$")
#: The document properties: what the file says about who made it.
_PROPS = ("docProps/core.xml", "docProps/app.xml", "docProps/custom.xml")
_VML = "{urn:schemas-microsoft-com:vml}"
#: The attributes that name a shape we draw: DrawingML's ``docPr``/``cNvPr``, and a VML shape's own.
_SHAPE_ATTRS = frozenset({"name", "descr", "title"})
_VML_ATTRS = frozenset({"id", "alt", "title"})


@dataclass(frozen=True)
class Mark:
    part: str
    where: str
    found: str

    def line(self) -> str:
        return f"{self.part} {self.where}: {self.found!r}"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


#: A document type or entity declaration. No Office part carries one; a part that does is refused by the parser
#: (``safe_xml``: nothing is expanded or fetched) and is itself a finding, so a file built to slip past the read
#: is held, not passed.
_DECLARES_SAID = ("a DTD or entity declaration", "<!DOCTYPE or <!ENTITY")


def _hits(pattern: re.Pattern[str], value: str) -> list[str]:
    return [m.group(0) for m in pattern.finditer(value or "")]


def _ours_as_name(value: str) -> list[str]:
    """A style's or a drawn shape's name that is ours: one our writers gave (its old head) or one naming us."""
    old = _OLD_NAME.match(value or "")
    return ([old.group(0)] if old else []) + _hits(HANDLES, value)


def property_marks(value: str) -> list[str]:
    """A property value that is ours: wholly a maker value our writers put there, or one naming us."""
    text = (value or "").strip()
    return ([text] if text and MAKER_VALUES.fullmatch(text) else []) + _hits(HANDLES, text)


def _words(root: safe_xml.Element) -> list[str]:
    """The words a reader sees, one string per paragraph (``w:t`` only: a field's code is not words), each
    paragraph apart from a text box's paragraphs inside it."""
    out: list[str] = []

    def walk(el: safe_xml.Element, buf: list[str]) -> None:
        for child in el:
            tag = _local(child.tag)
            if tag == "p":
                own: list[str] = []
                walk(child, own)
                out.append("".join(own))
                continue
            if tag == "t" and child.text:
                buf.append(child.text)
            walk(child, buf)

    rest: list[str] = []
    walk(root, rest)
    return out + (["".join(rest)] if rest else [])


def _part_marks(part: str, xml: bytes, layout: Layout | None = None) -> list[Mark]:
    try:
        root = safe_xml.parse(xml)
    except safe_xml.Declares:
        return [Mark(part, *_DECLARES_SAID)]
    except safe_xml.Refused:
        return []
    out: list[Mark] = []
    if _TEXT_PART.match(part):
        out += [Mark(part, "text", f) for words in _words(root) for f in our_ids(words, layout)]
    props, styles = part in _PROPS, part == "word/styles.xml"
    for el in root.iter():
        tag, vml = _local(el.tag), el.tag.startswith(_VML)
        if el.text and el.text.strip():
            found = property_marks(el.text) if props else _hits(HANDLES, el.text)
            out += [Mark(part, f"property {tag}" if props else f"<{tag}> text", f) for f in found]
        for key, value in el.attrib.items():
            attr = _local(key)
            shape = (tag in ("docPr", "cNvPr") and attr in _SHAPE_ATTRS) or (vml and attr in _VML_ATTRS)
            style = styles and ((tag == "style" and attr == "styleId") or (tag == "name" and attr == "val"))
            if props and attr == "name":
                found = property_marks(value)
            elif shape or style:
                found = _ours_as_name(value)
            else:
                found = _hits(HANDLES, value)
            out += [Mark(part, f"@{attr} on <{tag}>", f) for f in found]
    return out


#: An Excel workbook's parts read for marks: its properties and its sheet and defined names. Its cells are the
#: firm's data (a provider named "SMD Imaging" is a provider), never read here.
_WORKBOOK_PARTS = re.compile(r"docProps/[^/]+\.xml$|xl/workbook\.xml$")


def _parts(data: bytes) -> list[tuple[str, bytes]] | None:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        names = [n for n in z.namelist() if n.endswith((".xml", ".rels"))]
        if "xl/workbook.xml" in names:
            names = [n for n in names if _WORKBOOK_PARTS.match(n)]
        return [(n, z.read(n)) for n in names]
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError):
        return None


def marks_in(data: bytes, layout: Layout | None = None) -> list[Mark]:
    """Every mark of ours in a Word file or an Excel workbook, part by part; none for bytes that are not a
    readable zip. ``layout``: the job's own layout record (:func:`read_layout`), the only source of the file
    names and ids held as ours."""
    return [m for part, xml in _parts(data) or [] for m in _part_marks(part, xml, layout)]


def is_word(name: str) -> bool:
    return str(name).lower().endswith((".docx", ".docm", ".dotx", ".dotm"))


def is_office(name: str) -> bool:
    """A Word file or an Excel workbook: what a filing checks and scrubs."""
    return is_word(name) or str(name).lower().endswith((".xlsx", ".xlsm"))


# ---- the scrub: what is ours to fix without touching a word the firm reads ---------------------------------
_CORE_FIELDS = re.compile(
    rb"<(dc:creator|cp:lastModifiedBy|dc:description|cp:keywords|dc:title|dc:subject|cp:category|cp:contentStatus)"
    rb"(\s[^>]*)?>([^<]*)</\1>"
)
_APP_FIELDS = re.compile(rb"<(Company|Manager|HyperlinkBase|Template|Application)(\s[^>]*)?>([^<]*)</\1>")
_CUSTOM_PROPERTY = re.compile(rb"<property\b[^>]*>.*?</property>", re.S)
_DRAWING_TAG = re.compile(rb"<(?:[A-Za-z0-9]+:)?(?:docPr|cNvPr)\b[^>]*?/?>")
_VML_TAG = re.compile(rb"<v:[A-Za-z]+\b[^>]*?/?>")
_ATTR = re.compile(rb'(\s(?:name|descr|title)=")([^"]*)(")')
_VML_ATTR = re.compile(rb'(\s(?:o:)?(?:id|alt|title)=")([^"]*)(")')
_ID_ATTR = re.compile(rb'\sid="(\d+)"')


def _blank_marked(xml: bytes, fields: re.Pattern[bytes]) -> bytes:
    def fix(m: re.Match[bytes]) -> bytes:
        if not property_marks(m.group(3).decode("utf-8", "replace")):
            return m.group(0)
        return b"<" + m.group(1) + (m.group(2) or b"") + b"></" + m.group(1) + b">"

    return fields.sub(fix, xml)


def _drop_marked_properties(xml: bytes) -> bytes:
    def fix(m: re.Match[bytes]) -> bytes:
        values = [v.decode("utf-8", "replace") for v in re.findall(rb">([^<]+)<", m.group(0))]
        name = re.search(rb'\sname="([^"]*)"', m.group(0))
        said = values + ([name.group(1).decode("utf-8", "replace")] if name else [])
        return b"" if any(property_marks(v) for v in said) else m.group(0)

    return _CUSTOM_PROPERTY.sub(fix, xml)


def _plain_name(value: str, shape_id: str) -> str:
    """A drawn shape's name with our mark taken out: its plain name now when it is one of ours
    (:data:`RENAMED_SHAPES`), else the name without our head or handle."""
    if value in RENAMED_SHAPES:
        return RENAMED_SHAPES[value]
    left = HANDLES.sub(" ", _OLD_NAME.sub(" ", value))
    left = re.sub(r"\s+", " ", left).strip(" -_:")
    return left or f"Shape {shape_id or 1}"


def _renamer(attrs: re.Pattern[bytes]) -> Callable[[re.Match[bytes]], bytes]:
    def fix_tag(m: re.Match[bytes]) -> bytes:
        tag = m.group(0)
        sid = _ID_ATTR.search(tag)

        def fix_attr(a: re.Match[bytes]) -> bytes:
            value = a.group(2).decode("utf-8", "replace")
            if not _ours_as_name(value):
                return a.group(0)
            new = _plain_name(value, sid.group(1).decode() if sid else "")
            return a.group(1) + new.encode("utf-8") + a.group(3)

        return attrs.sub(fix_attr, tag)

    return fix_tag


def _rename_drawings(xml: bytes) -> bytes:
    """Every shape of ours renamed, as DrawingML names it and as its VML fallback does."""
    xml = _DRAWING_TAG.sub(_renamer(_ATTR), xml)
    return _VML_TAG.sub(_renamer(_VML_ATTR), xml)


def _style_named(styles: bytes, name: str) -> bool:
    return re.search(rb'<w:name\s+w:val="' + re.escape(name.encode()) + rb'"', styles) is not None


def _style_renames(styles: bytes) -> list[tuple[bytes, bytes, bytes, bytes]]:
    """(old name, new name, old id, new id) for each old role style the file defines and whose new name it
    does not (a file that has both keeps both, and the old one is a mark left)."""
    return [
        (o.encode(), n.encode(), o.replace(" ", "").encode(), n.replace(" ", "").encode())
        for o, n in RENAMED_STYLES.items()
        if _style_named(styles, o) and not _style_named(styles, n)
    ]


def rename_styles(xml: bytes, renames: list[tuple[bytes, bytes, bytes, bytes]]) -> bytes:
    """One ``word/`` part with each old role style renamed: its name, its id and every reference by id."""
    for old, new, old_id, new_id in renames:
        xml = xml.replace(b'w:styleId="' + old_id + b'"', b'w:styleId="' + new_id + b'"')
        xml = xml.replace(b'w:val="' + old_id + b'"', b'w:val="' + new_id + b'"')
        xml = re.sub(rb'(<w:name\s+w:val=")' + re.escape(old) + rb'(")', rb"\g<1>" + new + rb"\g<2>", xml)
    return xml


def _scrub_part(part: str, xml: bytes) -> bytes:
    if part == "docProps/core.xml":
        return _blank_marked(xml, _CORE_FIELDS)
    if part == "docProps/app.xml":
        return _blank_marked(xml, _APP_FIELDS)
    if part == "docProps/custom.xml":
        return _drop_marked_properties(xml)
    if part.startswith("word/") and (b"docPr" in xml or b"cNvPr" in xml or b"<v:" in xml):
        return _rename_drawings(xml)
    return xml


def scrub(data: bytes) -> bytes:
    """The file as it is filed: every mark of ours that code can fix fixed (:func:`scrub_ours`), and a Word
    file's hidden data reset (``borrowed.reset``: nothing of the document it was built from, another matter's
    properties, document variables and custom XML among it); the same bytes when there is nothing to fix, or
    when the bytes are not a readable Office file."""
    return borrowed.reset(scrub_ours(data))


def scrub_ours(data: bytes) -> bytes:
    """The file with every mark of ours that code can fix fixed; the same bytes when there is none, or when
    the bytes are not a readable Word file. Every other part is copied byte for byte, in its order. Only this
    is run on a firm base before a draft is rendered on it (``docx_base``): a base keeps its own properties
    there, and the filing scrub resets them on what is filed."""
    try:
        src = zipfile.ZipFile(io.BytesIO(data))
        infos = src.infolist()
        parts = {i.filename: src.read(i.filename) for i in infos}
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError):
        return data
    renames = _style_renames(parts.get("word/styles.xml", b""))
    fixed = {n: _scrub_part(n, b) if n.endswith(".xml") else b for n, b in parts.items()}
    if renames:
        fixed = {
            n: rename_styles(b, renames) if n.startswith("word/") and n.endswith(".xml") else b
            for n, b in fixed.items()
        }
    if all(fixed[n] == parts[n] for n in parts):
        return data
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for info in infos:
            out.writestr(info, fixed[info.filename], compress_type=info.compress_type)
    return buf.getvalue()


def left_after_scrub(data: bytes, layout: Layout | None = None) -> list[Mark]:
    """The marks a filing holds on: those :func:`scrub` cannot fix."""
    return marks_in(scrub(data), layout)


def say(marks: list[Mark], limit: int = 3) -> str:
    """One plain line naming the marks: where each sits and what it is."""
    shown = "; ".join(m.line() for m in marks[:limit])
    more = f" (and {len(marks) - limit} more)" if len(marks) > limit else ""
    return f"{len(marks)} mark(s) of ours in the Word file: {shown}{more}"


__all__ = [
    "CODE",
    "CROCKFORD",
    "HANDLES",
    "MAKER_VALUES",
    "OLD_NAME_HEAD",
    "LAYOUT_SUFFIX",
    "Layout",
    "SEAT_FILE_ID",
    "RENAMED_SHAPES",
    "RENAMED_STYLES",
    "Mark",
    "is_office",
    "is_word",
    "laid_name",
    "our_ids",
    "property_marks",
    "layout_record",
    "read_layout",
    "write_layout",
    "left_after_scrub",
    "marks_in",
    "rename_styles",
    "say",
    "scrub",
    "scrub_ours",
]
