"""Which parts of a Word package hold words, settings, comments or another Word file, read from the package itself.

A Word package names what each part is twice: its content type (``[Content_Types].xml``, by part name or by
extension) and the relationships that reach it. A typed list of part paths misses every part it was not written
against: the glossary (Quick Parts, ``word/glossary/document.xml``) carries its own settings, comments, headers and
tracked changes, and a file filed with another matter's id in the glossary's document variables passed the filing
check (review of #4869, 2026-12-24). So the parts are classed here by their content type, and a part whose type
says none of these by its path too, so a missing or wrong type never hides one. A story part's comments are the part its own relationships name (``.../comments``), never a path.

Stdlib only, as the whole package is.
"""

from __future__ import annotations

import html
import posixpath
import re
from dataclasses import dataclass, field

TYPES = "[Content_Types].xml"
#: The content types of the parts whose words a reader sees: the document (or template), its glossary, and each
#: header, footer, footnotes and endnotes part (ECMA-376 Part 1, 11.3).
STORY = (
    "wordprocessingml.document.main+xml", "wordprocessingml.template.main+xml", "document.macroEnabled.main+xml",
    "template.macroEnabledTemplate.main+xml", "wordprocessingml.document.glossary+xml", "wordprocessingml.header+xml",
    "wordprocessingml.footer+xml", "wordprocessingml.footnotes+xml", "wordprocessingml.endnotes+xml",
)  # fmt: skip
SETTINGS = ("wordprocessingml.settings+xml",)
#: A file's comments, and the parts that describe them or the people who wrote them or its tracked changes.
COMMENTS = (
    "wordprocessingml.comments+xml", "wordprocessingml.commentsExtended+xml", "wordprocessingml.commentsIds+xml",
    "wordprocessingml.commentsExtensible+xml", "wordprocessingml.people+xml",
)  # fmt: skip
#: Another Word file held inside this one (an embedded or sub-document package): read and reset as a file.
PACKAGE = (
    "wordprocessingml.document", "wordprocessingml.template", "ms-word.document.macroEnabled.12",
    "ms-word.template.macroEnabled.12",
)  # fmt: skip
#: Where a part sits when the package does not say what it is.
_PATH = {
    "story": re.compile(r"word/(?:[^/]+/)*(?:document|glossary|header\d*|footer\d*|footnotes|endnotes)\.xml$"),
    "settings": re.compile(r"word/(?:[^/]+/)*settings\.xml$"),
    "comments": re.compile(r"word/(?:[^/]+/)*(?:comments\w*|people)\.xml$"),
    "package": re.compile(r"(?i)\.do[ct][xm]$"),
}
_ENTRY = re.compile(rb"<(?:[\w.-]+:)?(Override|Default)\b([^>]*?)/?>")
_ATTR = re.compile(rb'\s([\w:.-]+)="([^"]*)"')
_REL = re.compile(rb"<(?:[\w.-]+:)?Relationship\b[^>]*>")


@dataclass(frozen=True)
class Parts:
    """The package's parts by what they hold, and each story part's own comments part."""

    story: frozenset[str] = frozenset()
    settings: frozenset[str] = frozenset()
    comments: frozenset[str] = frozenset()
    packages: frozenset[str] = frozenset()
    comments_of: dict[str, str] = field(default_factory=dict)
    #: The embedded OLE objects: by content type, or by their bytes (a compound file, whatever it is called).
    objects: frozenset[str] = frozenset()


#: An embedded OLE object, as the package names its content type.
OBJECT = "oleObject"
_COMPOUND = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # records_contract.ole MAGIC (this module imports nothing of ours)


def owner_of(rels: str) -> str:
    """The part a relationships part belongs to: ``a/_rels/b.xml.rels`` -> ``a/b.xml``; "" for the package's own."""
    head, tail = posixpath.split(rels)
    return posixpath.join(posixpath.dirname(head), tail[: -len(".rels")]) if tail != ".rels" else ""


def rels_of(name: str) -> str:
    """The relationships part of ``name``: ``a/b.xml`` -> ``a/_rels/b.xml.rels``."""
    head, tail = posixpath.split(name)
    return posixpath.join(head, "_rels", tail + ".rels")


def target(rels: str, to: str) -> str:
    """The part a relationship of ``rels`` targets, as a package name."""
    if to.startswith("/"):
        return to[1:]
    return posixpath.normpath(posixpath.join(posixpath.dirname(posixpath.dirname(rels)), to))


def relationships(parts: dict[str, bytes], name: str) -> list[tuple[str, str]]:
    """(type, target part) of each internal relationship of ``name``."""
    rels = rels_of(name)
    out = []
    for m in _REL.finditer(parts.get(rels, b"")):
        got = {
            k.decode().rsplit(":", 1)[-1]: html.unescape(v.decode("utf-8", "replace"))
            for k, v in _ATTR.findall(m.group(0))
        }
        if got.get("TargetMode") != "External" and "Target" in got:
            out.append((got.get("Type", ""), target(rels, got["Target"])))
    return out


def _types(parts: dict[str, bytes]) -> tuple[dict[str, str], dict[str, str]]:
    """(content type by part name, content type by extension), as the package says them."""
    named, by_ext = {}, {}
    for m in _ENTRY.finditer(parts.get(TYPES, b"")):
        got = {
            k.decode().rsplit(":", 1)[-1]: html.unescape(v.decode("utf-8", "replace"))
            for k, v in _ATTR.findall(m.group(2))
        }
        if m.group(1) == b"Override" and "PartName" in got:
            named[got["PartName"].lstrip("/")] = got.get("ContentType", "")
        elif "Extension" in got:
            by_ext[got["Extension"].lower()] = got.get("ContentType", "")
    return named, by_ext


def kind(name: str, content_type: str) -> str:
    """What a part holds: story, settings, comments, package, or "" (none of these). By its content type; a part
    whose type is none of these (none given, the generic ``application/xml``, or one no Office program writes) by
    its path, so neither a missing type nor a wrong one hides a part."""
    ct = content_type.strip().lower()
    for what, types in (("story", STORY), ("settings", SETTINGS), ("comments", COMMENTS), ("package", PACKAGE)):
        if any(ct.endswith("." + t.lower()) for t in types):
            return what
    return next((what for what, path in _PATH.items() if path.search(name)), "")


def read(parts: dict[str, bytes]) -> Parts:
    """The package's parts by what they hold (module doc)."""
    named, by_ext = _types(parts)
    found: dict[str, set[str]] = {"story": set(), "settings": set(), "comments": set(), "package": set()}
    objects: set[str] = set()
    for name in parts:
        if name.endswith(".rels") or name == TYPES:
            continue
        ct = named.get(name) or by_ext.get(posixpath.splitext(name)[1].lstrip(".").lower(), "")
        if what := kind(name, ct):
            found[what].add(name)
        if ct.lower().endswith("." + OBJECT.lower()) or parts[name][:8] == _COMPOUND:
            objects.add(name)
    comments_of = {
        s: t for s in found["story"] for rel, t in relationships(parts, s) if rel.endswith("/comments") and t in parts
    }
    return Parts(
        frozenset(found["story"]), frozenset(found["settings"]), frozenset(found["comments"]),
        frozenset(found["package"]), comments_of, frozenset(objects),
    )  # fmt: skip


__all__ = [
    "COMMENTS",
    "PACKAGE",
    "SETTINGS",
    "STORY",
    "TYPES",
    "Parts",
    "OBJECT",
    "kind",
    "owner_of",
    "read",
    "rels_of",
    "relationships",
    "target",
]
