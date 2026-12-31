"""A file too large for the seat's own route, filed from the workspace's own disk (seat_calls ``op_file``,
``op_file_version``). The switch is the connector's own read limit (``smokeball_connector.client
._MAX_DOWNLOAD_BYTES``, read from this checkout's source): above it the bytes do not go through the seat.

The seat begins the upload (``begin_add_file`` / ``begin_add_file_version``: the presigned URL and the upload's
intent row), this process PUTs the bytes, and the seat ends it (``end_upload``): with success only once the file
reads back by id at our sha256, otherwise with the error. The URL is a credential: it lives in this process's
memory for one PUT, never in a log, an argument, an answer or a file. A seat whose connector has no halves answers
``seat_older`` and the file goes by the seat's own route, as before.

A new file's begin is recorded before its PUT (``begun``, the finish's own: the file id, its folder, our sha256 and
the open intent, never the URL), so a finish cut short between them completes that same file on its next try,
never a second one beside it.
"""

from __future__ import annotations

import ast
import hashlib
import json
import shutil
import time
from functools import cache
from pathlib import Path
from typing import Any

from document_deliverables.support.seat_scripts import BEGIN_FILE_SCRIPT, BEGIN_VERSION_SCRIPT, END_SCRIPT, FILE_SCRIPT
from document_deliverables.support.seat_scripts import META_SCRIPT, VERSION_SCRIPT

SEAT_OLDER = "seat_older"
#: A begun file whose PUT may have landed and reads no bytes yet: the finish tries again later, nothing ended.
UPLOAD_PENDING = "upload_pending"
#: A PUT the store answered with a refusal, or that never reached it (a connect error or connect timeout, a DNS
#: failure among them): none of its bytes were stored.
UPLOAD_REFUSED = "upload_refused"
_NOTHING_STORED = ("not_https", "put_http_", "put_ConnectError", "put_ConnectTimeout")
#: How long a PUT that went out may read no bytes before ours are sent once more, as a version of that same file.
#: No PUT of ours can still be running then: the finish lock is held across every try.
RESEND_AFTER_S = 600.0
#: Sends of one begun file that went out (and, apart, ones the store refused), the first included, before a
#: file that never reads back ends a failure, not a wait.
SENDS = 2
#: That failure: the finish hands it back (finish_from ``file_all``: ``help_filing_unproven``).
NEVER_READ = "upload_never_read"
#: The begun file no longer where its begin left it (moved or deleted by the firm): its record dropped and one fresh
#: begin made (``FRESH`` in the new record); gone again, the finish ends it.
GONE, FRESH = "begun_file_gone", "fresh_begin"
#: In a begin's record: when its file's own record first could not be read (``_unread``).
UNREAD_AT = "unread_at"
#: Each read or write of the PUT may wait this long; the whole upload has no wall of its own.
PUT_TIMEOUT_S = 120.0
_LIMIT_NAME = "_MAX_DOWNLOAD_BYTES"


@cache
def read_limit(repo: Path) -> int:
    """The connector's read limit, as its own source says it (a product of whole numbers)."""
    source = repo / "operator/connectors/smokeball/smokeball_connector/client.py"
    for node in ast.parse(source.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == _LIMIT_NAME for t in node.targets):
            return _product(node.value)
    raise ValueError(f"the connector names no {_LIMIT_NAME}")


def _product(node: ast.expr) -> int:
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        return _product(node.left) * _product(node.right)
    raise ValueError(f"{_LIMIT_NAME} is not a product of whole numbers")


def _now() -> float:
    return time.time()


def put_presigned(url: str, path: Path, size: int) -> None:
    """The bytes at ``path`` PUT to a presigned URL, streamed from disk: no auth, an EMPTY ``Content-Type`` (it
    is not part of the signed request) and the length given, never chunked. Raises with no URL in its words."""
    import httpx

    if not url.startswith("https://"):
        raise ValueError("not_https")
    try:
        with path.open("rb") as body:
            resp = httpx.put(
                url, content=body, headers={"Content-Type": "", "Content-Length": str(size)}, timeout=PUT_TIMEOUT_S
            )
    except httpx.HTTPError as exc:
        raise RuntimeError(f"put_{type(exc).__name__}") from None
    if resp.status_code >= 400:
        raise RuntimeError(f"put_http_{resp.status_code}")


class UploadOps:
    """Mixed into RealSeat (seat_calls.py): its ``file`` and ``file_version`` ops, both routes. Uses its ``repo``,
    ``log``, ``scratch``, ``_connector``, ``_remote_sha``, ``_placed`` and ``_ssh_seat``."""

    repo: Path
    log: Any
    scratch: Path
    _connector: Any
    _remote_sha: Any
    _placed: Any
    _ssh_seat: Any

    def _too_large(self, size: int) -> bool:
        return size > read_limit(self.repo)

    def op_file(
        self, matter_id: str, folder_id: str, folder_name: str, name: str, path: str, begun: str = ""
    ) -> dict[str, Any]:
        """``begun``: where a file sent from this disk records its begin, the finish's own (seat_upload.py)."""
        data = Path(path).read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        resumed = bool(begun) and Path(begun).exists()  # a begin of ours: that file by id, its intent ended there
        if folder_id and not resumed:  # this name in this folder, read back by id at these bytes, is this filing
            there = self._read_back(matter_id, folder_id, name, sha, len(data), tries=1)
            if there.get("sha256") == sha:
                return there
        if resumed or self._too_large(len(data)):
            direct = self._file_direct(matter_id, folder_id, folder_name, name, path, sha, begun)
            if direct is not None:
                return direct
        spool = f"/tmp/smd-workrunner-{sha[:16]}"
        with self._placed(spool, data, owner="hermes") as placed:
            if not placed:
                return {"ok": False, "error": "spool_failed"}
            got = self._connector(FILE_SCRIPT, matter_id, folder_id, folder_name, spool, name)
        if not got.get("ok"):
            return got
        return self._read_back(matter_id, str(got["folder_id"]), name, sha, len(data))

    def _read_back(
        self, matter_id: str, folder_id: str, name: str, sha: str, size: int, tries: int = 0
    ) -> dict[str, Any]:
        from tasks import filing  # pyright: ignore[reportMissingImports] - the task runner, from this checkout
        from tasks.proof import readback  # pyright: ignore[reportMissingImports] - the task runner, from this checkout

        scratch = self.scratch
        scratch.mkdir(parents=True, exist_ok=True)
        try:
            row = filing.prove_one(
                self._ssh_seat(), matter_id, folder_id, name, sha, size, scratch,
                tries=tries or readback.READBACK_TRIES, pause=readback.READBACK_PAUSE_SECONDS,
            )  # fmt: skip
        except readback.ReadbackMismatch:
            return {"ok": True, "folder_id": folder_id, "name": name, "bytes": size, "sha256": "mismatch"}
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        if row is None:
            return {"ok": False, "error": "not_read_back", "folder_id": folder_id}
        return {
            "ok": True,
            "folder_id": folder_id,
            "file_id": str(row["id"]),
            "name": name,
            "bytes": size,
            "sha256": sha,
        }

    def op_file_version(self, matter_id: str, file_id: str, base_sha256: str, path: str) -> dict[str, Any]:
        """A new version of a delivered file, in place: ``ok`` with the read-back, else a code."""
        data = Path(path).read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        meta = self._connector(META_SCRIPT, matter_id, file_id)
        if not meta.get("ok") or not meta.get("version"):
            return {"ok": False, "error": "spool_failed"}  # nothing read, nothing sent: safe to try again
        if meta.get("deleted") or Path(str(meta["name"])).suffix.lower() != Path(path).suffix.lower():
            return {"ok": False, "error": "delivered_file_gone"}
        current = self._remote_sha(matter_id, file_id)
        done = {"ok": True, "folder_id": meta["folder_id"], "file_id": file_id, "name": meta["name"]}
        done["bytes"] = len(data)
        if current == sha:
            return {**done, "sha256": sha}  # already this revision: the same filing, never a second version
        if current != base_sha256:
            return {"ok": False, "error": "delivered_file_changed"}  # the firm changed it after the revision read it
        if self._too_large(len(data)):
            failed = self._version_direct(matter_id, file_id, meta, path, sha)
            if failed == "not_read_back":
                return {**done, "sha256": "mismatch"}
            if failed is not None:
                return {**done, "sha256": sha} if failed == "" else {"ok": False, "error": failed}
        spool = f"/tmp/smd-workrunner-{sha[:16]}"
        with self._placed(spool, data, owner="hermes") as placed:
            if not placed:
                return {"ok": False, "error": "spool_failed"}
            args = (matter_id, file_id, meta["version"], meta["folder_id"], meta["name"], spool)
            sent = self._connector(VERSION_SCRIPT, *args)
        if not sent.get("ok"):
            return {"ok": False, "error": "version_refused"}
        return {**done, "sha256": sha if self._version_landed(matter_id, file_id, sha) else "mismatch"}

    def _version_landed(self, matter_id: str, file_id: str, sha: str) -> bool:
        """Whether the file by id reads back at our bytes, with the same tries and pause a new file's
        read-back takes (``op_file``, tasks/proof/readback.py): the practice system materializes a new
        version some time after the upload, and one read at once found the old bytes (2026-12-06, the
        version there minutes later). Never a second upload: a read-back that never matches opens help."""
        from tasks.proof import readback  # pyright: ignore[reportMissingImports] - the task runner, from this checkout

        for attempt in range(readback.READBACK_TRIES):
            if attempt:
                time.sleep(readback.READBACK_PAUSE_SECONDS)
            if self._remote_sha(matter_id, file_id) == sha:
                return True
        return False

    def _file_direct(
        self, matter_id: str, folder_id: str, folder_name: str, name: str, path: str, sha: str, begun: str
    ) -> dict[str, Any] | None:
        """A new file from this disk; None when the seat is older (its own route then). ``begun``: where this
        filing's begin is recorded, the finish's own."""
        mark = Path(begun) if begun else None
        held = _read(mark)
        fresh = bool(held and held.get(FRESH))
        if held and held.get("sha256") == sha and held.get("file_id"):
            done = self._complete(matter_id, name, path, sha, held, mark)
            if done.get("error") != GONE or fresh:
                return done  # a second begun file gone is an ordinary failure: the finish ends it
            fresh = True  # the firm moved or deleted the placeholder, nothing of ours on it: one fresh begin
        got = self._connector(BEGIN_FILE_SCRIPT, matter_id, folder_id, folder_name, name, sha)
        if got.get("error") == SEAT_OLDER:
            return None
        url = got.pop("url", "")
        if not got.get("ok") or not got.get("file_id"):
            if got.get("write"):
                self._end(got["write"], "no_file_id")
            return {"ok": False, "error": "begin_failed"}
        held = (
            {k: got.get(k) for k in ("file_id", "folder_id", "write")}
            | {"sha256": sha}
            | ({FRESH: True} if fresh else {})
        )
        _write(mark, held)  # before the PUT: a cut short begin is completed, never begun again
        return self._send(matter_id, url, path, sha, held, mark, name)

    def _complete(
        self, matter_id: str, name: str, path: str, sha: str, held: dict[str, Any], mark: Path | None
    ) -> dict[str, Any]:
        """A begin cut short before it was ended, that same file: its bytes read first, with the read-back's own
        tries. Ours: done. Any other bytes (a firm's edit saved on it since): ``begun_file_changed``, nothing sent.
        None readable: ours are sent (a version of that file) when no PUT of ours stored anything, or when one that
        went out (``sent_at``) still reads nothing ``RESEND_AFTER_S`` later; until then ``upload_pending``, the
        open intent left as it is. After ``SENDS`` sends that never read back: ``upload_never_read``, no wait."""
        file_id = str(held["file_id"])
        now = self._current(matter_id, file_id)
        if now == sha:  # the PUT landed and its end was lost
            self._end(held.get("write"), None)
            return self._done(held, name, path, mark)
        if now is not None:
            self._end(held.get("write"), "begun_file_changed")
            _write(mark, {**held, "write": None})
            return {"ok": False, "error": "begun_file_changed", "folder_id": held.get("folder_id")}
        sent_at, sends = held.get("sent_at"), int(held.get("sends") or 0)
        if sent_at is not None and _now() - float(sent_at) < RESEND_AFTER_S:
            return {"ok": False, "error": UPLOAD_PENDING, "folder_id": held.get("folder_id")}  # it may yet read
        if sent_at is not None and sends >= SENDS:
            self._end(held.get("write"), NEVER_READ)
            _write(mark, {**held, "write": None})
            return {"ok": False, "error": NEVER_READ, "folder_id": held.get("folder_id")}
        meta = self._connector(META_SCRIPT, matter_id, file_id)
        if not meta.get("ok") and self._listed(matter_id, file_id) is not False:
            return self._unread(held, mark)  # a read that failed, never "gone": a fresh begin could leave two
        if not meta.get("ok") or meta.get("deleted") or meta.get("folder_id") != held.get("folder_id"):
            return {"ok": False, "error": GONE}  # read: deleted, moved, or listed nowhere on the matter
        _write(mark, held := {k: v for k, v in held.items() if k != UNREAD_AT})
        if (again := self._remote_sha(matter_id, file_id)) is not None:  # read again just before sending
            self._end(held.get("write"), None if again == sha else "begun_file_changed")
            _write(mark, {**held, "write": None})
            if again == sha:
                return self._done(held, name, path, mark)
            return {"ok": False, "error": "begun_file_changed", "folder_id": held.get("folder_id")}
        # Nothing of ours is there: no PUT ever stored, or one that went out still reads nothing after the wait.
        self._end(held.get("write"), "not_read_back" if sent_at is not None else "not_uploaded")
        _write(mark, held := {**held, "write": None})
        got = self._connector(BEGIN_VERSION_SCRIPT, matter_id, file_id, meta["version"], meta["folder_id"],
                              meta["name"], sha)  # fmt: skip
        url = got.pop("url", "")
        if not got.get("ok"):
            _write(mark, {**held, "write": None})
            return {"ok": False, "error": "begin_failed"}
        held = {**held, "write": got.get("write")}
        _write(mark, held)
        return self._send(matter_id, url, path, sha, held, mark, name)

    def _listed(self, matter_id: str, file_id: str) -> bool | None:
        """Whether the matter's listing holds the file (not deleted); None when the listing cannot be read."""
        try:
            rows = self._ssh_seat().list_files(matter_id)
        except Exception:  # noqa: BLE001 - any failure of the listing is "unread", never "gone"
            return None
        return any(str(r.get("id")) == file_id and not r.get("deleted") for r in rows)

    def _unread(self, held: dict[str, Any], mark: Path | None) -> dict[str, Any]:
        """The begun file's own record could not be read: ``upload_pending`` from the first such read for
        ``SENDS`` x ``RESEND_AFTER_S``, then ``upload_never_read`` (the finish ends it)."""
        first = float(held.get(UNREAD_AT) or _now())
        _write(mark, {**held, UNREAD_AT: first})
        if _now() - first < SENDS * RESEND_AFTER_S:
            return {"ok": False, "error": UPLOAD_PENDING, "folder_id": held.get("folder_id")}
        self._end(held.get("write"), NEVER_READ)
        return {"ok": False, "error": NEVER_READ, "folder_id": held.get("folder_id")}

    def _current(self, matter_id: str, file_id: str) -> str | None:
        """The file's bytes' sha256 by id, read with the read-back's own tries and pause; None if none read."""
        from tasks.proof import readback  # pyright: ignore[reportMissingImports] - the task runner, from this checkout

        for attempt in range(readback.READBACK_TRIES):
            if attempt:
                time.sleep(readback.READBACK_PAUSE_SECONDS)
            got = self._remote_sha(matter_id, file_id)
            if got is not None:
                return got
        return None

    def _send(
        self, matter_id: str, url: str, path: str, sha: str, held: dict[str, Any], mark: Path | None, name: str
    ) -> dict[str, Any]:
        went = {"sent_at": _now(), "sends": int(held.get("sends") or 0) + 1}
        _write(mark, {**held, **went})  # from here our bytes may land: a retry waits for them before sending again
        failed = self._upload(matter_id, str(held["file_id"]), url, held.get("write"), path, sha)
        if failed:
            # ended; a later try completes the same file: at once if nothing was stored, else after the wait
            refused = int(held.get("refused") or 0) + (failed == UPLOAD_REFUSED)
            _write(mark, {**held, "write": None, "refused": refused} | ({} if failed == UPLOAD_REFUSED else went))
            again = mark is not None and refused < SENDS  # a begin recorded: the next try is this same file
            return {"ok": False, "error": UPLOAD_PENDING if again else failed, "folder_id": held.get("folder_id")}
        return self._done(held, name, path, mark)

    def _version_direct(self, matter_id: str, file_id: str, meta: dict[str, Any], path: str, sha: str) -> str | None:
        """A new version from this disk: "" when it landed, an error code, or None when the seat is older."""
        got = self._connector(BEGIN_VERSION_SCRIPT, matter_id, file_id, meta["version"], meta["folder_id"],
                              meta["name"], sha)  # fmt: skip
        if got.get("error") == SEAT_OLDER:
            return None
        url = got.pop("url", "")
        if not got.get("ok"):
            return "version_refused"
        return self._upload(matter_id, file_id, url, got.get("write"), path, sha) or ""

    def _upload(self, matter_id: str, file_id: str, url: str, write: Any, path: str, sha: str) -> str | None:
        """The PUT, then the end: success only once the file reads back by id at ``sha``. None, or the code."""
        try:
            put_presigned(url, Path(path), Path(path).stat().st_size)
        except (ValueError, RuntimeError) as exc:  # our own codes only: put_presigned never words the URL
            self._end(write, str(exc) or type(exc).__name__)
            refused = str(exc).startswith(_NOTHING_STORED)  # answered, or never reached: nothing stored
            return UPLOAD_REFUSED if refused else "upload_failed"
        except OSError as exc:
            self._end(write, type(exc).__name__)
            return "upload_failed"
        landed = self._version_landed(matter_id, file_id, sha)
        self._end(write, None if landed else "not_read_back")
        return None if landed else "not_read_back"

    def _end(self, write: Any, error: str | None) -> None:
        if not write:
            return
        got = self._connector(END_SCRIPT, json.dumps(write), json.dumps(error))
        if not got.get("ok"):
            self.log(f"seat upload end: {got.get('error') or 'failed'}")

    @staticmethod
    def _done(held: dict[str, Any], name: str, path: str, mark: Path | None) -> dict[str, Any]:
        if mark is not None:
            mark.unlink(missing_ok=True)
        return {"ok": True, "folder_id": str(held.get("folder_id") or ""), "file_id": str(held["file_id"]),
                "name": name, "bytes": Path(path).stat().st_size, "sha256": held["sha256"]}  # fmt: skip


def _read(mark: Path | None) -> dict[str, Any] | None:
    try:
        got = json.loads(mark.read_text(encoding="utf-8")) if mark is not None else None
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def _write(mark: Path | None, held: dict[str, Any]) -> None:
    if mark is None:
        return
    mark.parent.mkdir(parents=True, exist_ok=True)
    part = mark.with_name(mark.name + ".part")
    part.write_text(json.dumps(held, sort_keys=True), encoding="utf-8")
    part.replace(mark)


__all__ = ["SEAT_OLDER", "UploadOps", "put_presigned", "read_limit"]
