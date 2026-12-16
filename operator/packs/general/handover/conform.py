"""``prove_conform``: proof that a restyled Word file changed formatting only (the hand-over design, section
3, "conform format").

The words revision's proof refuses every formatting change (``formatting_changed``), so a request such as
"not properly formatted, please make all appropriate corrections" needs its own proof. The agent restyles
the delivered file toward the firm's library examples and returns it; code then proves, reading both files
itself:

1. every part of the package other than ``word/document.xml`` is the same: the same bytes, or the same XML written
   another way (a Word file saved by a program is written out again whole: its quotes, its line ends, the order of
   the package's own lists);
2. every text run (``w:t``) of ``word/document.xml`` is the same words in the same order, paragraph by
   paragraph, tables included;
3. the only elements that differ are paragraph and run properties: with every ``w:pPr`` and ``w:rPr``
   taken out, the two documents are the same XML;
4. something a reader could see was restyled;
5. the firm's format check passes on it after (``format_findings``, the pack's check against the firm's examples,
   passed in by the caller).

Any one failing refuses the file (:class:`Unconformed`); nothing is filed.

WHAT THE CHECK THOUGHT OF THE FILE BEFORE IS NOT ASKED (2026-12-16). It had to have failed, since the one request this
was written for was "not properly formatted". But the firm may ask for any look ("make the table text smaller") on a
file the check finds nothing wrong with, and that was refused every time. That the restyle was asked for is the
second reader's to judge, or the lead's, never the format check's.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Callable, Sequence
from html import unescape

# stdlib ElementTree because the jobs venv carries no defusedxml: a part declaring a DOCTYPE or an entity is never
# parsed (word_parts.declares_nothing) and no part larger than MAX_PART_BYTES is read.
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents.word_parts import declares_nothing

DOCUMENT = "word/document.xml"
#: Paragraph properties first (they may hold a run properties element for the paragraph mark), then runs.
_PPR = re.compile(r"<w:pPr\b[^>]*/>|<w:pPr\b[^>]*>.*?</w:pPr>", re.S)
_RPR = re.compile(r"<w:rPr\b[^>]*/>|<w:rPr\b[^>]*>.*?</w:rPr>", re.S)
_PARA = re.compile(r"<w:p\b[^>]*/>|<w:p\b[^>]*>.*?</w:p>", re.S)
_TEXT = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>|<w:t(?:\s[^>]*)?/>")
CONTENT_TYPES = "[Content_Types].xml"
#: Properties no reader sees: a language, a proofing mark, and a property list left holding nothing.
_UNSEEN = re.compile(r"<w:(lang|noProof)\b[^>]*></w:\1>")
_HOLDS_NOTHING = re.compile(r"<w:([pr]Pr)></w:\1>")
MAX_PART_BYTES = 64 * 1024 * 1024


class Unconformed(ValueError):
    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code, self.why = code, why


def _parts(data: bytes) -> dict[str, bytes]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if any(i.file_size > MAX_PART_BYTES for i in z.infolist()):
                raise Unconformed("unreadable", "a part is larger than is read")
            return {name: z.read(name) for name in z.namelist()}
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        raise Unconformed("unreadable", "not a Word file") from exc


def _xml(parts: dict[str, bytes]) -> str:
    if DOCUMENT not in parts:
        raise Unconformed("unreadable", "no document part")
    try:
        return parts[DOCUMENT].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Unconformed("unreadable", "the document part is not UTF-8") from exc


def words_by_paragraph(xml: str) -> list[list[str]]:
    """Each paragraph's text runs, in order (tables' paragraphs included, in document order)."""
    return [[unescape(m.group(1) or "") for m in _TEXT.finditer(p.group(0))] for p in _PARA.finditer(xml)]


def without_properties(xml: str) -> str:
    return _RPR.sub("", _PPR.sub("", xml))


def _tree(data: bytes) -> ElementTree.Element | None:
    try:
        return ElementTree.fromstring(data) if declares_nothing(data) else None
    except ElementTree.ParseError:
        return None


def _canonical(data: bytes) -> str:
    """An XML part in the one form every way of writing it has (C14N)."""
    if _tree(data) is None:
        raise Unconformed("unreadable", "a part is not XML code can read")
    return ElementTree.canonicalize(data.decode("utf-8"))


def _types(root: ElementTree.Element, names: set[str]) -> dict[str, str | None]:
    """The type the package's list gives each of its parts."""
    kinds = {str(el.get("Extension")).lower(): el.get("ContentType") for el in root if el.get("Extension")}
    own = {str(el.get("PartName")).lstrip("/"): el.get("ContentType") for el in root if el.get("PartName")}
    return {n: own.get(n, kinds.get(n.rpartition(".")[2].lower())) for n in names}


def _same(name: str, a: bytes, b: bytes, names: set[str]) -> bool:
    """Whether two copies of a part say the same: its bytes, or the same XML written out another way."""
    if a == b:
        return True
    if not name.endswith((".xml", ".rels")):
        return False
    one, two = _tree(a), _tree(b)
    if one is None or two is None:
        return False
    if name == CONTENT_TYPES:
        return _types(one, names) == _types(two, names)
    if name.endswith(".rels"):  # their order means nothing
        return sorted(sorted(el.attrib.items()) for el in one) == sorted(sorted(el.attrib.items()) for el in two)
    return ElementTree.canonicalize(ElementTree.tostring(one)) == ElementTree.canonicalize(ElementTree.tostring(two))


def _seen(xml: str) -> str:
    """The document without the properties no reader sees."""
    xml = _UNSEEN.sub("", xml)
    return _HOLDS_NOTHING.sub("", _HOLDS_NOTHING.sub("", xml))  # a paragraph's may hold a run's


def prove_conform(before: bytes, after: bytes, format_findings: Callable[[bytes], Sequence[str]]) -> None:
    """Refuses (Unconformed) unless ``after`` is ``before`` restyled and nothing else, and the firm's format check
    passes on it."""
    was, now = _parts(before), _parts(after)
    if set(was) != set(now):
        raise Unconformed("part_changed", f"the package's parts differ: {sorted(set(was) ^ set(now))}")
    for name, data in was.items():
        if name != DOCUMENT and not _same(name, data, now[name], set(was)):
            raise Unconformed("part_changed", f"{name} changed")
    xb, xa = (_canonical(_xml(parts).encode("utf-8")) for parts in (was, now))
    if words_by_paragraph(xb) != words_by_paragraph(xa):
        raise Unconformed("words_moved", "a text run's words, their order or their paragraph changed")
    if without_properties(xb) != without_properties(xa):
        raise Unconformed("not_only_formatting", "something other than paragraph and run properties changed")
    if _seen(xb) == _seen(xa):
        raise Unconformed("nothing_restyled", "the file is the delivered file")
    left = list(format_findings(after))
    if left:
        raise Unconformed("format_still_fails", f"the firm's format check still finds {len(left)} difference(s)")


__all__ = ["DOCUMENT", "Unconformed", "prove_conform", "without_properties", "words_by_paragraph"]
