"""How the Caretaker puts files on the volume, as root.

Two ways, and every installer uses one of them:

* a folder per version and a ``current`` link: everything lands in a staging
  folder, the finished folder is renamed into place, and one rename of the link
  is the moment the new version is the one in use (:func:`commit`);
* a single file, replaced by one rename (:func:`replace_file`).

Either way a reader sees the whole old thing or the whole new thing, and a write
that fails part way leaves the old one. No function here follows a symlink: the
volume is shared with processes that are not root.
"""

from __future__ import annotations

import logging
import os
import secrets
import shutil
import stat
import tempfile
from collections.abc import Callable
from pathlib import Path

from core.caretaker.fetch import Fault, valid_version

logger = logging.getLogger("caretaker.disk")

CURRENT = "current"
VERSION_FILE = "VERSION"
DIR_MODE = 0o755
MODE_FILE = 0o644
MODE_EXEC = 0o755

_LEFTOVERS = (".staging-", ".old-", ".current-")
_MAX_COPIED_FILE = 64 * 1024 * 1024


def chown_root(path: Path) -> None:
    os.chown(path, 0, 0, follow_symlinks=False)


def harden(path: Path, mode: int) -> None:
    try:
        chown_root(path)
    except OSError as exc:
        logger.debug("could not chown %s to root (%s)", path, exc)
    os.chmod(path, mode)


def mkdirs(base: Path, rel_dir: str) -> Path:
    current = base
    for part in [p for p in rel_dir.split("/") if p]:
        current = current / part
        try:
            os.mkdir(current, DIR_MODE)
        except FileExistsError:
            if not stat.S_ISDIR(os.lstat(current).st_mode):
                raise OSError(f"{current} exists and is not a directory") from None
        harden(current, DIR_MODE)
    return current


def write_new(path: Path, data: bytes, mode: int) -> None:
    """Write a file that must not exist yet; a failed write leaves nothing."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    harden(path, mode)


def replace_file(target: Path, data: bytes, *, mode: int, own: Callable[[Path], None] | None = None) -> None:
    """Replace ``target`` with ``data`` by one rename in its own folder.

    ``own`` sets the new file's owner before it is visible; one that fails fails
    the write, so a file never lands with the wrong owner.
    """
    fd, tmp = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if own is not None:
            own(Path(tmp))
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def read_nofollow(path: Path, limit: int) -> bytes | None:
    """Bytes of a regular file, or None (absent, a symlink, not a file, too big)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        with os.fdopen(fd, "rb") as handle:
            fd = -1
            data = handle.read(limit + 1)
    finally:
        if fd != -1:
            os.close(fd)
    return data if len(data) <= limit else None


def remove(path: Path) -> None:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return
    if stat.S_ISDIR(st.st_mode):
        shutil.rmtree(path)
    else:
        path.unlink()


def copy_tree(src: Path, dst: Path) -> None:
    """Copy a folder from a previous install, refusing any symlink in it."""
    if not stat.S_ISDIR(os.lstat(src).st_mode):
        raise OSError(f"{src} is not a directory")
    os.mkdir(dst, DIR_MODE)
    harden(dst, DIR_MODE)
    for entry in sorted(os.scandir(src), key=lambda e: e.name):
        child = Path(entry.path)
        mode = os.lstat(child).st_mode
        if stat.S_ISLNK(mode):
            raise OSError(f"refusing symlink {child} in a previous copy")
        if stat.S_ISDIR(mode):
            copy_tree(child, dst / entry.name)
        elif stat.S_ISREG(mode):
            data = read_nofollow(child, _MAX_COPIED_FILE)
            if data is None:
                raise OSError(f"could not read {child}")
            write_new(dst / entry.name, data, MODE_EXEC if mode & 0o111 else MODE_FILE)


def read_version_file(version_dir: Path) -> str | None:
    data = read_nofollow(version_dir / VERSION_FILE, 1024)
    return data.decode("utf-8", errors="replace").strip() if data is not None else None


def current_version(root: Path) -> str | None:
    """The version in use, as its own folder says; None when it cannot say."""
    version = read_version_file(root / CURRENT)
    return version if valid_version(version) else None


def current_target(root: Path) -> str | None:
    try:
        target = os.readlink(root / CURRENT)
    except OSError:
        return None
    return target if valid_version(target) else None


def put_in_place(root: Path, staging: Path, version: str) -> Path:
    """Rename a finished staging folder to ``root/version``, over any earlier copy."""
    final = root / version
    if os.path.lexists(final):
        aside = root / f".old-{version}-{secrets.token_hex(4)}"
        os.rename(final, aside)
        remove(aside)
    os.rename(staging, final)
    return final


def commit(root: str | Path, version: str) -> None:
    """Atomically point ``root/current`` at ``version`` (the commit point)."""
    root = Path(root)
    if not valid_version(version) or read_version_file(root / version) != version:
        raise Fault(f"refusing to commit {version!r}: version dir incomplete")
    link = root / CURRENT
    if os.path.lexists(link) and not os.path.islink(link):
        # A real directory where the link belongs (never written by this code):
        # move it aside so the swap below can land.
        os.rename(link, root / f".old-current-{secrets.token_hex(4)}")
    tmp = root / f".current-{secrets.token_hex(4)}"
    os.symlink(version, tmp)
    try:
        os.replace(tmp, link)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
    try:
        fd = os.open(root, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        logger.debug("directory fsync of %s not supported", root)


def prune(root: str | Path, keep: set[str]) -> list[str]:
    """Remove version folders not in ``keep``, and what an unfinished install left.

    The version ``current`` names is always kept, whatever the caller passed.
    """
    root = Path(root)
    if not root.is_dir():
        return []
    target = current_target(root)
    keep = keep | ({target} if target else set())
    removed: list[str] = []
    for entry in sorted(os.scandir(root), key=lambda e: e.name):
        name = entry.name
        if name == CURRENT or name in keep:
            continue
        if not (name.startswith(_LEFTOVERS) or valid_version(name)):
            continue
        try:
            remove(Path(entry.path))
            removed.append(name)
        except OSError as exc:
            logger.warning("could not prune %s: %s", entry.path, exc)
    return removed
