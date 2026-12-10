"""No mark of ours inside a Word file or an Excel workbook a lane files: one check, one scrub, every route.

A firm's document is the firm's. Nothing in it may name SMD, our domain, our tools or our internal ids,
in ANY part of the file, not only the words a reader sees: shape and drawing names, style names, bookmarks,
field codes, headers and footers, custom XML and the document properties (author, company, last modified
by, comments) travel with the file into the firm's system and out to opposing counsel. A real brief carried
"SMD Pleading Line Numbers" as the name of its line-number box (2026-12-09), and an index of exhibits
carried our file ids in its text (#4496).

* :func:`marks_in` lists every mark in a ``.docx``: the part, where in it, and the words found.
* :func:`scrub` fixes the marks that are ours to fix without touching a word the firm reads: the document
  properties (blanked), a custom property of ours (removed), a drawing's name (the mark taken out of it),
  and the role styles our starter once named after us (renamed, :data:`RENAMED_STYLES`). A file with
  nothing to fix comes back byte for byte.
* :func:`left_after_scrub` is what a filing holds on: the marks :func:`scrub` cannot fix (the document's
  text, a style or bookmark name), each one a defect in the code that made the file, held with
  :data:`CODE`.

An Excel workbook (a billing worksheet, a litigation list) is read the same way in its properties (creator,
last modified by, company) and its sheet and defined names; its cells are the firm's data and are not read.

Used by the seat's filing (``jobs/filing.py``, every lane that files a new file or a new version) and by
the workspace route's own code check (``packs/law_ca/documents/code_checks.py``). Stdlib only, as the
whole package is.
"""

from __future__ import annotations

import io
import re

# nosemgrep: python.lang.security.use-defused-xml.use-defused-xml - only _part_marks parses, and it refuses any DTD or entity declaration before parsing (_DECLARES), so expat expands no entity; the contract is stdlib only, so defusedxml is not available here
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass

#: The stop code a filing holds with when a mark is left that code cannot scrub.
CODE = "internal_mark_in_file"

#: Our name, domain and tools, wherever they stand in the file. "SMD" as a word or a word's head ("SMD Body",
#: "SMDBody", "smd-starter-template"); never inside another word ("ASMD", "smdx").
_OURS = (
    r"(?i:smd\.services|smdurgan|venturecrane|hermes-smd|python-docx|docx4j|workrunner)"
    r"|(?<![A-Za-z0-9])(?:SMD(?![a-z0-9])|[Ss]md(?![A-Za-z0-9]))"
)
OURS = re.compile(_OURS)
#: Words that are ours only where they name the file's maker, never in the firm's own sentences (a brief may
#: speak of "the operator of the vehicle" or cite a case against a company): document properties and the
#: names of shapes, styles and bookmarks.
_MAKERS = r"|(?i:(?<![a-z])operator(?![a-z])|(?<![a-z])claude(?![a-z])|anthropic|hermes|openpyxl)"
OURS_AS_MAKER = re.compile(_OURS + _MAKERS)
#: Our own ids as the runner and the seat write them, as whole words: a GUID, a 12 to 64 character
#: lowercase hex (a case-system file id, a sha256 or a prefix of one) and a ULID (a job id). A hex or ULID
#: word must mix letters and digits, so a Bates number, a date or a word in capitals is never one. The one
#: home of this pattern: the workspace route's visible-text id check (#4496, ``code_checks``) imports it.
INTERNAL_ID = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
    r"|\b(?=[0-9a-f]*[a-f])(?=[0-9a-f]*[0-9])[0-9a-f]{12,64}\b"
    r"|\b(?=[0-9A-Z]*[A-Z])(?=[0-9A-Z]*[0-9])[0-7][0-9A-HJKMNP-TV-Z]{25}\b"
)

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

#: The parts whose text a reader sees, field codes included (``w:instrText``).
_TEXT_PART = re.compile(r"word/(?:document|header\d*|footer\d*|footnotes|endnotes|comments\w*)\.xml$")
#: The document properties: what the file says about who made it.
_PROPS = ("docProps/core.xml", "docProps/app.xml")
#: Firm-side properties and data a document management system writes (its own GUIDs are not ours): checked
#: for our name and tools, never for id shapes.
_FIRM_DATA = re.compile(r"docProps/custom\.xml$|customXml/item\d+\.xml$")
#: Attributes that name a thing in the file (a shape, a style, a bookmark, the author of a change).
_NAME_ATTRS = frozenset({"name", "descr", "title", "styleId", "author", "initials"})
#: Elements whose ``val`` is a name (a style's name and aliases, a content control's tag, a document variable).
_VAL_NAMES = frozenset({"name", "aliases", "alias", "tag", "docVar"})


@dataclass(frozen=True)
class Mark:
    part: str
    where: str
    found: str

    def line(self) -> str:
        return f"{self.part} {self.where}: {self.found!r}"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


#: A document type or entity declaration. No Office part carries one; a part that does is never parsed (so expat
#: expands no entity) and is itself a finding, so a file built to slip past the read is held, not passed.
_DECLARES = re.compile(rb"<!(?:DOCTYPE|ENTITY)", re.I)


def _hits(pattern: re.Pattern[str], value: str) -> list[str]:
    return [m.group(0) for m in pattern.finditer(value or "")]


def _part_marks(part: str, xml: bytes) -> list[Mark]:
    if _DECLARES.search(xml):
        return [Mark(part, "a DTD or entity declaration", "<!DOCTYPE or <!ENTITY")]
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return []
    text_part, props, firm_data = bool(_TEXT_PART.match(part)), part in _PROPS, bool(_FIRM_DATA.match(part))
    out: list[Mark] = []
    for el in root.iter():
        tag = _local(el.tag) if isinstance(el.tag, str) else ""
        if el.text and el.text.strip():
            if props or firm_data:
                found = _hits(OURS_AS_MAKER, el.text) + ([] if firm_data else _hits(INTERNAL_ID, el.text))
                where = f"property {tag}"
            elif text_part:
                found, where = _hits(OURS, el.text) + _hits(INTERNAL_ID, el.text), "text"
            else:
                found, where = _hits(OURS, el.text), f"<{tag}> text"
            out += [Mark(part, where, f) for f in found]
        for key, value in el.attrib.items():
            attr = _local(key)
            named = attr in _NAME_ATTRS or (attr == "val" and tag in _VAL_NAMES)
            if named:
                found = _hits(OURS_AS_MAKER, value) + ([] if firm_data else _hits(INTERNAL_ID, value))
            else:
                found = _hits(OURS, value)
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


def marks_in(data: bytes) -> list[Mark]:
    """Every mark of ours in a Word file or an Excel workbook, part by part; none for bytes that are not a
    readable zip."""
    return [m for part, xml in _parts(data) or [] for m in _part_marks(part, xml)]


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
_ATTR = re.compile(rb'(\s(?:name|descr|title)=")([^"]*)(")')
_ID_ATTR = re.compile(rb'\sid="(\d+)"')


def _marked(value: str) -> bool:
    return bool(OURS_AS_MAKER.search(value) or INTERNAL_ID.search(value))


def _blank_marked(xml: bytes, fields: re.Pattern[bytes]) -> bytes:
    def fix(m: re.Match[bytes]) -> bytes:
        if not _marked(m.group(3).decode("utf-8", "replace")):
            return m.group(0)
        return b"<" + m.group(1) + (m.group(2) or b"") + b"></" + m.group(1) + b">"

    return fields.sub(fix, xml)


def _drop_marked_properties(xml: bytes) -> bytes:
    def fix(m: re.Match[bytes]) -> bytes:
        text = re.sub(rb"<[^>]+>", b" ", m.group(0)).decode("utf-8", "replace")
        name = re.search(rb'\sname="([^"]*)"', m.group(0))
        said = text + " " + (name.group(1).decode("utf-8", "replace") if name else "")
        return b"" if OURS_AS_MAKER.search(said) else m.group(0)

    return _CUSTOM_PROPERTY.sub(fix, xml)


def _plain_name(value: str, shape_id: str) -> str:
    """A drawing's name with our marks taken out ("SMD Pleading Line Numbers" -> "Pleading Line Numbers")."""
    left = INTERNAL_ID.sub(" ", OURS_AS_MAKER.sub(" ", value))
    left = re.sub(r"\s+", " ", left).strip(" -_:")
    return left or f"Shape {shape_id or 1}"


def _rename_drawings(xml: bytes) -> bytes:
    def fix_tag(m: re.Match[bytes]) -> bytes:
        tag = m.group(0)
        sid = _ID_ATTR.search(tag)

        def fix_attr(a: re.Match[bytes]) -> bytes:
            value = a.group(2).decode("utf-8", "replace")
            if not _marked(value):
                return a.group(0)
            new = _plain_name(value, sid.group(1).decode() if sid else "")
            return a.group(1) + new.encode("utf-8") + a.group(3)

        return _ATTR.sub(fix_attr, tag)

    return _DRAWING_TAG.sub(fix_tag, xml)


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
    if part.startswith("word/") and (b"docPr" in xml or b"cNvPr" in xml):
        return _rename_drawings(xml)
    return xml


def scrub(data: bytes) -> bytes:
    """The file with every mark of ours that code can fix fixed; the same bytes when there is none, or when
    the bytes are not a readable Word file. Every other part is copied byte for byte, in its order."""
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


def left_after_scrub(data: bytes) -> list[Mark]:
    """The marks a filing holds on: those :func:`scrub` cannot fix."""
    return marks_in(scrub(data))


def say(marks: list[Mark], limit: int = 3) -> str:
    """One plain line naming the marks: where each sits and what it is."""
    shown = "; ".join(m.line() for m in marks[:limit])
    more = f" (and {len(marks) - limit} more)" if len(marks) > limit else ""
    return f"{len(marks)} mark(s) of ours in the Word file: {shown}{more}"


__all__ = [
    "CODE",
    "INTERNAL_ID",
    "RENAMED_STYLES",
    "Mark",
    "OURS",
    "is_office",
    "is_word",
    "left_after_scrub",
    "marks_in",
    "rename_styles",
    "say",
    "scrub",
]
