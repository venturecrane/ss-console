"""``prove_conform``: proof that a restyled Word file changed formatting only (the hand-over design, section
3, "conform format").

The words revision's proof refuses every formatting change (``formatting_changed``), so a request such as
"not properly formatted, please make all appropriate corrections" needs its own proof. The agent restyles
the delivered file toward the firm's library examples and returns it; code then proves, reading both files
itself:

1. every part of the package other than ``word/document.xml`` is byte for byte the same;
2. every text run (``w:t``) of ``word/document.xml`` is the same words in the same order, paragraph by
   paragraph, tables included;
3. the only elements that differ are paragraph and run properties: with every ``w:pPr`` and ``w:rPr``
   taken out, the two documents are the same bytes;
4. the firm's format check failed on the file before and passes on it after (``format_findings``, the
   pack's check against the firm's examples, passed in by the caller).

Any one failing refuses the file (:class:`Unconformed`); nothing is filed. Stdlib only.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Callable, Sequence

DOCUMENT = "word/document.xml"
#: Paragraph properties first (they may hold a run properties element for the paragraph mark), then runs.
_PPR = re.compile(r"<w:pPr\b[^>]*/>|<w:pPr\b[^>]*>.*?</w:pPr>", re.S)
_RPR = re.compile(r"<w:rPr\b[^>]*/>|<w:rPr\b[^>]*>.*?</w:rPr>", re.S)
_PARA = re.compile(r"<w:p\b[^>]*/>|<w:p\b[^>]*>.*?</w:p>", re.S)
_TEXT = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>|<w:t(?:\s[^>]*)?/>")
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
    return [[m.group(1) or "" for m in _TEXT.finditer(p.group(0))] for p in _PARA.finditer(xml)]


def without_properties(xml: str) -> str:
    return _RPR.sub("", _PPR.sub("", xml))


def prove_conform(before: bytes, after: bytes, format_findings: Callable[[bytes], Sequence[str]]) -> None:
    """Refuses (Unconformed) unless ``after`` is ``before`` restyled, and the firm's format check moved from
    failing to passing."""
    was, now = _parts(before), _parts(after)
    if set(was) != set(now):
        raise Unconformed("part_changed", f"the package's parts differ: {sorted(set(was) ^ set(now))}")
    for name, data in was.items():
        if name != DOCUMENT and now[name] != data:
            raise Unconformed("part_changed", f"{name} changed")
    xb, xa = _xml(was), _xml(now)
    if words_by_paragraph(xb) != words_by_paragraph(xa):
        raise Unconformed("words_moved", "a text run's words, their order or their paragraph changed")
    if without_properties(xb) != without_properties(xa):
        raise Unconformed("not_only_formatting", "something other than paragraph and run properties changed")
    if xb == xa:
        raise Unconformed("nothing_restyled", "the file is the delivered file")
    if not list(format_findings(before)):
        raise Unconformed("format_passed_before", "the firm's format check found nothing to correct")
    left = list(format_findings(after))
    if left:
        raise Unconformed("format_still_fails", f"the firm's format check still finds {len(left)} difference(s)")


__all__ = ["DOCUMENT", "Unconformed", "prove_conform", "without_properties", "words_by_paragraph"]
