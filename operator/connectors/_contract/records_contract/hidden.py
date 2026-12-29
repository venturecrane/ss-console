"""A new document leaves with nothing hidden in it: what an Office file holds beside its words came with the paper it
was started from, which is often another matter's (the case system's ids, the author, the title, a form's answers).

:func:`emptied` takes all of it out and reads none of it, so no list of ids or names decides. For a NEW document only:
a new version of a document already on the matter keeps its own. The words, the styles, the fields, tracked changes and
comments are not touched. Stdlib only.
"""

from __future__ import annotations

import io
import re
import zipfile

#: Whole parts that hold data and no words: custom properties, stored XML data, the picture of the first page.
_PARTS = re.compile(r"docProps/custom\.xml$|docProps/thumbnail|customXml/")
#: The links to those parts, and to the template and the mailing list a file was made with.
_LINK = re.compile(
    rb"""<(?:\w+:)?Relationship\b[^>]*?\bType\s*=\s*["'][^"']*/(?:custom-properties|thumbnail|customXml|attachedTemplate|mailMerge\w+)"""
    rb"""["'][^>]*?(?:/>|>\s*</(?:\w+:)?Relationship>)"""
)
_TYPE = re.compile(
    rb"""<(?:\w+:)?Override\b[^>]*?["']/(?:docProps/custom\.xml|docProps/thumbnail|customXml/)"""
    rb"[^>]*?(?:/>|>\s*</(?:\w+:)?Override>)"
)


def _whole(names: bytes) -> re.Pattern[bytes]:
    """The elements of these names, empty or with all they hold."""
    return re.compile(rb"<((?:\w+:)?(?:" + names + rb"))\b(?:[^>]*/>|[^>]*(?<!/)>.*?</\1>)", re.S)


_SAID = _whole(rb"creator|lastModifiedBy|title|subject|description|keywords|category|contentStatus|identifier")
_MADE_BY = _whole(rb"Company|Manager|HyperlinkBase|Template|HeadingPairs|TitlesOfParts|HLinks")
_STORED = _whole(rb"docVars|attachedTemplate|mailMerge")
_BOUND = _whole(rb"dataBinding|alias|tag")
_FOLDER = _whole(rb"absPath")


def _part(name: str, xml: bytes) -> bytes:
    if name.endswith(".rels"):
        return _LINK.sub(b"", xml)
    if name == "[Content_Types].xml":
        return _TYPE.sub(b"", xml)
    if name == "docProps/core.xml" or name.endswith(".psmdcp"):
        return _SAID.sub(b"", xml)
    if name == "docProps/app.xml":
        return _MADE_BY.sub(b"", xml)
    if name.startswith("word/") and name.endswith(".xml"):
        return _BOUND.sub(b"", _STORED.sub(b"", xml) if name.endswith("/settings.xml") else xml)
    if name == "xl/workbook.xml":
        return _FOLDER.sub(b"", xml)
    return xml


def emptied(data: bytes) -> bytes:
    """The file with nothing hidden in it; the same bytes when nothing was, or when it is not an Office file."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            held = [(i, z.read(i)) for i in z.infolist()]
    except (zipfile.BadZipFile, OSError, RuntimeError):
        return data
    left = [(i, was, _part(i.filename, was)) for i, was in held if not _PARTS.match(i.filename)]
    if len(left) == len(held) and all(was == now for _i, was, now in left):
        return data
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info, _was, now in left:
            z.writestr(info, now, compress_type=info.compress_type)
    return out.getvalue()
