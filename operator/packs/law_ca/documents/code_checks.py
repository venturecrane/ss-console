"""What code checks in a draft itself, beside the checker's advice: findings it can verify, never judge.

Each is code's own finding, like an exhibit a document names and never made: it is sent back to the
drafter for the one revision with a plain "say". What it does after that revision is the code's kind:
``HOLD`` codes keep the draft from being filed (the job waits for a person); the others are written into
the note beside the filed documents.

- ``markup_in_text``: a Word file whose visible words carry Word's own markup ("<w:t>", "&lt;w:p",
  "xml:space"). A real propounded set showed 129 such paragraphs (2026-12-07): the drafter had written the
  file's XML as text. Read from word/document.xml with the standard library: the pack may not import
  python-docx, and the step process has no promise of it (only the walled agent's python does).
- ``internal_mark_in_file``: a Word file that carries a mark of ours, in the form our own writers make it
  (records_contract.file_marks: our domain or handles anywhere, the old "SMD" head of a style's or a drawn
  shape's name, a property our writers fill), that code cannot scrub. The firm's own ids and names are never
  read as ours. What code can scrub (the properties, a shape's name in DrawingML and VML, the role styles' old
  names) is scrubbed before filing (``job.py``), never sent back. An id in the words is ``internal_id_in_text``'s.
  A real brief carried "SMD Pleading Line Numbers" as its box's name (2026-12-09).
- ``format_differs``: a drafted paragraph whose line spacing, or a heading whose underline, is none the firm's
  base and examples use for the same role (format_check.py). The attorney sent back the first live responses
  for both (2026-12-09).
- ``internal_id_in_text``: a Word file whose visible words carry one of our own ids: a case system file id
  (a GUID, or the 24-character hex the seat lays matter files out under), a sha256 or a prefix of one, a job
  id (a ULID). A real index of exhibits carried 15 file-id prefixes into the firm's document (2026-12-09):
  the seat names each matter file "<id> <name>", and the index kept the id.
- ``field_reads_removed_data`` and ``hidden_data_left`` (records_contract.borrowed ``findings``, the one rule
  every filing route holds to): a Word file whose field shows another matter's case-system id, or, not this
  matter's own, words of the hidden data the filing removes that no accepted base's same field shows, the
  drafter's to type plainly; and hidden data the reset should have removed, ours to fix.
- ``count_short``: a kind that counts (a propounded set) gives in result.json the count of requests the
  firm asked for and the count it wrote; fewer written than asked is short. The firm's own number or range
  is the firm's word (a real request asked for 125 to 150 and got 75, 2026-12-07).
"""

from __future__ import annotations

import html
import io
import re
import zipfile
from pathlib import Path
from typing import Any

from records_contract import borrowed, file_marks
from records_contract import word_parts as package_parts

from packs.law_ca.documents import rendered, word_parts

#: Code's findings that keep a draft from being filed when the one revision leaves them.
HOLD = (
    "exhibit_not_made",
    "markup_in_text",
    "placeholder_in_paper",
    "format_differs",
    "internal_id_in_text",
    file_marks.CODE,
    *borrowed.CODES,
)
#: The codes on what a made file holds besides its words: marks of ours, and the hidden data of its source.
FILE_CODES = (file_marks.CODE, *borrowed.CODES)
#: Visible text that is Word's markup, as python-docx would read it, once or twice escaped.
#: And a mark code could not fill (documents/fill.py): [[SERVED n]] or [[COPY file | n]] left as words.
MARKUP = ("<w:", "</w:", "&lt;w:", "&lt;/w:", "xml:space")
#: A fill mark as written: [[SERVED n]] or [[COPY file | n]], any spacing or case. documents/fill.py reads
#: marks by this same pattern, so a mark it leaves unfilled is always one this check finds.
MARK = re.compile(r"(?i)\[\[\s*(SERVED|COPY)\s+([^\]]*?)\s*\]\]")
_RUN_TEXT = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>")

#: Our own ids as the runner and the seat write them, as whole words. A hex or ULID word must mix letters and
#: digits, so a Bates number, a date or a word in capitals is never one.
INTERNAL_ID = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
    r"|\b(?=[0-9a-f]*[a-f])(?=[0-9a-f]*[0-9])[0-9a-f]{12,64}\b"
    r"|\b(?=[0-9A-Z]*[A-Z])(?=[0-9A-Z]*[0-9])[0-7][0-9A-HJKMNP-TV-Z]{25}\b"
)
ID_SAY = (
    "The document shows {count} of our own internal ids (such as {first}) in its text, for example before a "
    "file's name. Name each matter file by its name alone, as the firm would; never by an id."
)
MARKUP_SAY = (
    "The document shows Word markup (text such as <w:t> or xml:space) as visible words. Build the Word file "
    "with python-docx and put plain text in its paragraphs and table cells; never write the file's XML as text. "
    "A [[SERVED n]] or [[COPY file | n]] mark shown is one code could not fill: name a request the served paper "
    'has (and the document\'s "served" file and pages), or a paragraph library.txt lists.'
)
MARK_SAY = (
    "The Word file carries a mark of ours: {marks}. Build it with no mark of ours anywhere in it: never SMD, our "
    "domain, our tools or an internal id, in the text, a header, a field, or the name of a style, shape or "
    "bookmark. Name each style and shape plainly, as the firm would."
)
FIELD_SAY = (
    "A field in {what} shows another matter's words (hidden data the filing removes, or its case-system id): type "
    "this case's words there as plain text in place of the field."
)
LEFT_SAY = "Code left hidden data of the document this was built from in the file ({what}): a defect of ours."
#: What a filed draft's note can carry of the hidden data reset: the count of the source's markup removed (its
#: sentence in revise/notes.toml, shared by every kind).
NOTE_CODES = (borrowed.NOTE,)
COUNT_SAY = (
    "The request asks for at least {asked} requests and this set has {written}. Write the set to the count "
    "the request asks for, every request numbered in order."
)


def paragraphs(data: bytes) -> list[str] | None:
    """A Word file's visible text, one string per paragraph (table cells included), or None when it is not
    a readable Word file. A numbered paragraph's text starts with the label Word shows for it (rendered.py:
    a request numbered "REQUEST FOR ADMISSION NO. 1:" by its list, not typed), then a tab."""
    try:
        parts = zipfile.ZipFile(io.BytesIO(data))
        xml = parts.read("word/document.xml").decode("utf-8", "replace")
    except (zipfile.BadZipFile, KeyError, OSError):
        return None
    numbering = word_parts.part(parts, rendered.PART)  # the one guarded reader: refused when unsafe
    chunks = xml.split("</w:p>")
    lists = rendered.levels(numbering)
    shown = rendered.labels((rendered.chunk_key(c) for c in chunks), lists) if lists else [None] * len(chunks)
    out = []
    for chunk, label in zip(chunks, shown, strict=True):
        words = html.unescape("".join(_RUN_TEXT.findall(chunk)))
        out.append(f"{label.text}{rendered.GAP}{words}" if label is not None else words)
    return out


def markup_in(data: bytes) -> bool:
    """True when a Word file's visible text, paragraph by paragraph, holds Word markup. A file that is not
    a readable Word file is the checker's to read, not this check's."""
    return any(any(mark in text for mark in MARKUP) or MARK.search(text) for text in paragraphs(data) or [])


def markup_findings(documents: list[dict[str, Any]], read: Any) -> list[dict[str, Any]]:
    """One finding per made Word file whose visible text holds markup; ``read(ref)`` gives its bytes."""
    return [
        {"file": d["name"], "request": None, "code": "markup_in_text", "rule": None, "say": MARKUP_SAY}
        for d in documents
        if str(d.get("name", "")).lower().endswith(".docx") and markup_in(read(d))
    ]


def _count(value: Any) -> int | None:
    return value if type(value) is int and value >= 0 else None


def count_findings(listed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One finding per listed document that says the firm asked for more requests than it wrote. A document
    that states a count asked and no count written is short too: it cannot be shown to meet the ask."""
    out = []
    for d in listed:
        asked, written = _count(d.get("count_asked")), _count(d.get("count_written"))
        if asked is not None and (written is None or written < asked):
            say = COUNT_SAY.format(asked=asked, written=written if written is not None else "no stated count")
            out.append({"file": d["file"], "request": None, "code": "count_short", "rule": None, "say": say})
    return out


def mark_findings(
    documents: list[dict[str, Any]],
    read: Any,
    layout: file_marks.Layout | None = None,
    said: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    """One finding per made Word file or workbook that keeps a mark of ours code cannot scrub; ``read(ref)``
    gives its bytes. ``layout``: the job's own layout record, so a matter file laid out as "<id> <name>" is
    held exactly as it was laid. An id in the words of a file in ``said`` (``id_findings`` already named
    it) is said once, there; a ULID or a checksum in the words is always ``id_findings``' own."""
    out = []
    for d in documents:
        left = file_marks.left_after_scrub(read(d), layout) if file_marks.is_office(str(d.get("name", ""))) else []
        laid = (layout.laid | layout.file_ids) if layout is not None else frozenset()
        left = [m for m in left if m.where != "text" or (m.found in laid and d["name"] not in said)]
        if left:
            marks = "; ".join(m.line() for m in left[:3])
            say = MARK_SAY.format(marks=marks)
            out.append({"file": d["name"], "request": None, "code": file_marks.CODE, "rule": None, "say": say})
    return out


def stories(data: bytes) -> list[str] | None:
    """A Word file's words in every part a reader sees, one string per paragraph: the body as :func:`paragraphs`
    reads it, then each header, footer, footnotes and endnotes part (their text boxes inside them) the package
    names by content type (records_contract.word_parts ``read``, the one story reader). None: not a Word file."""
    body = paragraphs(data)
    if body is None:
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            parts = {n: z.read(n) for n in z.namelist()}
    except (zipfile.BadZipFile, OSError, RuntimeError, ValueError):
        return body
    out = list(body)
    for name in sorted(package_parts.read(parts).story - {"word/document.xml"}):
        xml = parts[name].decode("utf-8", "replace")
        out += [html.unescape("".join(_RUN_TEXT.findall(chunk))) for chunk in xml.split("</w:p>")]
    return out


def ids_in(data: bytes) -> list[str]:
    """Every internal id in a Word file's visible text (:func:`stories`), in order; none for an unreadable file."""
    return [m.group(0) for text in stories(data) or [] for m in INTERNAL_ID.finditer(text)]


def id_findings(documents: list[dict[str, Any]], read: Any) -> list[dict[str, Any]]:
    """One finding per made Word file whose visible text carries an internal id; ``read(ref)`` gives its bytes."""
    out = []
    for d in documents:
        found = ids_in(read(d)) if str(d.get("name", "")).lower().endswith(".docx") else []
        if found:
            say = ID_SAY.format(count=len(found), first=found[0][:8] + "...")
            out.append({"file": d["name"], "request": None, "code": "internal_id_in_text", "rule": None, "say": say})
    return out


def _bases(ctx: Any) -> tuple[bytes, ...]:
    """The firm's accepted library base of the kind, as the job reads it (``firm_base``, the library's base, never
    an example): what its fields show is the firm's own. None read is none."""
    try:
        folder = Path(str(ctx.read("firm_base", {"matter": ctx.inputs()["matter"]})["path"]))
        return tuple(p.read_bytes() for p in sorted(folder.iterdir()) if p.suffix.lower() == ".docx")
    except Exception:  # noqa: BLE001 - a base that cannot be read: no value is taken for the firm's
        return ()


def _whose(d: dict[str, Any], ctx: Any) -> tuple[str, bool, tuple[bytes, ...]]:
    """(the row's matter, whether ``d`` is a new version of a delivered file, the firm's accepted bases)."""
    inputs = ctx.inputs()
    return str(inputs["matter"]), _revises(d, inputs), _bases(ctx)


def _revises(d: dict[str, Any], inputs: dict[str, Any]) -> bool:
    return inputs.get("revise") is True and bool(d.get("revises"))


def scrubbed(data: bytes, d: dict[str, Any], ctx: Any) -> bytes:
    """A made Office file as it is filed (records_contract.file_marks ``scrub``), its provenance read here
    (records_contract.borrowed ``own``) on the file with our own marks scrubbed."""
    inputs = ctx.inputs()
    return file_marks.scrub(
        data, own=borrowed.own(file_marks.scrub_ours(data), str(inputs["matter"]), _revises(d, inputs))
    )


def borrowed_findings(documents: list[dict[str, Any]], read: Any, ctx: Any) -> list[dict[str, Any]]:
    """records_contract.borrowed ``findings`` on each made Word file (``read(ref)`` its bytes, our own marks
    scrubbed), against the row's matter and the firm's accepted base, and its ``notes``: the count of the tracked
    changes and comments the file came with, noted (never held). No code of the job writes either, so none is the
    job's own."""
    out = []
    for d in documents:
        if not str(d.get("name", "")).lower().endswith(".docx"):
            continue
        data, whose = file_marks.scrub_ours(read(d)), _whose(d, ctx)
        for f in borrowed.findings(data, *whose):
            say = (FIELD_SAY if f["code"] == borrowed.FIELD else LEFT_SAY).format(what=f["what"])
            out.append({"file": d["name"], "request": None, "code": f["code"], "rule": None, "say": say})
        for f in borrowed.notes(data, *whose):
            out.append({"file": d["name"], "request": None, "code": f["code"], "rule": None, "say": f["say"],
                        "detail": f"{f['what']}."})  # fmt: skip
    return out
