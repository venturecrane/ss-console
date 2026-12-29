"""A new document leaves with nothing hidden in it: what an Office file holds beside its words came with the paper it
was started from, which is often another matter's (the case system's ids, the author, the title, a form's answers).

:func:`emptied` takes all of it out and reads none of it, so no list of ids or names decides. :func:`as_saved` empties
a NEW document, and a new version whose own hidden matter id is not the matter it is saved to; any other version keeps
what it holds. The words, the styles, the fields, tracked changes and comments are not touched. Stdlib only.
"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
import zlib
from urllib.parse import unquote, unquote_to_bytes

_LINK = re.compile(rb"<(?:\w+:)?Relationship\b[^>]*?(?:/>|>\s*</(?:\w+:)?Relationship>)")
_SAYS = re.compile(rb"""\b(Type|Target|TargetMode|PartName)\s*=\s*["']([^"']*)["']""")
_TYPE = re.compile(rb"<(?:\w+:)?Override\b[^>]*?(?:/>|>\s*</(?:\w+:)?Override>)")
#: The links a page never shows anything of: properties of one's own, the first page's picture, stored XML data, the
#: template and the mailing list a file was made with, an add-in's own pane. A part only they lead to goes with them.
_UNSEEN = re.compile(
    rb"/(?:custom-properties|thumbnail|customXml|attachedTemplate|mailMerge\w+|recipientData|webextensiontaskpanes)$"
)


def _whole(names: bytes) -> re.Pattern[bytes]:
    """The elements of these names, empty or with all they hold."""
    return re.compile(rb"<((?:\w+:)?(?:" + names + rb"))\b(?:[^>]*/>|[^>]*(?<!/)>.*?</\1>)", re.S)


_SAID = _whole(rb"creator|lastModifiedBy|title|subject|description|keywords|category|contentStatus|identifier")
_MADE_BY = _whole(rb"Company|Manager|HyperlinkBase|Template|HeadingPairs|TitlesOfParts|HLinks")
_STORED = _whole(rb"docVars|attachedTemplate|mailMerge")
_BOUND = _whole(rb"dataBinding|alias|tag")
_FOLDER = _whole(rb"absPath")
#: The matter the case system says a file belongs to, as it writes it into the file.
_MATTER = re.compile(rb"""<(?:\w+:)?property\b[^<>]*\bname\s*=\s*["']MatterId["'][^<>]*>\s*<[^<>]*>\s*([^<\s]+)\s*<""")


def _says(tag: bytes) -> dict[bytes, bytes]:
    return dict(_SAYS.findall(tag))


def _reached(parts: dict[str, bytes]) -> set[str]:
    """Every part a link leads to, from the package itself on."""
    seen, todo = set[str](), [""]
    while todo:
        folder, _, leaf = todo.pop().rpartition("/")
        for tag in _LINK.findall(parts.get(posixpath.join(folder, "_rels", f"{leaf}.rels"), b"")):
            says = _says(tag)
            at = posixpath.normpath(posixpath.join("/", folder, unquote(says.get(b"Target", b"").decode())))[1:]
            if says.get(b"TargetMode") != b"External" and at in parts and at not in seen:
                seen.add(at)
                todo.append(at)
    return seen


def _part(name: str, xml: bytes) -> bytes:
    if name.endswith(".rels"):
        return _LINK.sub(lambda m: b"" if _UNSEEN.search(_says(m.group(0)).get(b"Type", b"")) else m.group(0), xml)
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
    except (zipfile.BadZipFile, zlib.error, OSError, RuntimeError):
        return data
    parts = {i.filename: was for i, was in held}
    now = {name: _part(name, was) for name, was in parts.items()}
    if now == parts:
        return data
    gone = _reached(parts) - _reached(now)
    gone |= {posixpath.join(posixpath.dirname(n), "_rels", f"{posixpath.basename(n)}.rels") for n in gone}
    if types := now.get("[Content_Types].xml"):
        at = {f"/{n}".encode() for n in gone}
        now["[Content_Types].xml"] = _TYPE.sub(
            lambda m: b"" if unquote_to_bytes(_says(m.group(0)).get(b"PartName", b"")) in at else m.group(0), types
        )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info, _was in held:
            if info.filename not in gone:
                z.writestr(info, now[info.filename], compress_type=info.compress_type)
    return out.getvalue()


def _another(data: bytes, matter: str) -> bool:
    """Whether the file names a matter of its own that is not ``matter``. One that names none does not."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            named = _MATTER.findall(z.read("docProps/custom.xml"))
    except (zipfile.BadZipFile, zlib.error, KeyError, OSError, RuntimeError):
        return False
    return any(n.lower() != matter.lower().encode() for n in named)


def as_saved(data: bytes, matter: str, new: bool) -> bytes:
    """The bytes to save on ``matter``: see the top of this file."""
    return emptied(data) if new or (matter and _another(data, matter)) else data
