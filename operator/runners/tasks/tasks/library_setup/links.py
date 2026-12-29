"""A Word package without links that leave the file. Pure: bytes in, bytes out.

WHY (2026-12-09). The firm's finished chronology has a web link wrapped around a
line of one of its headers. The root writer refuses any relationship that points
outside the package (``establish_intake/blank_form.py``, "an external link"), so
the base made from it was refused although every word in it passed. A link
target is not the firm's format: the text or picture it was wrapped around is,
and that stays, with its formatting.

WHAT GOES, in every part of the package: each relationship whose
``TargetMode`` is ``External``; each ``w:hyperlink`` that named one, unwrapped so
its runs stay where they were; and each ``r:link`` (a picture linked rather than
saved in the file) or ``r:href`` attribute that named one, the picture's saved
copy (``r:embed``) kept. A package with no external link comes back byte for byte.
"""

from __future__ import annotations

import io
import zipfile

from lxml import etree

_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_LINK_ATTRS = (f"{{{_R}}}link", f"{{{_R}}}href")


def _serial(root: etree._Element) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _part_of(rels_name: str) -> str:
    """``word/_rels/header3.xml.rels`` -> ``word/header3.xml``."""
    folder, _, leaf = rels_name.rpartition("_rels/")
    return folder + leaf.removesuffix(".rels")


def _external_ids(raw: bytes) -> tuple[bytes, set[str]]:
    root = etree.fromstring(raw)
    gone = {r.get("Id", "") for r in root if r.get("TargetMode") == "External"}
    for rel in [r for r in root if r.get("TargetMode") == "External"]:
        root.remove(rel)
    return _serial(root), gone


def _unlinked(raw: bytes, gone: set[str]) -> bytes:
    root = etree.fromstring(raw)
    for link in [h for h in root.iter(f"{_W}hyperlink") if h.get(f"{{{_R}}}id") in gone]:
        parent = link.getparent()
        if parent is None:
            continue
        at = parent.index(link)
        for i, child in enumerate(list(link)):
            parent.insert(at + i, child)
        parent.remove(link)
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        for attr in _LINK_ATTRS:
            if el.get(attr) in gone:
                del el.attrib[attr]
    return _serial(root)


def drop_external_links(blob: bytes) -> tuple[bytes, int]:
    """(``blob`` without its external links, how many relationships went). See the module doc."""
    with zipfile.ZipFile(io.BytesIO(blob)) as src:
        names = set(src.namelist())
        rels: dict[str, bytes] = {}
        gone_by_part: dict[str, set[str]] = {}
        for name in names:
            if not name.endswith(".rels"):
                continue
            raw = src.read(name)
            if b'TargetMode="External"' not in raw and b"TargetMode='External'" not in raw:
                continue
            rels[name], gone = _external_ids(raw)
            if gone:
                gone_by_part[_part_of(name)] = gone
        if not rels:
            return blob, 0
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
            for info in src.infolist():
                name = info.filename
                raw = rels.get(name) or src.read(name)
                if name in gone_by_part and name.endswith(".xml"):
                    raw = _unlinked(raw, gone_by_part[name])
                out.writestr(info, raw)
    return buf.getvalue(), sum(len(g) for g in gone_by_part.values())


__all__ = ["drop_external_links"]
