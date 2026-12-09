"""A Word package without the font files saved inside it. Pure: bytes in, bytes out.

WHY (2026-12-09). Word can save the fonts a document uses inside the file
("Embed fonts in the file"). The firm's finished chronology carries about
sixteen of them, 1 to 1.3 MB each, so the library file made from it was 6.2 MB
against the seat's 4 MB package limit (``establish_intake/safe_package``) and
the library could not take it, as a base or as an example. A saved font is not
the firm's format: the format is the font NAMES in the styles, the font table
and every run, and those all stay. Word opening the file uses the installed
font of that name, as it does for every document the firm writes without
embedding.

WHAT GOES: each font part (``word/fonts/*``), the font table's relationships to
them, the ``w:embedRegular``, ``w:embedBold``, ``w:embedItalic`` and
``w:embedBoldItalic`` entries in ``word/fontTable.xml`` that point at them, their
content-type overrides, and the settings that ask Word to embed again
(``w:embedTrueTypeFonts``, ``w:embedSystemFonts``, ``w:saveSubsetFonts``). A
file with no saved font comes back byte for byte.
"""

from __future__ import annotations

import io
import zipfile

from lxml import etree

FONT_TABLE = "word/fontTable.xml"
FONT_TABLE_RELS = "word/_rels/fontTable.xml.rels"
SETTINGS = "word/settings.xml"
CONTENT_TYPES = "[Content_Types].xml"
_FONT_PARTS = "word/fonts/"
_EMBED = frozenset({"embedRegular", "embedBold", "embedItalic", "embedBoldItalic"})
_EMBED_SETTINGS = frozenset({"embedTrueTypeFonts", "embedSystemFonts", "saveSubsetFonts"})
_REL_FONT = "/font"
_CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"


def _serial(root: etree._Element) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _without(raw: bytes, local_names: frozenset[str]) -> bytes:
    """``raw`` (an XML part) without every element of one of ``local_names``."""
    root = etree.fromstring(raw)
    for el in [e for e in root.iter() if isinstance(e.tag, str) and etree.QName(e).localname in local_names]:
        parent = el.getparent()
        if parent is not None:
            parent.remove(el)
    return _serial(root)


def _rels_without_fonts(raw: bytes) -> bytes:
    root = etree.fromstring(raw)
    for rel in list(root):
        if rel.get("Type", "").endswith(_REL_FONT):
            root.remove(rel)
    return _serial(root)


def _types_without_fonts(raw: bytes) -> bytes:
    root = etree.fromstring(raw)
    for el in list(root):
        if el.tag == f"{_CT}Override" and el.get("PartName", "").startswith(f"/{_FONT_PARTS}"):
            root.remove(el)
    return _serial(root)


def drop_embedded_fonts(blob: bytes) -> tuple[bytes, int]:
    """(``blob`` without its saved fonts, how many font parts went). See the module doc."""
    with zipfile.ZipFile(io.BytesIO(blob)) as src:
        names = src.namelist()
        fonts = [n for n in names if n.startswith(_FONT_PARTS)]
        if not fonts:
            return blob, 0
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
            for info in src.infolist():
                name = info.filename
                if name.startswith(_FONT_PARTS):
                    continue
                raw = src.read(name)
                if name == FONT_TABLE:
                    raw = _without(raw, _EMBED)
                elif name == FONT_TABLE_RELS:
                    raw = _rels_without_fonts(raw)
                elif name == SETTINGS:
                    raw = _without(raw, _EMBED_SETTINGS)
                elif name == CONTENT_TYPES:
                    raw = _types_without_fonts(raw)
                out.writestr(info, raw)
    return buf.getvalue(), len(fonts)


__all__ = ["drop_embedded_fonts"]
