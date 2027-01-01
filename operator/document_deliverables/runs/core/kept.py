"""Kept files: bytes a step keeps for the task and later steps read back by reference (D26, D27, D28).

A kept file is stored as ``<state dir>/kept/<task id>/<sha256>``, written whole
(a temporary file, flushed, then renamed) before ``keep`` returns, so a kill
leaves either nothing or the whole file. The same bytes kept twice are one
file. A reference is ``{"name", "sha256", "size"}``; it carries no task, so
the task that may read it is the one whose directory holds it: a reference from
another task finds nothing and is refused.

Every path is opened relative to an already-open directory and never follows a
link: the state directory is the runner's, but what lies under it is written by
step code's choices of bytes, so a link planted there must not lead out of it.
Directories are 0700 and files 0600.

Reading a kept file adds no fingerprint: its bytes are fixed by the sha256
that already rides in the result hash of the step that kept it.

A step's file crosses the pipe in pieces of at most PIECE_BYTES. A keep larger
than one piece is written, piece by piece in order, to ``.part-<id>`` in the
task's directory (the id is the step's own random hex), and the last piece
hashes it and renames it to its sha256. A read larger than one piece is served
a piece at a time by offset; the step checks the whole against its sha256. A
part a kill left behind is removed with the task's other kept files.
"""

from __future__ import annotations

import base64
import binascii
import errno
import hashlib
import os
import re
import shutil
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from document_deliverables.runs.core.runtime import CtxRefused, Runtime, StepRun
from document_deliverables.runs.ports.errors import WorkDeferred
from document_deliverables.runs.ports.kept import MAX_KEPT_BYTES, MAX_WORK_FILE_BYTES, PIECE_BYTES

#: What a step's keep leaves free on the volume. A keep that would pass it, or that meets a full disk while
#: it writes, is never a refused call the step fails on: the task goes back to the queue (``no_space``), the
#: sitting ends, and nothing is half written (a chronology's exhibits filled a workspace volume, 2026-12-07,
#: and the keep failed as "could not be stored: OSError").
KEEP_SPARE_BYTES = 1024**3
NO_SPACE = "no_space"


def _room(rt: Runtime, need: int) -> None:
    """Defer the task (``no_space``) unless the state directory's volume keeps its spare after ``need`` bytes."""
    if shutil.disk_usage(rt.state_dir).free < need + KEEP_SPARE_BYTES:
        raise WorkDeferred(NO_SPACE)


def _full(exc: OSError) -> bool:
    return exc.errno == errno.ENOSPC


def _held(task: int, sha: str, size: int) -> bool:
    """Whether the task already keeps a file of this sha256 and size (a regular file, never a link)."""
    try:
        st = os.stat(sha, dir_fd=task, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return stat.S_ISREG(st.st_mode) and st.st_size == size


MAX_NAME_CHARS = 256
_SHA256 = re.compile(r"[0-9a-f]{64}")
_PART_ID = re.compile(r"[0-9a-f]{32}")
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
def _task_dir(state_dir: Path, task_id: int) -> Iterator[int]:
    # The state directory itself is the runner's configured place and may be reached through a
    # link the operator set up; only what lies under it is refused when it is a link.
    state = os.open(str(state_dir), os.O_RDONLY | os.O_DIRECTORY)
    try:
        with _open_dir("kept", state) as kept, _open_dir(str(task_id), kept) as task:
            yield task
    finally:
        os.close(state)


def _read_at(dir_fd: int, name: str) -> bytes | None:
    """The file's bytes, or None when it is absent. A link in its place raises OSError (ELOOP)."""
    try:
        fd = os.open(name, os.O_RDONLY | _NO_LINK, dir_fd=dir_fd)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as fh:
        return fh.read(MAX_WORK_FILE_BYTES + 1)


def _write_at(dir_fd: int, name: str, data: bytes) -> None:
    tmp = f".{name}.{os.getpid()}.tmp"
    _unlink_quietly(tmp, dir_fd)
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NO_LINK, 0o600, dir_fd=dir_fd)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        # rename replaces a link planted at the final name; it never writes through one.
        os.replace(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except BaseException:
        _unlink_quietly(tmp, dir_fd)  # a full disk must not leave a partial file behind
        raise


def _unlink_quietly(name: str, dir_fd: int) -> None:
    try:
        os.unlink(name, dir_fd=dir_fd)
    except FileNotFoundError:
        pass


@contextmanager
def _existing(state_dir: Path, task_id: int) -> Iterator[tuple[int, int] | None]:
    """(kept directory, task directory) when both exist, else None. Never creates; a link raises (ELOOP)."""
    opened = [os.open(str(state_dir), os.O_RDONLY | os.O_DIRECTORY)]
    try:
        for name in ("kept", str(task_id)):
            try:
                opened.append(os.open(name, _DIR_FLAGS, dir_fd=opened[-1]))
            except FileNotFoundError:
                break
        yield (opened[1], opened[2]) if len(opened) == 3 else None
    finally:
        for fd in opened:
            os.close(fd)


def purge_task(state_dir: Path, task_id: int) -> int:
    """Remove the task's kept files and then its directory; returns how many entries were removed.

    A link is removed as a link, never followed. Anything keep never writes (a
    directory) is left in place, so probe_job still counts it. Nothing calls
    this yet: when a running machine removes kept files is decided with the
    piece that first ships the runner to one.
    """
    removed = 0
    with _existing(state_dir, task_id) as dirs:
        if dirs is None:
            return 0
        kept_fd, task = dirs
        for name in os.listdir(task):
            try:
                os.unlink(name, dir_fd=task)
            except (IsADirectoryError, PermissionError):
                continue
            removed += 1
        if not os.listdir(task):
            os.rmdir(str(task_id), dir_fd=kept_fd)
    return removed


def probe_task(state_dir: Path, task_id: int) -> int:
    """How many entries remain in the task's kept directory; 0 when it is gone. A link raises, never 0."""
    with _existing(state_dir, task_id) as dirs:
        return 0 if dirs is None else len(os.listdir(dirs[1]))


def decode(data_b64: str) -> bytes:
    """The bytes of one piece a step sent, refused when they are not base64 or are over one piece."""
    if len(data_b64) > (PIECE_BYTES + 2) // 3 * 4:
        raise CtxRefused(f"one piece of a kept file is at most {PIECE_BYTES} bytes")
    try:
        data = base64.b64decode(data_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise CtxRefused("keep takes base64 bytes") from exc
    if len(data) > PIECE_BYTES:
        raise CtxRefused(f"one piece of a kept file is at most {PIECE_BYTES} bytes")
    return data


def ctx_keep(
    rt: Runtime, run: StepRun, name: str, data_b64: str, part: str | None = None, offset: int = 0
) -> dict[str, Any]:
    """Ctx.keep on the runner's side: store the bytes for this task and return their reference.

    With ``part``, ``data_b64`` is the last piece of a file whose earlier pieces ``ctx_keep_piece``
    wrote at offsets before ``offset``.
    """
    if not name or len(name) > MAX_NAME_CHARS:
        raise CtxRefused(f"a kept file's name is 1 to {MAX_NAME_CHARS} characters")
    if part is not None:
        return _finish_part(rt, run, name, part, offset, decode(data_b64))
    data = decode(data_b64)
    sha = hashlib.sha256(data).hexdigest()
    try:
        with _task_dir(rt.state_dir, run.task_id) as task:
            try:
                held = _read_at(task, sha)
            except OSError:
                held = None  # a link or something unreadable in its place: the rename below replaces it
            if held is None or hashlib.sha256(held).hexdigest() != sha:
                _room(rt, len(data))
                _write_at(task, sha, data)
    except OSError as exc:
        # A link where a directory should be: the step sees an error and its attempt fails as any
        # refused call does. A full disk defers the task. Neither may reach the runner's loop.
        if _full(exc):
            raise WorkDeferred(NO_SPACE) from exc
        raise CtxRefused(f"kept file {sha[:12]} could not be stored: {type(exc).__name__}") from exc
    return {"name": name, "sha256": sha, "size": len(data)}


def _part_name(part: str) -> str:
    if not isinstance(part, str) or not _PART_ID.fullmatch(part):
        raise CtxRefused("a kept file's part id is 32 hex characters")
    return f".part-{part}"


def _write_piece(task: int, part: str, offset: int, data: bytes) -> int:
    """Append ``data`` at ``offset`` of the part, which must hold exactly ``offset`` bytes. Returns its new size."""
    if offset < 0 or offset + len(data) > MAX_KEPT_BYTES:
        raise CtxRefused(f"a kept file is at most {MAX_KEPT_BYTES} bytes")
    if offset == 0:
        _unlink_quietly(part, task)  # a part a killed attempt left with this id starts again
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NO_LINK
    else:
        flags = os.O_WRONLY | _NO_LINK
    try:
        fd = os.open(part, flags, 0o600, dir_fd=task)
    except FileNotFoundError:
        raise CtxRefused("a kept file's pieces arrive in order, each once") from None
    with os.fdopen(fd, "wb") as fh:
        if os.fstat(fh.fileno()).st_size != offset:
            raise CtxRefused("a kept file's pieces arrive in order, each once")
        fh.seek(offset)
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
        return offset + len(data)


def ctx_keep_piece(rt: Runtime, run: StepRun, part: str, offset: int, data_b64: str) -> int:
    """One piece, not the last, of a keep larger than one piece. Returns the part's size so far."""
    name, data = _part_name(part), decode(data_b64)
    _room(rt, len(data))
    try:
        with _task_dir(rt.state_dir, run.task_id) as task:
            return _write_piece(task, name, int(offset), data)
    except OSError as exc:
        if _full(exc):
            raise WorkDeferred(NO_SPACE) from exc
        raise CtxRefused(f"kept file part could not be stored: {type(exc).__name__}") from exc


def _finish_part(rt: Runtime, run: StepRun, name: str, part: str, offset: int, data: bytes) -> dict[str, Any]:
    tmp = _part_name(part)
    _room(rt, len(data))
    try:
        with _task_dir(rt.state_dir, run.task_id) as task:
            try:
                size = _write_piece(task, tmp, int(offset), data)
                digest = hashlib.sha256()
                fd = os.open(tmp, os.O_RDONLY | _NO_LINK, dir_fd=task)
                with os.fdopen(fd, "rb") as fh:
                    while piece := fh.read(_PIECE):
                        digest.update(piece)
                sha = digest.hexdigest()
                os.replace(tmp, sha, src_dir_fd=task, dst_dir_fd=task)
            except BaseException:
                _unlink_quietly(tmp, task)  # a refused or failed keep leaves no part behind
                raise
    except OSError as exc:
        if _full(exc):
            raise WorkDeferred(NO_SPACE) from exc
        raise CtxRefused(f"kept file could not be stored: {type(exc).__name__}") from exc
    return {"name": name, "sha256": sha, "size": size}


_PIECE = 1024 * 1024


def _sha_of(path: Path) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with open(path, "rb") as fh:
        while piece := fh.read(_PIECE):
            digest.update(piece)
            size += len(piece)
    return digest.hexdigest(), size


def _copy_at(dir_fd: int, name: str, source: Path) -> None:
    tmp = f".{name}.{os.getpid()}.tmp"
    _unlink_quietly(tmp, dir_fd)
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NO_LINK, 0o600, dir_fd=dir_fd)
        with os.fdopen(fd, "wb") as out, open(source, "rb") as fh:
            while piece := fh.read(_PIECE):
                out.write(piece)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except BaseException:
        _unlink_quietly(tmp, dir_fd)
        raise


def keep_path(rt: Runtime, run: StepRun, name: str, source: Path) -> dict[str, Any]:
    """Keep a file a work run left on disk, copied in pieces and never held whole; returns its reference.

    The runner's own call, for ``work``: the bytes cross no pipe, so the ceiling is the work file's. A
    file the volume has no room for (past the spare, or a full disk mid-copy) is moved beside the kept
    files as ``.pending-<sha256>``, which takes no new space, and its reference returned all the same:
    the run is paid for and its reply settles (2026-12-06), and ``work`` defers the step ``no_space``
    until ``keep_pending`` has kept it (review, 2026-12-07: the file was refused and the kind failed on
    a missing file).
    """
    if not name or len(name) > MAX_NAME_CHARS:
        raise CtxRefused(f"a kept file's name is 1 to {MAX_NAME_CHARS} characters")
    try:
        if source.stat().st_size > MAX_WORK_FILE_BYTES:
            raise CtxRefused(f"a work file is at most {MAX_WORK_FILE_BYTES} bytes")
        sha, size = _sha_of(source)
        with _task_dir(rt.state_dir, run.task_id) as task:
            if not _held(task, sha, size):
                _copy_or_set_pending(rt, task, sha, size, source)
    except OSError as exc:
        raise CtxRefused(f"work file could not be stored: {type(exc).__name__}") from exc
    return {"name": name, "sha256": sha, "size": size}


_PENDING = ".pending-"


def _copy_or_set_pending(rt: Runtime, task: int, sha: str, size: int, source: Path) -> None:
    if shutil.disk_usage(rt.state_dir).free >= size + KEEP_SPARE_BYTES:
        try:
            _copy_at(task, sha, source)
            return
        except OSError as exc:
            if not _full(exc):
                raise
    os.rename(str(source), _PENDING + sha, dst_dir_fd=task)  # the same volume: a move, no new bytes


def unkept(state_dir: Path, task_id: int, refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The references among ``refs`` whose file this task does not keep yet."""
    with _existing(state_dir, task_id) as dirs:
        if dirs is None:
            return list(refs)
        return [r for r in refs if not _held(dirs[1], str(r["sha256"]), int(r["size"]))]


def keep_pending(rt: Runtime, run: StepRun, refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep each work file of ``refs`` that waits as pending (``keep_path``); returns those with no pending
    file left to keep (lost meanwhile). Defers the task (``no_space``) while the volume still has no room."""
    lost = []
    with _task_dir(rt.state_dir, run.task_id) as task:
        for ref in refs:
            sha, size = str(ref["sha256"]), int(ref["size"])
            if not _SHA256.fullmatch(sha):
                lost.append(ref)
                continue
            try:
                fd = os.open(_PENDING + sha, os.O_RDONLY | _NO_LINK, dir_fd=task)
            except FileNotFoundError:
                lost.append(ref)
                continue
            try:
                with os.fdopen(fd, "rb") as fh:
                    if not _held(task, sha, size):
                        _room(rt, size)
                        _copy_open(task, sha, fh)
            except OSError as exc:
                if _full(exc):
                    raise WorkDeferred(NO_SPACE) from exc
                raise CtxRefused(f"work file could not be stored: {type(exc).__name__}") from exc
            _unlink_quietly(_PENDING + sha, task)
    return lost


# -- a step's scratch folder, and keeping a file from it by name -------------------------------------
#
# A step that makes a file too large to hold in memory writes it in its own scratch folder,
# ``<state dir>/scratch/<task id>/<attempt id>``, and keeps it by name: the runner copies it from
# disk in pieces, so its bytes never cross the pipe. One attempt of a task runs at a time, so the
# folder of any earlier attempt is removed when a new one is made, and the runner removes the task's
# scratch when each attempt ends (``drop_scratch``). Nothing in it outlives its attempt.

_SCRATCH = "scratch"


def ctx_scratch(rt: Runtime, run: StepRun) -> str:
    """Ctx.scratch on the runner's side: this attempt's folder, made empty (0700) on first ask."""
    task = rt.state_dir / _SCRATCH / str(run.task_id)
    mine = task / str(run.attempt_id)
    try:
        task.mkdir(mode=0o700, parents=True, exist_ok=True)
        for entry in os.listdir(task):
            if entry != str(run.attempt_id):
                _remove_tree(task / entry)  # an earlier attempt's, left by a kill
        mine.mkdir(mode=0o700, exist_ok=True)
    except OSError as exc:
        raise CtxRefused(f"scratch folder could not be made: {type(exc).__name__}") from exc
    return str(mine)


def drop_scratch(state_dir: Path, task_id: int) -> None:
    """Remove the task's scratch folders. Nothing to remove is not an error."""
    _remove_tree(state_dir / _SCRATCH / str(task_id))


def _remove_tree(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.exists():
        shutil.rmtree(path, ignore_errors=True)  # rmtree never follows a link inside the tree


def ctx_keep_file(rt: Runtime, run: StepRun, name: str, file: str) -> dict[str, Any]:
    """Ctx.keep_file on the runner's side: keep the file named ``file`` in this attempt's scratch folder.

    Opened without following a link, its size refused against the step's ceiling before a byte is
    read, then hashed and copied in pieces; returns its reference.
    """
    if not name or len(name) > MAX_NAME_CHARS:
        raise CtxRefused(f"a kept file's name is 1 to {MAX_NAME_CHARS} characters")
    if not file or "/" in file or file in (".", ".."):
        raise CtxRefused("keep_file names a file in the step's scratch folder, by its name there")
    folder = rt.state_dir / _SCRATCH / str(run.task_id) / str(run.attempt_id)
    try:
        dir_fd = os.open(str(folder), _DIR_FLAGS)
    except FileNotFoundError:
        raise CtxRefused("this attempt has no scratch folder: ask for scratch() first") from None
    except OSError as exc:
        raise CtxRefused(f"scratch folder cannot be read safely: {type(exc).__name__}") from exc
    try:
        try:
            fd = os.open(file, os.O_RDONLY | _NO_LINK, dir_fd=dir_fd)
        except FileNotFoundError:
            raise CtxRefused("no such file in the scratch folder") from None
        with os.fdopen(fd, "rb") as fh:
            if os.fstat(fh.fileno()).st_size > MAX_KEPT_BYTES:
                raise CtxRefused(f"a kept file is at most {MAX_KEPT_BYTES} bytes")
            sha, size = _sha_of_open(fh)
            if size > MAX_KEPT_BYTES:  # it grew while it was read
                raise CtxRefused(f"a kept file is at most {MAX_KEPT_BYTES} bytes")
            with _task_dir(rt.state_dir, run.task_id) as task:
                if not _held(task, sha, size):  # kept already (a resume keeps its parts again): nothing to copy
                    _room(rt, size)  # before a byte is copied
                    fh.seek(0)
                    _copy_open(task, sha, fh)
    except OSError as exc:
        if _full(exc):
            raise WorkDeferred(NO_SPACE) from exc
        raise CtxRefused(f"kept file could not be stored: {type(exc).__name__}") from exc
    finally:
        os.close(dir_fd)
    return {"name": name, "sha256": sha, "size": size}


def _sha_of_open(fh: Any) -> tuple[str, int]:
    hasher, size = hashlib.sha256(), 0
    while piece := fh.read(_PIECE):
        hasher.update(piece)
        size += len(piece)
    return hasher.hexdigest(), size


def _copy_open(dir_fd: int, name: str, source: Any) -> None:
    tmp = f".{name}.{os.getpid()}.tmp"
    _unlink_quietly(tmp, dir_fd)
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NO_LINK, 0o600, dir_fd=dir_fd)
        with os.fdopen(fd, "wb") as out:
            hasher = hashlib.sha256()
            while piece := source.read(_PIECE):
                hasher.update(piece)
                out.write(piece)
            out.flush()
            os.fsync(out.fileno())
        if hasher.hexdigest() != name:
            raise CtxRefused("the file changed while it was kept")
        os.replace(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except BaseException:
        _unlink_quietly(tmp, dir_fd)
        raise


class KeptFileRefused(ValueError):
    """A reference this task never kept, whose bytes no longer match, or that cannot be read safely."""


def read_kept(state_dir: Path, task_id: int, ref: dict[str, Any]) -> bytes:
    """The bytes of a kept file of ``job_id``, checked against its reference.

    The one reader of kept files, for Ctx.kept and for a model adapter that
    must hand a referenced file's bytes to its provider (D26): the task is the
    first field of the idem key the adapter is given (``spend.parse_call_idem_key``).
    """
    sha = ref.get("sha256")
    if not isinstance(sha, str) or not _SHA256.fullmatch(sha):
        raise KeptFileRefused("a kept-file reference carries a sha256")
    try:
        with _task_dir(state_dir, task_id) as task:
            data = _read_at(task, sha)
    except OSError as exc:
        raise KeptFileRefused(f"kept file {sha[:12]} cannot be read safely: {type(exc).__name__}") from exc
    if data is None:
        raise KeptFileRefused(f"this task kept no file {sha[:12]}")
    if hashlib.sha256(data).hexdigest() != sha or len(data) != ref.get("size"):
        raise KeptFileRefused(f"kept file {sha[:12]} no longer matches its reference")
    return data


def ctx_kept(rt: Runtime, run: StepRun, ref: dict[str, Any], offset: int | None = None) -> str:
    """Ctx.kept on the runner's side: the bytes of a reference this task kept, base64-encoded.

    A file of at most one piece comes whole, checked against its sha256 here. A larger one comes one
    piece at a time from ``offset``, its size checked here and its sha256 by the step over the whole.
    """
    try:
        size = int(ref.get("size") or 0)
        if size > MAX_KEPT_BYTES:
            # A work file over a step's ceiling is passed on by reference (a work read, a filing),
            # never read whole into a step.
            raise KeptFileRefused(f"a step reads a kept file of at most {MAX_KEPT_BYTES} bytes")
        if offset is None:
            if size > PIECE_BYTES:
                raise KeptFileRefused(f"a kept file over {PIECE_BYTES} bytes is read in pieces")
            data = read_kept(rt.state_dir, run.task_id, ref)
        else:
            data = _read_piece(rt.state_dir, run.task_id, ref, int(offset))
    except KeptFileRefused as exc:
        raise CtxRefused(str(exc)) from exc
    return base64.b64encode(data).decode("ascii")


def _read_piece(state_dir: Path, task_id: int, ref: dict[str, Any], offset: int) -> bytes:
    sha = ref.get("sha256")
    if not isinstance(sha, str) or not _SHA256.fullmatch(sha):
        raise KeptFileRefused("a kept-file reference carries a sha256")
    if offset < 0:
        raise KeptFileRefused("a piece's offset is not negative")
    try:
        with _task_dir(state_dir, task_id) as task:
            try:
                fd = os.open(sha, os.O_RDONLY | _NO_LINK, dir_fd=task)
            except FileNotFoundError:
                raise KeptFileRefused(f"this task kept no file {sha[:12]}") from None
            with os.fdopen(fd, "rb") as fh:
                if os.fstat(fh.fileno()).st_size != ref.get("size"):
                    raise KeptFileRefused(f"kept file {sha[:12]} no longer matches its reference")
                fh.seek(offset)
                return fh.read(PIECE_BYTES)
    except OSError as exc:
        raise KeptFileRefused(f"kept file {sha[:12]} cannot be read safely: {type(exc).__name__}") from exc
