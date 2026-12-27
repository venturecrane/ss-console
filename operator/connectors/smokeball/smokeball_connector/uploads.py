"""A file upload in two halves (``SmokeballClient.begin_add_file`` / ``begin_add_file_version``, then
``end_upload``), so the bytes can go from wherever they are held: the seat mints the presigned URL and records the
upload's intent; the caller PUTs the bytes; the outcome lands on the intent's own ``write_id``, from this process or
another. ``add_file`` and ``add_file_version`` (client.py) are these same halves around their own PUT."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .write_record import WriteNotRecorded, WriteRecord, refuse_paused_write, refuse_proof_run_write

#: An upload's audit path (:meth:`SmokeballClient._begin_upload`): the file it writes is its own.
_UPLOAD_PATH = re.compile(r"/matters/[^/]+/documents/files/([^/]*)/content")


@dataclass(frozen=True)
class PendingUpload:
    """An upload begun and not yet ended (:meth:`SmokeballClient.begin_add_file`): the file it writes, the presigned
    URL its bytes go to, and the audit intent :meth:`SmokeballClient.end_upload` finishes. The URL is a credential:
    it is kept out of ``repr`` and never logged, printed to a log or recorded; a caller passes it on in memory or
    over a pipe only."""

    file_id: str | None
    url: str = field(repr=False)
    write: dict[str, Any] = field(repr=False)
    version_before: str = ""


def _write_error() -> type[Exception]:
    from .client import SmokeballWriteError  # the client's own error; client.py imports this module

    return SmokeballWriteError


class UploadHalves:
    """Mixed into SmokeballClient: uses its ``request``."""

    request: Any

    def begin_add_file(
        self, matter_id: str, file_name: str, sha256: str, *, folder_id: str | None = None
    ) -> PendingUpload:
        """The first half of :meth:`add_file`: the metadata POST, then the upload's intent row (``WriteRecord``),
        keyed by the ``fileId`` the POST returned and carrying ``sha256``, the digest of the bytes to be sent. The
        PUT of those bytes to ``url`` (empty ``Content-Type``, no auth) and :meth:`end_upload` are the caller's.

        The bytes are the filing itself, and they go to a presigned URL rather than through request(), so they get
        their own recorded pair: intent before the PUT, the outcome after. A begin with no end (the uploader died)
        reads as any write whose outcome is unknown: the intent row alone. A proof run is refused at the POST
        (``request``), before anything is sent, as before the halves."""
        body: dict[str, Any] = {"fileName": file_name}
        if folder_id is not None:
            body["folderId"] = folder_id
        info = self.request("POST", f"/matters/{matter_id}/documents/files", json=body)
        if not isinstance(info, dict) or not info.get("uploadUrl"):
            raise _write_error()(
                f"add_file: metadata POST did not return an uploadUrl (matter {matter_id!r}, file {file_name!r})"
            )
        return self._begin_upload(matter_id, info.get("fileId"), str(info["uploadUrl"]), sha256)

    def begin_add_file_version(
        self,
        matter_id: str,
        file_id: str,
        sha256: str,
        *,
        expected_version: str,
        expected_folder: str | None = None,
        expected_name: str | None = None,
    ) -> PendingUpload:
        """The first half of :meth:`add_file_version`: the compare-and-stop read, the presign for THIS file, then
        the upload's intent row carrying ``sha256``. Nothing is minted when the compare stops."""
        meta = self.request("GET", f"/matters/{matter_id}/documents/files/{file_id}")
        meta = meta if isinstance(meta, dict) else {}
        current = str(meta.get("versionId") or "")
        why = []
        if not expected_version or current != expected_version:
            why.append("its version changed")
        if meta.get("isDeleted") is not False:
            why.append("it reads deleted (or its state is unknown)")
        if expected_folder is not None and str((meta.get("folder") or {}).get("id") or "") != expected_folder:
            why.append("it is in another folder")
        if expected_name is not None and f"{meta.get('name') or ''}{meta.get('fileExtension') or ''}" != expected_name:
            why.append("it has another name")
        if why:
            raise _write_error()(f"add_file_version: file {file_id!r}: {'; '.join(why)}; nothing sent")
        refuse_proof_run_write("PUT", "presigned upload")  # after the compare: its own refusal and words stand
        refuse_paused_write("PUT", "presigned upload")  # the address is asked for with a GET, so request() does not
        info = self.request("GET", f"/matters/{matter_id}/documents/files/{file_id}/upload")
        if not isinstance(info, dict) or info.get("fileId") != file_id or not info.get("uploadUrl"):
            raise _write_error()(
                f"add_file_version: the upload answer for file {file_id!r} names another file or no URL; nothing sent"
            )
        return self._begin_upload(matter_id, file_id, str(info["uploadUrl"]), sha256, version_before=current)

    def _begin_upload(
        self, matter_id: str, file_id: str | None, url: str, sha256: str, *, version_before: str = ""
    ) -> PendingUpload:
        upload = WriteRecord(
            "PUT", f"/matters/{matter_id}/documents/files/{file_id or ''}/content", matter_id, None, body_sha256=sha256
        )
        upload.begin()
        return PendingUpload(file_id, url, upload.state(), version_before)

    def end_upload(self, write: Any, *, error: str | None = None) -> dict[str, Any]:
        """The second half: the upload's outcome row, on the intent's own ``write_id`` (``write`` is
        :attr:`PendingUpload.write`, from this process or the one that began it), the file named by the intent's
        own path. ``error`` is the failure, without the URL; only ``None`` is a success. Never raises: ``{"ok":
        True}``, or ``{"ok": False, "error": "bad_state" | "no_writer" | "not_recorded"}``."""
        try:
            record = WriteRecord.resume(write)
            uploaded = _UPLOAD_PATH.fullmatch(record.base["path"])
            if uploaded is None:
                raise ValueError("not an upload's intent")
        except ValueError:
            return {"ok": False, "error": "bad_state"}
        except WriteNotRecorded:
            return {"ok": False, "error": "no_writer"}
        if error is not None:
            landed = record.finish(None, error=error.strip() or "unknown_error")
        else:
            landed = record.finish(200, {"fileId": uploaded.group(1) or None})
        return {"ok": True} if landed else {"ok": False, "error": "not_recorded"}


__all__ = ["PendingUpload", "UploadHalves"]
