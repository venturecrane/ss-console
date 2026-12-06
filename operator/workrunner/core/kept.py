"""Kept files: bytes a step keeps for the job and later steps read back by reference (D26, D27, D28).

A kept file is stored as ``<state dir>/kept/<job id>/<sha256>``, written whole
(a temporary file, flushed, then renamed) before ``keep`` returns, so a kill
leaves either nothing or the whole file. The same bytes kept twice are one
file. A reference is ``{"name", "sha256", "size"}``; it carries no job, so
the job that may read it is the one whose directory holds it: a reference from
another job finds nothing and is refused.

Every path is opened relative to an already-open directory and never follows a
link: the state directory is the runner's, but what lies under it is written by
step code's choices of bytes, so a link planted there must not lead out of it.
Directories are 0700 and files 0600.

Reading a kept file adds no fingerprint: its bytes are fixed by the sha256
that already rides in the result hash of the step that kept it.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from workrunner.core.runtime import CtxRefused, Runtime, StepRun
from workrunner.ports.kept import MAX_KEPT_BYTES

MAX_NAME_CHARS = 256
_SHA256 = re.compile(r"[0-9a-f]{64}")
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_NO_LINK = getattr(os, "O_CLOEXEC", 0) | os.O_NOFOLLOW


@contextmanager
def _open_dir(name: str, parent: int) -> Iterator[int]:
    """Open (making it 0700 if absent) one directory, refusing a link in its place."""
    try:
        os.mkdir(name, 0o700, dir_fd=parent)
    except FileExistsError:
        pass
    fd = os.open(name, _DIR_FLAGS, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _job_dir(state_dir: Path, job_id: int) -> Iterator[int]:
    # The state directory itself is the runner's configured place and may be reached through a
    # link the operator set up; only what lies under it is refused when it is a link.
    state = os.open(str(state_dir), os.O_RDONLY | os.O_DIRECTORY)
    try:
        with _open_dir("kept", state) as kept, _open_dir(str(job_id), kept) as job:
            yield job
    finally:
        os.close(state)


def _read_at(dir_fd: int, name: str) -> bytes | None:
    """The file's bytes, or None when it is absent. A link in its place raises OSError (ELOOP)."""
    try:
        fd = os.open(name, os.O_RDONLY | _NO_LINK, dir_fd=dir_fd)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as fh:
        return fh.read(MAX_KEPT_BYTES + 1)


def _write_at(dir_fd: int, name: str, data: bytes) -> None:
    tmp = f".{name}.{os.getpid()}.tmp"
    try:
        os.unlink(tmp, dir_fd=dir_fd)
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NO_LINK, 0o600, dir_fd=dir_fd)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    # rename replaces a link planted at the final name; it never writes through one.
    os.replace(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)


def decode(data_b64: str) -> bytes:
    """The bytes a step sent, refused when they are not base64 or are over the ceiling."""
    if len(data_b64) > (MAX_KEPT_BYTES + 2) // 3 * 4:
        raise CtxRefused(f"a kept file is at most {MAX_KEPT_BYTES} bytes")
    try:
        return base64.b64decode(data_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise CtxRefused("keep takes base64 bytes") from exc


def ctx_keep(rt: Runtime, run: StepRun, name: str, data_b64: str) -> dict[str, Any]:
    """Ctx.keep on the runner's side: store the bytes for this job and return their reference."""
    if not name or len(name) > MAX_NAME_CHARS:
        raise CtxRefused(f"a kept file's name is 1 to {MAX_NAME_CHARS} characters")
    data = decode(data_b64)
    if len(data) > MAX_KEPT_BYTES:
        raise CtxRefused(f"a kept file is at most {MAX_KEPT_BYTES} bytes")
    sha = hashlib.sha256(data).hexdigest()
    try:
        with _job_dir(rt.state_dir, run.job_id) as job:
            try:
                held = _read_at(job, sha)
            except OSError:
                held = None  # a link or something unreadable in its place: the rename below replaces it
            if held is None or hashlib.sha256(held).hexdigest() != sha:
                _write_at(job, sha, data)
    except OSError as exc:
        # A full disk or a link where a directory should be: the step sees an error and its
        # attempt fails as any refused call does. It must never reach the runner's loop.
        raise CtxRefused(f"kept file {sha[:12]} could not be stored: {type(exc).__name__}") from exc
    return {"name": name, "sha256": sha, "size": len(data)}


class KeptFileRefused(ValueError):
    """A reference this job never kept, whose bytes no longer match, or that cannot be read safely."""


def read_kept(state_dir: Path, job_id: int, ref: dict[str, Any]) -> bytes:
    """The bytes of a kept file of ``job_id``, checked against its reference.

    The one reader of kept files, for Ctx.kept and for a model adapter that
    must hand a referenced file's bytes to its provider (D26): the job is the
    first field of the idem key the adapter is given (``spend.parse_call_idem_key``).
    """
    sha = ref.get("sha256")
    if not isinstance(sha, str) or not _SHA256.fullmatch(sha):
        raise KeptFileRefused("a kept-file reference carries a sha256")
    try:
        with _job_dir(state_dir, job_id) as job:
            data = _read_at(job, sha)
    except OSError as exc:
        raise KeptFileRefused(f"kept file {sha[:12]} cannot be read safely: {type(exc).__name__}") from exc
    if data is None:
        raise KeptFileRefused(f"this job kept no file {sha[:12]}")
    if hashlib.sha256(data).hexdigest() != sha or len(data) != ref.get("size"):
        raise KeptFileRefused(f"kept file {sha[:12]} no longer matches its reference")
    return data


def ctx_kept(rt: Runtime, run: StepRun, ref: dict[str, Any]) -> str:
    """Ctx.kept on the runner's side: the bytes of a reference this job kept, base64-encoded."""
    try:
        data = read_kept(rt.state_dir, run.job_id, ref)
    except KeptFileRefused as exc:
        raise CtxRefused(str(exc)) from exc
    return base64.b64encode(data).decode("ascii")
