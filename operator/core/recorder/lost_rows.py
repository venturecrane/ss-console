"""The count of rows that could not be written, which any process on the seat can add to and the heartbeat reads.

A writer that loses a row goes on: what the row would have said was already decided. But a ledger with a lost row reads
like a seat with nothing to say, so each loss is counted. The writers are the gateway, its scheduled scripts and root's
appliers, and the reader is another process, so the count is a file: one byte a loss, appended, which needs no lock and
loses none when a Broker outage makes many at once. It is never reset, so a restart neither hides a loss nor repeats it.

Beside it, one line a loss says why: a class from ``REASONS`` and the row's action type, both words of this code. The
bytes are the count; the lines only explain it.
"""

from __future__ import annotations

import logging
import os
import re
import stat
from collections import Counter
from pathlib import Path

from core.recorder.status import NoAuditWarner

logger = logging.getLogger(__name__)

#: Every loss is counted; the log says so at most once in a while.
_WARNER = NoAuditWarner()

#: Relative to HERMES_HOME, alongside ``audit_status.json`` and
#: ``webhook_surface.json`` — same directory, same volume, same crossing.
_TALLY_RELPATH = Path(".smd") / "audit_write_failures.tally"
_REASONS_RELPATH = Path(".smd") / "audit_write_failures.reasons"

_DEFAULT_HERMES_HOME = "/opt/data"
#: Root writers' own loss directory, beside the agent's ``.smd`` (see
#: :func:`_record_as_root`).
_ROOT_DIRNAME = ".smd-root"

#: Why a row was lost. Closed: a class outside this set is recorded as
#: ``unclassified``, so a caller can never put free text in the file.
REASONS = frozenset(
    {
        "socket_unset",  # SMD_AUDIT_BROKER_SOCKET unset on a broker seat
        "bad_row",  # the row did not have the contract's column count
        "broker_unreachable",  # nothing listening, and this writer may not hold
        "broker_io",  # the socket failed after connect: the row may have landed
        "broker_bad_reply",  # the broker answered something that is not JSON
        "refused_not_gateway",  # generic audit_append from a pid that is not the gateway
        "broker_refused",  # any other broker refusal
        "gap_full",  # the gateway's gap buffer was full
        "gap_deadline",  # the broker stayed unreachable past the retry deadline
        "gap_exit",  # rows still held when the gateway's interpreter exited
        "gap_dead_gateway",  # rows a killed gateway held, counted at the next boot
        "gap_flush_error",  # the gap retry thread hit an unexpected error
        "direct_write_failed",  # the direct (non-broker) D1 write failed
        "unclassified",
    }
)
_UNCLASSIFIED = "unclassified"
_ACTION_TYPE_RE = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
_KEY_RE = re.compile(r"([a-z][a-z_]{0,39})(?::([A-Z][A-Z0-9_]{0,63}))?")
#: A reasons file is read whole on every beat; past this it is read from the end
#: (about 130,000 losses at ~30 bytes a line). The console keeps a per-key
#: high-water mark, so a key whose count falls out of the window is never
#: re-reported as new.
_REASONS_READ_CAP_BYTES = 4 * 1024 * 1024
#: Distinct keys reported per beat. More than this is not a pattern to read.
_MAX_REASON_KEYS = 32


def loss_key(reason: str | None, action_type: str | None = None) -> str:
    """``reason[:ACTION_TYPE]``, both checked against closed shapes."""
    cls = reason if reason in REASONS else _UNCLASSIFIED
    if isinstance(action_type, str) and _ACTION_TYPE_RE.fullmatch(action_type):
        return f"{cls}:{action_type}"
    return cls


def own_home(hermes_home: str | None = None) -> Path:
    """The home this process runs in: the seat's, or the profile's inside ``hermes -p <profile>``."""
    return Path(hermes_home or os.environ.get("HERMES_HOME") or _DEFAULT_HERMES_HOME)


def tally_path(hermes_home: str | None = None) -> Path:
    return own_home(hermes_home) / _TALLY_RELPATH


def record_audit_write_failure(
    context: str,
    *,
    reason: str | None = None,
    action_type: str | None = None,
    hermes_home: str | None = None,
) -> bool:
    """Tally one lost audit row. Best-effort; NEVER raises.

    Returns True when the byte was appended. Returns False — silently as far
    as control flow is concerned — when the tally directory does not exist or
    the append fails.

    The directory is NEVER created here. On a real Machine ``.smd`` is created
    by :func:`core.recorder.status.write_audit_status` at plugin registration,
    before any hook can fire, so the tally always has a home when it matters.
    Off-Machine (CI, a dev shell, a unit test that constructs an
    ``AuditWriteError``) the directory is absent and this is a no-op, so
    importing the audit stack can never write to a developer's filesystem.

    ``context`` is logged, never written to the file: the tally is a count, and
    a count cannot leak a matter reference or a recipient. ``reason`` and
    ``action_type`` go to the sibling reasons file as one :func:`loss_key`
    line, after the byte, so a reason write that fails never costs the count.
    """
    path = tally_path(hermes_home)
    if not path.parent.is_dir():
        logger.debug("lost_rows: no tally dir at %s; not counted", path.parent)
        return False
    key = loss_key(reason, action_type)
    if _is_root():
        return _record_as_root(path, key, context)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    except OSError as exc:
        logger.warning("lost_rows: cannot open tally (%s): %s", path, exc)
        return False
    try:
        # One byte, one lost row. A single small write to an O_APPEND fd is
        # atomic across processes, so concurrent writers cannot lose a count.
        os.write(fd, b"\x01")
    except OSError as exc:
        logger.warning("lost_rows: tally append failed (%s): %s", path, exc)
        return False
    finally:
        os.close(fd)
    _append_reason(path.parent / _REASONS_RELPATH.name, key)
    _WARNER.warn(logger, f"audit row lost [{key}] ({context}); tallied in {path}")
    return True


def _is_root() -> bool:
    return os.geteuid() == 0


def _record_as_root(agent_tally: Path, key: str, context: str) -> bool:
    """Tally a root writer's loss in a root-owned directory. Never raises.

    ``.smd`` belongs to the agent uid, and
    a root ``open()`` there follows whatever the agent planted: a symlink named
    like the tally to ``/etc/shadow`` or the ledger would have root append to it,
    and the follow-up chown that kept the file readable handed the agent its
    ownership. So root never writes into an agent-owned directory. It keeps its
    own ``.smd-root`` (root-owned, 0755, files 0644, which the agent-uid
    heartbeat can read), reached through a directory fd that is checked to be a
    real directory owned by root and writable by nobody else, and every file is
    opened relative to that fd with ``O_NOFOLLOW``. Nothing is chowned.
    """
    home = seat_home(str(agent_tally.parent.parent))
    dpath = home / _ROOT_DIRNAME
    try:
        os.mkdir(dpath, 0o755)
    except FileExistsError:
        pass
    except OSError as exc:
        logger.warning("lost_rows: cannot create %s: %s", dpath, exc)
        return False
    try:
        dfd = os.open(dpath, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        logger.warning("lost_rows: refusing %s (not a plain directory): %s", dpath, exc)
        return False
    try:
        st = os.fstat(dfd)
        if st.st_uid != os.geteuid() or st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            logger.warning("lost_rows: refusing %s: not root-owned or writable by others", dpath)
            return False
        if not _append_at(dfd, _TALLY_RELPATH.name, b"\x01"):
            return False
        if not _append_at(dfd, _REASONS_RELPATH.name, key.encode("ascii") + b"\n"):
            _reason_unwritten(dpath / _REASONS_RELPATH.name, key, "append failed")
    finally:
        os.close(dfd)
    _WARNER.warn(logger, f"audit row lost [{key}] ({context}); tallied in {dpath}")
    return True


def _append_at(dfd: int, name: str, data: bytes) -> bool:
    """One O_APPEND write to ``name`` inside ``dfd``, never through a link."""
    try:
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o644, dir_fd=dfd)
    except OSError as exc:
        logger.warning("lost_rows: cannot open root %s: %s", name, exc)
        return False
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return False
        # The entrypoint's umask 027 would make these 0640 root:root, which the
        # agent-uid heartbeat cannot read; a regular file root owns, opened
        # without following a link, is safe to chmod by fd.
        os.fchmod(fd, 0o644)
        os.write(fd, data)
        return True
    except OSError as exc:
        logger.warning("lost_rows: root %s append failed: %s", name, exc)
        return False
    finally:
        os.close(fd)


def _reason_unwritten(path: object, key: str, exc: object) -> None:
    """A counted loss whose reason line could not be written. Pages (ERROR),
    because the tally then holds a byte nothing explains, and that must never
    be silent: it is the one way the two files can disagree from now on."""
    logger.error("lost_rows: a counted loss has no reason line [%s] (%s): %s", key, path, exc)


def _append_reason(path: Path, key: str) -> None:
    """One line, one O_APPEND write: atomic across writers like the tally byte.

    Every counted loss gets exactly one line: there is no dedupe and no rate
    limit here. A count ahead of its reasons is losses older than this file, or a
    failure here, which pages.
    """
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    except OSError as exc:
        _reason_unwritten(path, key, exc)
        return
    try:
        os.write(fd, key.encode("ascii") + b"\n")
    except OSError as exc:
        _reason_unwritten(path, key, exc)
    finally:
        os.close(fd)


def seat_home(hermes_home: str | None = None) -> Path:
    home = own_home(hermes_home)
    # A caller running inside a profile home still answers for the whole seat.
    if home.parent.name == "profiles":
        home = home.parent.parent
    return home


def read_audit_write_failures(hermes_home: str | None = None) -> int | None:
    """Total lost rows, or ``None`` when the seat cannot answer.

    Three states, and the difference between the last two is the point:

    * ``None``  — ``.smd`` does not exist. The audit plugin has never
      registered on this Machine, so the seat has no opinion; the console holds
      whatever it last knew rather than reporting a reassuring zero.
    * ``0``     — ``.smd`` exists and no tally file does. A REAL zero: the
      writer has been up and has lost nothing. This is the value that lets a
      recovered seat stop alerting.
    * ``n > 0`` — that many rows have been lost since the volume was created,
      summed across the seat home AND every profile home that still exists.

    The sum, because the gateway runs as ``hermes -p <profile>`` with the profile's home as its own, and the process
    that reports runs with the seat's: each alone would miss the other's losses.
    """
    home = seat_home(hermes_home)
    root = tally_path(str(home))
    if not root.parent.is_dir():
        return None
    root_count = _tally_size(root, required=True)
    if root_count is None:
        return None
    total = root_count
    # Root writers' losses (the appliers), kept apart from the agent's dir.
    total += _tally_size(home / _ROOT_DIRNAME / _TALLY_RELPATH.name, required=False) or 0
    for profile_tally in sorted((home / "profiles").glob(f"*/{_TALLY_RELPATH}")):
        # A broken PROFILE tally is skipped, not fatal: the seat can still give an
        # honest lower bound from the files it can read, and the warning names it.
        total += _tally_size(profile_tally, required=False) or 0
    return total


def _tally_size(path: Path, *, required: bool) -> int | None:
    """Byte count of one tally file; 0 when absent; None when it cannot answer."""
    try:
        st = path.lstat()  # a planted link is not a tally
    except FileNotFoundError:
        return 0
    except OSError as exc:
        logger.warning("lost_rows: cannot stat tally (%s): %s", path, exc)
        return None
    if not stat.S_ISREG(st.st_mode):
        # A directory's st_size is a real number and a meaningless count. Report
        # "cannot answer" rather than a fabricated figure — a wrong number here
        # would page someone about failures that never happened.
        logger.warning(
            "lost_rows: tally path %s is not a regular file%s",
            path,
            "" if required else "; not counted",
        )
        return None
    return st.st_size


def read_audit_write_failure_reasons(hermes_home: str | None = None) -> dict[str, int] | None:
    """Lost rows by :func:`loss_key`, summed over the seat and profile homes.

    ``None`` exactly when :func:`read_audit_write_failures` would say the seat
    cannot answer (no ``.smd``); ``{}`` when nothing explained has been lost.
    Rows lost before the reasons file existed have a tally byte and no line, so
    the histogram's total can be below the tally; it is never above it except
    by a write the tally itself dropped. Lines that do not have the key shape
    are skipped, so a damaged file reports less, never something invented.
    """
    home = seat_home(hermes_home)
    if not (home / ".smd").is_dir():
        return None
    counts: Counter[str] = Counter()
    paths = [
        home / _REASONS_RELPATH,
        home / _ROOT_DIRNAME / _REASONS_RELPATH.name,
        *sorted((home / "profiles").glob(f"*/{_REASONS_RELPATH}")),
    ]
    for path in paths:
        counts.update(_read_reason_keys(path))
    return dict(counts.most_common(_MAX_REASON_KEYS))


def _read_reason_keys(path: Path) -> Counter[str]:
    counts: Counter[str] = Counter()
    try:
        # No link, no FIFO, no device: a planted /dev/zero would read forever
        # and a FIFO would block the heartbeat. Never more than the cap.
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return counts
    except OSError as exc:
        logger.warning("lost_rows: cannot read reasons (%s): %s", path, exc)
        return counts
    try:
        with os.fdopen(fd, "rb") as fh:
            st = os.fstat(fh.fileno())
            if not stat.S_ISREG(st.st_mode):
                logger.warning("lost_rows: reasons %s is not a regular file", path)
                return counts
            if st.st_size > _REASONS_READ_CAP_BYTES:
                fh.seek(st.st_size - _REASONS_READ_CAP_BYTES)
                fh.readline()  # drop the partial first line
            raw = fh.read(_REASONS_READ_CAP_BYTES)
    except OSError as exc:
        logger.warning("lost_rows: cannot read reasons (%s): %s", path, exc)
        return counts
    for line in raw.decode("ascii", errors="replace").splitlines():
        match = _KEY_RE.fullmatch(line.strip())
        if match and match.group(1) in REASONS:
            counts[match.group(0)] += 1
    return counts


__all__ = [
    "REASONS",
    "loss_key",
    "tally_path",
    "record_audit_write_failure",
    "read_audit_write_failures",
    "read_audit_write_failure_reasons",
    "seat_home",
]
