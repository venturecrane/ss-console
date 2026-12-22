"""Whether the Operator wrote a Word file, decided first by what the seat recorded of its own writes.

WHY (measured on the live seat 2026-12-21). Reading the file's own marks (``adopt.operator_authored``) is wrong
both ways: 18 of 84 files the Operator itself uploaded carry an empty creator and none of our style names, and
a firm's own paper can carry the generic style names our renderer also uses (``NAMED_STYLES``), one of them
written before the Operator existed, so 473 of 755 discovery responses were set aside as ours. Two signals
from outside the file were measured there, each covering the other's hole:

* THE SEAT'S WRITE RECORD (audit_log ``SMOKEBALL_WRITE`` rows, ``workspace_broker/audit_verbs.py``): a file the
  Operator created is a ``POST /matters/{m}/documents/files`` result whose ``returned_id`` is the file's id; a
  file whose CONTENT it wrote is a ``PUT /matters/{m}/documents/files/{f}/content`` result. The record began
  2026-09-28 and found 6 of 8 known Operator files. Every upload writes its bytes by that same content PUT,
  recorded with their sha256, so an upload of bytes that are one of the firm's own files is a copy
  (``operator_copy_of_firm``), never authorship. :class:`Written`.
* THE FILE'S OWNER (``ownerId`` on the case system's file and on its listing rows): every file the Operator
  created carries one id. It caught the 2 the record missed. :func:`own_owner` says when that id is known.

A COPY IN THE FIRM'S DOCUMENT LIBRARY is the exception: the Operator uploads the firm's own finals there on
purpose, so a record of that upload, or that owner, says nothing of who wrote the words (``library_copy``).

:func:`verdict` decides one file: by the record or the owner when either speaks; else by the file's marks
(``adopt.marks``), where the properties half and our own style names decide, and the generic style names
decide only when neither the record nor an owner was available (the rule a caller with bytes alone keeps).

Pure: no I/O, stdlib only. Ids are matched by the shape of the path, never by a typed-in id.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, NamedTuple

#: Every code :func:`verdict` answers.
CODES = (
    "operator_created",  # the record holds the Operator's upload of this file
    "operator_content_written",  # the record holds the Operator writing this file's content
    "operator_owner",  # the file's owner is the Operator's own
    "operator_copy_of_firm",  # the Operator uploaded it, and every byte it wrote is one of the firm's own files
    "marked_by_properties",  # the file's properties name the Operator or its renderer
    "marked_by_smd_styles",  # the file holds our own style names
    "marked_by_generic_styles",  # the generic renderer style names, with no record and no owner to say otherwise
    "firm_by_record",  # the record or the owner was there to speak, and neither nor the strong marks name us
    "firm_by_marks",  # no record and no owner: the file's marks alone, and they name nobody of ours
    "not_judged",  # no record or owner spoke and the file's marks were not read
)
#: Every code :func:`own_owner` answers.
OWNER_CODES = (
    "owner_known",  # every created file has one owner id, and it owns no older file of anyone else's
    "owner_none",  # no created file's owner was read
    "owner_mixed",  # the created files have more than one owner id
    "owner_shared",  # the one id also owns a file outside the created set from before the record began
)

#: A file write's path: ``/matters/{m}/documents/files`` (an upload) or ``.../files/{f}/content`` (its content).
_FILES = re.compile(r"(?:^|/)matters/([^/?#]+)/documents/files(?:/([^/?#]+)/content)?/?(?:[?#].*)?$")


class Marks(NamedTuple):
    """What a Word file's own marks say (``adopt.marks``): its properties name us, it holds our own style
    names, it holds the generic renderer style names."""

    properties: bool
    smd_styles: bool
    generic_styles: bool


@dataclass(frozen=True)
class Written:
    """The file ids the Operator created and the ids whose content it wrote, from the write record's rows.
    ``read`` is False when there was no record to read: then it speaks for no file. ``matter_of`` is each id's
    matter, from the path it was written at. ``digests`` is, per file id, the sha256 of each content write's
    bytes: an upload records its bytes' digest on its content PUT (``smokeball_connector/uploads.py``
    ``_begin_upload``), kept on the audit row as ``input_digest``, which the caller passes as ``body_sha256``."""

    created: frozenset[str] = frozenset()
    content: frozenset[str] = frozenset()
    matter_of: Mapping[str, str] = field(default_factory=dict)
    read: bool = True
    digests: Mapping[str, frozenset[str]] = field(default_factory=dict)

    @classmethod
    def from_rows(cls, rows: Iterable[Mapping[str, Any]]) -> Written:
        """From each row's metadata (``{phase, method, path, returned_id, status, error, body_sha256}``): a result of a
        POST upload with the id it returned, and a result of a PUT of a file's content that did not fail.
        Intent rows, refusals and every other path are ignored."""
        created: set[str] = set()
        content: set[str] = set()
        matter_of: dict[str, str] = {}
        digests: dict[str, set[str]] = {}
        for row in rows:
            if not isinstance(row, Mapping) or row.get("phase") != "result" or row.get("error"):
                continue
            status = row.get("status")
            if isinstance(status, int) and status >= 400:
                continue
            m = _FILES.search(str(row.get("path") or ""))
            method = str(row.get("method") or "").upper()
            if m is None:
                continue
            if method == "POST" and m.group(2) is None:
                fid = str(row.get("returned_id") or "").strip()
                into = created
            elif method == "PUT" and m.group(2) is not None:
                fid = m.group(2)
                into = content
            else:
                continue
            if fid:
                into.add(fid)
                matter_of.setdefault(fid, m.group(1))
                if into is content:
                    digests.setdefault(fid, set()).add(str(row.get("body_sha256") or ""))
        kept = {f: frozenset(d) for f, d in digests.items()}
        return cls(frozenset(created), frozenset(content), matter_of, digests=kept)

    @classmethod
    def unread(cls) -> Written:
        """No record: it speaks for no file."""
        return cls(read=False)

    def by_record(self, file_id: str, firm_digests: frozenset[str] = frozenset()) -> str | None:
        """The record's code for this file, or None when the record holds no write of it. A file whose every
        content write is recorded with a digest in ``firm_digests`` (the firm's own files' sha256) is a copy:
        the Operator uploaded the firm's bytes and wrote none of its own. A write with no digest is never one."""
        written = self.digests.get(file_id)
        if written and "" not in written and written <= firm_digests:
            return "operator_copy_of_firm"
        if file_id in self.created:
            return "operator_created"
        if file_id in self.content:
            return "operator_content_written"
        return None


def own_owner(
    created_owner_ids: Iterable[str | None], outside_owner_ids: Iterable[str | None]
) -> tuple[str | None, str]:
    """(the Operator's own owner id or None, the code). Known only when every created file read has one and the
    same owner id, and no file outside the created set from before the record's first row is owned by it (a
    shared id, a person's or an integration's, would name the firm's own papers as ours)."""
    created = list(created_owner_ids)
    ids = {str(i) for i in created if i}
    if not ids:
        return None, "owner_none"
    if len(ids) > 1 or len(ids) != len({str(i or "") for i in created}):
        return None, "owner_mixed"  # two ids, or a created file with none
    (one,) = ids
    if one in {str(i) for i in outside_owner_ids if i}:
        return None, "owner_shared"
    return one, "owner_known"


def verdict(
    file_id: str,
    owner_id: str | None,
    written: Written,
    own_owner_id: str | None,
    marks: Marks | None = None,
    library_copy: bool = False,
    known_firm_digests: frozenset[str] = frozenset(),
) -> tuple[bool, str]:
    """(the Operator wrote it, the code, one of :data:`CODES`). The record, then the owner, unless the file is a
    copy in the firm's Document Library; then the file's marks: its properties, our own style names, and the
    generic style names only when neither the record nor an owner was available. ``known_firm_digests``: the
    sha256 of files known to be the firm's own; a file the Operator uploaded holding only those bytes is
    ``operator_copy_of_firm``, not ours: its bytes are the firm's file's."""
    if not library_copy:
        code = written.by_record(file_id, known_firm_digests) if written.read else None
        if code:
            return code != "operator_copy_of_firm", code
        if owner_id and own_owner_id and owner_id == own_owner_id:
            return True, "operator_owner"
    if marks is None:
        return False, "not_judged"
    if marks.properties:
        return True, "marked_by_properties"
    if marks.smd_styles:
        return True, "marked_by_smd_styles"
    if written.read or (owner_id and own_owner_id):
        return False, "firm_by_record"
    if marks.generic_styles:
        return True, "marked_by_generic_styles"
    return False, "firm_by_marks"


__all__ = ["CODES", "OWNER_CODES", "Marks", "Written", "own_owner", "verdict"]
