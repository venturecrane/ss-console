"""The note filed beside a first draft whose recheck left only findings an attorney may review: a Word file.

Written by code with the standard library only (the pack may not import python-docx): the three parts a
Word file needs, its content types, its package relations and its body, in a zip. One line per request
the check noted, in plain words a lawyer reads, never a code name. The sentences are the kind's own
(``notes.toml`` beside its ``kind.toml``); a broken rule's line gives the rule's number and its text as
the firm recorded it in rules.txt.
"""

from __future__ import annotations

import fnmatch
import io
import re
import zipfile
from typing import Any
from html import escape

NAME = "Check before serving.docx"
#: Every name a job has filed its notes to the attorney under, as a lower-case name pattern: this note's, and
#: the drafting lane's "<title> - <matter> - <date> - attorney notes.docx" (jobs/drafting/finish.py
#: ``_names``), which a revision on this route finds beside the drafts it revises. A notes file is never a
#: filed document (documents/job.py ``filed_documents``, and so never scored by the format proof).
NOTE_NAMES = (NAME.lower(), "* - attorney notes.docx")


def is_note(name: str) -> bool:
    """Whether a file name is one of the notes a job files beside its documents, under any name it has used."""
    return any(fnmatch.fnmatchcase(name.lower(), pattern) for pattern in NOTE_NAMES)


TITLE = "Check before serving"
LEAD = (
    "An independent check of this first draft noted the points below after its one revision. "
    "Each is for the attorney to look at before the documents are served."
)
_RULE_LINE = re.compile(r"^(\d+)\.\s+(?:\[[a-z]+\](?:\s+|$))?(.*)$")
_CLAUSE_LINE = re.compile(r"^(\d+)[a-z]+\.\s+(.+)$")

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "</Types>"
)
_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/>'
    "</Relationships>"
)
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def rules_of(text: str) -> dict[int, str]:
    """rules.txt's numbered rules: number -> the rule's own text, its clauses' sub-lines (3a, 3b) joined."""
    out: dict[int, str] = {}
    for line in text.splitlines():
        if found := _RULE_LINE.match(line.strip()):
            out[int(found.group(1))] = (found.group(2) or "").strip()
        elif (found := _CLAUSE_LINE.match(line.strip())) and int(found.group(1)) in out:
            n = int(found.group(1))
            out[n] = f"{out[n]} {found.group(2).strip()}".strip()
    return out


def lines(findings: list[dict[str, Any]], sentences: dict[str, str], rules: dict[int, str]) -> list[tuple[str, str]]:
    """(document, line) in the findings' order: one line per request and code, the kind's sentence for it."""
    out: list[tuple[str, str]] = []
    seen: set[tuple[Any, ...]] = set()
    for f in findings:
        key = (f.get("file"), f.get("request"), f.get("code"), f.get("rule"), f.get("detail"))
        if key in seen:
            continue
        seen.add(key)
        where = f"Request {f['request']}: " if f.get("request") not in (None, "") else "The whole document: "
        said = sentences[str(f["code"])]
        if f.get("code") == "rule_broken" and type(f.get("rule")) is int:  # true is not rule 1
            rule = int(f["rule"])
            said += f" Rule {rule}" + (f": {rules[rule]}" if rule in rules else ".")
        if isinstance(f.get("detail"), str) and f["detail"]:  # code's own words of which one (a demand's field)
            said += f" {f['detail']}"
        out.append((str(f.get("file") or "the documents"), where + said))
    return out


def _paragraph(text: str, *, bold: bool = False) -> str:
    run = "<w:rPr><w:b/></w:rPr>" if bold else ""
    return f'<w:p><w:r>{run}<w:t xml:space="preserve">{escape(text, quote=False)}</w:t></w:r></w:p>'


def docx(findings: list[dict[str, Any]], sentences: dict[str, str], rules: dict[int, str], lead: str = LEAD) -> bytes:
    """The note as a Word file's bytes. ``lead`` is its opening sentence: a revision whose check left nothing
    gives the kind's own sentence for that, with no findings under it."""
    body = [(TITLE, True), (lead, False)]
    current = None
    for document, line in lines(findings, sentences, rules):
        if document != current:
            body.append((document, True))
            current = document
        body.append((line, False))
    return plain(body)


def plain(paragraphs: list[tuple[str, bool]]) -> bytes:
    """A Word file of plain paragraphs, each (text, bold): the note, and any other document code writes whole
    (the demand's gap audit and coverage report)."""
    body = [_paragraph(text, bold=bold) for text, bold in paragraphs]
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{_W}"><w:body>{"".join(body)}<w:sectPr/></w:body></w:document>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for part, data in (("[Content_Types].xml", _CONTENT_TYPES), ("_rels/.rels", _RELS), ("word/document.xml", xml)):
            # A fixed date: the same findings make the same bytes, so a step run again keeps the same file.
            z.writestr(zipfile.ZipInfo(part, date_time=(1980, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def noted_requests(findings: list[dict[str, Any]]) -> int:
    """How many requests (or whole documents) the note names."""
    return len({(f.get("file"), f.get("request")) for f in findings})
