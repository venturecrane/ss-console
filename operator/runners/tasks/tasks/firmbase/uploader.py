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

* THE TASK RUNNER'S DELIVERIES. The runner's own filings are exempt from ``SMOKEBALL_WRITE`` rows
  (``smokeball_connector/write_record.py``): each task's filed files are recorded instead on its
  ``DELIVERY_PROVEN`` row (``files[]``: file id and sha256, ``workspace_broker/delivery_proof.py``) and its
  kind's ``*_JOB_DELIVERED`` row (``files[]``: sha256, and file id where the kind keeps it). The caller passes
  each as a ``phase: "delivered"`` row; a delivered id counts as created only for a file created within
  :data:`DELIVERY_SPAN` before its delivery (a file the task filed, never a firm file a task only named). A file
  whose current sha256 is one a task delivered UNDER THAT FILE ID is ``operator_content_written`` whenever it
  was created: a task that wrote a new version into an existing file (``Written.delivered_digests``).
* THE BYTES (2026-12-21). A file whose sha256 is bytes the Operator wrote (any content write or delivery) and
  that was created at or after the Operator first wrote them is ``operator_bytes``, whoever owns it: a person
  saving an Operator draft again under their own name does not make its words the firm's.

WHERE THE RECORD SPEAKS. The record began at its first row (``Written.since``): it speaks for a file created
at or after that, never for one created before. For an older file the owner alone speaks: ours when it is the
Operator's own owner, the firm's when that owner is known and differs, and ``before_record_owner_unknown``
(not the firm's, not ours: cannot tell, never stocked) when it is not known. When the own owner is not known
(:func:`own_owner` ``owner_mixed``), files created after the record began are still decided by the record, the
deliveries and the marks.

A SHARED OWNER (2026-12-22, measured on a live seat). The Operator may upload under a firm member's own login:
every file it created carries one id, and that id also owns the member's own papers (``owner_shared``). The
weaker fact still holds: a file whose owner is NOT that id was not uploaded by the Operator (``firm_by_owner``);
a file owned by it says nothing. :func:`own_owner` names the id in both cases; ``exclusive`` says which.

THE SEAT'S START (``seat_since``, the earliest row of any kind in the seat's audit log). The Operator did nothing
on a firm before its first recorded action, so a file created before then is the firm's (``firm_before_seat``),
whoever owns it. Only a file created between the seat's start and the record's, owned by a shared id, stays
``before_record_owner_unknown``. With no seat start known the rule does not apply. The bytes, the record and
the strong marks run first and win.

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
from datetime import datetime, timedelta, timezone
from typing import Any, NamedTuple

#: Every code :func:`verdict` answers.
CODES = (
    "operator_created",  # the record holds the Operator's upload of this file
    "operator_content_written",  # the record holds the Operator writing this file's content
    "operator_owner",  # the file's owner is the Operator's own
    "operator_bytes",  # the file's bytes are bytes the Operator wrote, and it was created after it wrote them
    "operator_copy_of_firm",  # the Operator uploaded it, and every byte it wrote is one of the firm's own files
    "marked_by_properties",  # the file's properties name the Operator or its renderer
    "marked_by_smd_styles",  # the file holds our own style names
    "marked_by_generic_styles",  # the generic renderer style names, with no record and no owner to say otherwise
    "firm_by_record",  # the record or the owner was there to speak, and neither nor the strong marks name us
    "firm_by_marks",  # no record and no owner: the file's marks alone, and they name nobody of ours
    "firm_by_owner",  # created before the record began, and its owner is not the id the Operator writes under
    "firm_before_seat",  # created before the seat's first recorded action: the Operator did nothing there yet
    "before_record_owner_unknown",  # created before the record began, and the Operator's own owner is not known
    "not_judged",  # no record or owner spoke and the file's marks were not read
)
#: The codes that are neither ours nor the firm's: never stocked, and never a firm digest.
UNSURE = ("before_record_owner_unknown",)
#: How long before its delivery a file a task filed can have been created (a task files, reads back and records
#: its proof in one run).
DELIVERY_SPAN = timedelta(days=2)
#: Every code :func:`own_owner` answers.
OWNER_CODES = (
    "owner_known",  # every created file has one owner id, and it owns no older file of anyone else's
    "owner_none",  # no created file's owner was read
    "owner_mixed",  # the created files have more than one owner id
    "owner_shared",  # the one id also owns a file outside the created set that the record speaks for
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
    #: When the record began (its first row's time); "" for no row.
    since: str = ""
    #: Per sha256 the Operator wrote or delivered, the time it first did.
    first_write: Mapping[str, str] = field(default_factory=dict)
    #: Per file id a task delivered, the time of the delivery.
    delivered: Mapping[str, str] = field(default_factory=dict)
    #: Per file id a task delivered, the sha256 it delivered under that id.
    delivered_digests: Mapping[str, frozenset[str]] = field(default_factory=dict)

    @classmethod
    def from_rows(cls, rows: Iterable[Mapping[str, Any]], since: str = "") -> Written:
        """From each row's metadata (``{phase, method, path, returned_id, status, error, body_sha256, ts}``): a
        result of a POST upload with the id it returned, a result of a PUT of a file's content that did not fail,
        and a task's delivered file (``{phase: "delivered", file_id, body_sha256, ts}``). Intent rows, refusals
        and every other path are ignored."""
        created: set[str] = set()
        content: set[str] = set()
        matter_of: dict[str, str] = {}
        digests: dict[str, set[str]] = {}
        first: dict[str, str] = {}
        delivered: dict[str, str] = {}
        by_task: dict[str, set[str]] = {}
        for row in rows:
            if not isinstance(row, Mapping) or row.get("error"):
                continue
            if row.get("phase") == "delivered":
                _delivered(row, first, delivered, digests)
                if row.get("file_id") and row.get("body_sha256"):
                    by_task.setdefault(str(row["file_id"]), set()).add(str(row["body_sha256"]))
                continue
            if row.get("phase") != "result":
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
                    sha = str(row.get("body_sha256") or "")
                    digests.setdefault(fid, set()).add(sha)
                    _first(first, sha, str(row.get("ts") or ""))
        kept = {f: frozenset(d) for f, d in digests.items()}
        tasks = {f: frozenset(d) for f, d in by_task.items()}
        return cls(frozenset(created), frozenset(content), matter_of, True, kept, since, first, delivered, tasks)

    @classmethod
    def unread(cls) -> Written:
        """No record: it speaks for no file."""
        return cls(read=False)

    def made(self, file_id: str, created_at: str | None) -> bool:
        """The Operator created this file: its upload is recorded, or a task delivered it within
        :data:`DELIVERY_SPAN` of the file's creation."""
        if file_id in self.created:
            return True
        at, made = _at(self.delivered.get(file_id)), _at(created_at)
        return at is not None and made is not None and made >= at - DELIVERY_SPAN

    def wrote_first(self, sha256: str | None, created_at: str | None) -> bool:
        """These bytes are the Operator's: it wrote them, and this file was created at or after it first did
        (a file created before holds the firm's bytes the Operator copied later)."""
        first, made = _at(self.first_write.get(sha256 or "")), _at(created_at)
        return first is not None and (made is None or made >= first)

    def before(self, created_at: str | None) -> bool:
        """The file was created before the record began, or when that cannot be told: the record cannot speak."""
        since, made = _at(self.since), _at(created_at)
        return since is None or made is None or made < since

    def by_record(
        self,
        file_id: str,
        firm_digests: frozenset[str] = frozenset(),
        created_at: str | None = None,
        sha256: str | None = None,
    ) -> str | None:
        """The record's code for this file, or None when the record holds no write of it. A file whose every
        content write is recorded with a digest in ``firm_digests`` (the firm's own files' sha256) is a copy:
        the Operator uploaded the firm's bytes and wrote none of its own. A write with no digest is never one."""
        written = self.digests.get(file_id)
        if written and "" not in written and written <= firm_digests:
            return "operator_copy_of_firm"
        if sha256 and sha256 in self.delivered_digests.get(file_id, frozenset()):
            return "operator_content_written"  # a task's version written into this file, whenever it was created
        if self.made(file_id, created_at):
            return "operator_created"
        if file_id in self.content:
            return "operator_content_written"
        return None


def own_owner(
    created_owner_ids: Iterable[str | None], outside_owner_ids: Iterable[str | None]
) -> tuple[str | None, str]:
    """(the id the Operator writes under or None, the code). Named when every created file read has one and the
    same owner id. ``owner_known`` when no file outside the created set that the record speaks for is owned by
    it; ``owner_shared`` when one is (a person's or an integration's login: a file owned by it is no evidence
    either way, but a file owned by another id is not the Operator's upload)."""
    created = list(created_owner_ids)
    ids = {str(i) for i in created if i}
    if not ids:
        return None, "owner_none"
    if len(ids) > 1 or len(ids) != len({str(i or "") for i in created}):
        return None, "owner_mixed"  # two ids, or a created file with none
    (one,) = ids
    if one in {str(i) for i in outside_owner_ids if i}:
        return one, "owner_shared"
    return one, "owner_known"


def verdict(
    file_id: str,
    owner_id: str | None,
    written: Written,
    own_owner_id: str | None,
    marks: Marks | None = None,
    library_copy: bool = False,
    known_firm_digests: frozenset[str] = frozenset(),
    sha256: str | None = None,
    created_at: str | None = None,
    exclusive: bool = True,
    seat_since: str | None = None,
) -> tuple[bool, str]:
    """(the Operator wrote it, the code, one of :data:`CODES`). The bytes, the record, then the owner, unless the
    file is a copy in the firm's Document Library; then the file's marks: its properties, our own style names;
    then where the record speaks (a file created at or after it began, the module doc), else the owner, else
    cannot tell; and the generic style names only when neither the record nor an owner was available.
    ``known_firm_digests``: the sha256 of files known to be the firm's own; a file the Operator uploaded holding
    only those bytes is ``operator_copy_of_firm``, not ours. ``sha256`` and ``created_at``: the file's own.
    ``exclusive``: ``own_owner_id`` is the Operator's alone (``owner_known``), not shared (``owner_shared``).
    ``seat_since``: the seat's first recorded action, or None (module doc)."""
    if not library_copy and written.read:
        if sha256 and sha256 not in known_firm_digests and written.wrote_first(sha256, created_at):
            return True, "operator_bytes"
        code = written.by_record(file_id, known_firm_digests, created_at, sha256)
        if code:
            return code != "operator_copy_of_firm", code
    if not library_copy and exclusive and owner_id and own_owner_id and owner_id == own_owner_id:
        return True, "operator_owner"
    if marks is None:
        return False, "not_judged"
    if marks.properties:
        return True, "marked_by_properties"
    if marks.smd_styles:
        return True, "marked_by_smd_styles"
    if written.read and (library_copy or not written.before(created_at)):
        return False, "firm_by_record"
    if written.read or (owner_id and own_owner_id):
        return before_record(owner_id, own_owner_id, created_at, seat_since)
    if marks.generic_styles:
        return True, "marked_by_generic_styles"
    return False, "firm_by_marks"


def before_record(
    owner_id: str | None, own_owner_id: str | None, created_at: str | None, seat_since: str | None
) -> tuple[bool, str]:
    """A file the record cannot speak for, with no mark of ours and not the exclusive own owner's (module doc,
    A SHARED OWNER and THE SEAT'S START): the firm's when created before the seat's start or owned by another id
    than the one the Operator writes under; else cannot tell."""
    made, start = _at(created_at), _at(seat_since)
    if made is not None and start is not None and made < start:
        return False, "firm_before_seat"
    if owner_id and own_owner_id and owner_id != own_owner_id:
        return False, "firm_by_owner"
    return False, "before_record_owner_unknown"


def _at(value: str | None) -> datetime | None:
    """An ISO time (the record's ``ts``, the case system's ``dateCreated``) as UTC, or None."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        got = datetime.fromisoformat(text.replace("Z", "+00:00").replace(" ", "T"))
    except ValueError:
        return None
    return got if got.tzinfo else got.replace(tzinfo=timezone.utc)


def _first(first: dict[str, str], sha: str, ts: str) -> None:
    if not sha or not ts:
        return
    at, was = _at(ts), _at(first.get(sha))
    if at is not None and (was is None or at < was):
        first[sha] = ts


def _delivered(
    row: Mapping[str, Any], first: dict[str, str], delivered: dict[str, str], digests: dict[str, set[str]]
) -> None:
    ts, fid, sha = str(row.get("ts") or ""), str(row.get("file_id") or ""), str(row.get("body_sha256") or "")
    _first(first, sha, ts)
    if fid and ts:
        if fid not in delivered or (_at(ts) or datetime.max.replace(tzinfo=timezone.utc)) < (
            _at(delivered[fid]) or datetime.max.replace(tzinfo=timezone.utc)
        ):
            delivered[fid] = ts
        if sha:
            digests.setdefault(fid, set()).add(sha)


__all__ = [
    "CODES",
    "DELIVERY_SPAN",
    "OWNER_CODES",
    "UNSURE",
    "Marks",
    "Written",
    "before_record",
    "own_owner",
    "verdict",
]
