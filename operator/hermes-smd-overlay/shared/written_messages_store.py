"""Where a written message's minute is claimed and its outcome recorded.

``shared.written_messages`` decides what is due and sends it; this module holds
what survives a restart: the claim that takes a minute before anything is sent,
and the ledger line that records how it ended.

A claim file, created with ``O_EXCL`` and named by (routine id, local date,
HH:MM), is taken BEFORE anything is sent, so a minute is sent at most once
however often the ticker or the seat restarts. It is written ``sending`` while
a send is in flight and rewritten with its final outcome (:func:`close`).

A claim still ``sending`` whose last ledger line does not finish it, found when
the ticker starts, is a send the seat was stopped in the middle of. It is
recorded as ``unknown``, never sent again, and the partner who set it is told
on their next turn (:func:`reconcile`). A ``failed`` line finishes the minute
unless that failure released its claim for another try (``Record.retry``).

WHERE IT LIVES. ``<settings dir>/written-messages/`` on the seat's volume
(beside ``couples-settings.json``; ``SMD_WRITTEN_MESSAGES_DIR`` overrides it):
``claims/`` and ``ledger.jsonl``. The ledger holds the message text of what was
sent; both are pruned at :data:`RETENTION_DAYS` days; the settings log never
holds it.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from shared import couples_gate
from shared import couples_settings as cs
from shared import space as space_mod

logger = logging.getLogger(__name__)

_DIR_ENV = "SMD_WRITTEN_MESSAGES_DIR"

#: Claims and ledger lines older than this are pruned.
RETENTION_DAYS = 30

STATUS_SENT = "sent"
STATUS_SKIPPED = "skipped"
STATUS_FAILED = "failed"
STATUS_UNKNOWN = "unknown"
#: A ledger status that closes its claim for good, whatever else the line says.
_FINAL = frozenset({STATUS_SENT, STATUS_SKIPPED, STATUS_UNKNOWN})
#: The claim status while a send is in flight.
SENDING = "sending"

_lock = threading.Lock()


def state_dir() -> Path:
    override = os.environ.get(_DIR_ENV)
    return Path(override) if override else cs.settings_path().parent / "written-messages"


def claims_dir() -> Path:
    return state_dir() / "claims"


def ledger_path() -> Path:
    return state_dir() / "ledger.jsonl"


def _utc_now(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now(timezone.utc)


# ----------------------------------------------------------------- claims


def claim(key: str, status: str) -> bool:
    """Take the minute. True when this call created the claim; False when it
    was already taken (by an earlier tick, or before a restart)."""
    target = claims_dir()
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        fd = os.open(target / key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"status": status, "at": int(time.time())}))
        handle.flush()
        os.fsync(handle.fileno())
    return True


def release(key: str) -> None:
    try:
        (claims_dir() / key).unlink()
    except FileNotFoundError:
        pass


def close(key: str, status: str) -> None:
    """Rewrite a held claim with its final outcome, so :func:`reconcile` reads it
    as finished rather than as a send the seat stopped in. Never raises: the
    ledger line is already written, and the claim still holds the minute."""
    folder = claims_dir()
    try:
        fd, tmp = tempfile.mkstemp(prefix=".claim-", dir=str(folder))
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"status": status, "at": int(time.time())}))
        os.replace(tmp, folder / key)
    except OSError:
        logger.warning("written_messages: claim %s could not be closed as %s", key, status)


def _claim_status(path: Path) -> str:
    try:
        return str(json.loads(path.read_text(encoding="utf-8")).get("status") or "")
    except (OSError, ValueError, AttributeError):
        return ""


# ----------------------------------------------------------------- ledger


@dataclass(frozen=True)
class Record:
    key: str
    routine: str
    space: str
    recipients: list[str]
    set_by: str
    scheduled: str
    timezone: str
    at: str
    status: str
    channel: str = ""
    ref: str = ""
    reason: str = ""
    text: str = ""
    #: On a ``failed`` line: the claim was released for another try. A line
    #: written before this field existed reads as True, which keeps it open.
    retry: bool = True

    @property
    def finished(self) -> bool:
        """True when this line, as a minute's last, ends the minute for good."""
        return self.status in _FINAL or (self.status == STATUS_FAILED and not self.retry)


def record(rec: Record) -> None:
    """Append one line. Raises OSError when it cannot."""
    target = ledger_path()
    line = json.dumps(asdict(rec), ensure_ascii=False, sort_keys=True)
    with _lock:
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())


def write(rec: Record) -> None:
    """Append one line; a failure to write is logged, never raised."""
    try:
        record(rec)
    except OSError:
        logger.error(
            "written_messages: %s %s but the ledger could not be written", rec.key, rec.status
        )


def load() -> list[Record]:
    """Every ledger line, oldest first; a malformed line is skipped and logged."""
    try:
        raw_lines = ledger_path().read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    out: list[Record] = []
    names = set(Record.__dataclass_fields__)
    for raw in raw_lines:
        if not raw.strip():
            continue
        try:
            data = json.loads(raw)
            out.append(Record(**{k: v for k, v in data.items() if k in names}))
        except (ValueError, TypeError):
            logger.warning("written_messages: skipping a malformed ledger line")
    return out


def _finished_keys(rows: list[Record]) -> set[str]:
    """The minutes whose last ledger line ends them for good."""
    last: dict[str, Record] = {}
    for rec in rows:
        last[rec.key] = rec
    return {key for key, rec in last.items() if rec.finished}


# -------------------------------------------------------------- reconcile


def reconcile(now: datetime | None = None) -> list[Record]:
    """Close every claim left open by a send the seat was stopped in: recorded
    ``unknown``, never sent again, and shown to the partner who set it."""
    folder = claims_dir()
    if not folder.is_dir():
        return []
    finished = _finished_keys(load())
    try:
        state = cs.load()
    except cs.SettingsError:
        state = cs.empty()
    by_id = {r.get("id"): r for r in state.get("routines") or [] if isinstance(r, dict)}
    try:
        cfg = space_mod.space_config()
    except space_mod.SpaceConfigError:
        cfg = None
    people = [p.id for p in cfg.people] if cfg is not None else []
    out: list[Record] = []
    for path in sorted(folder.iterdir()):
        key = path.name
        # Only a claim still marked "sending" can be a stopped send. A
        # "sending" claim whose ledger already finished it (the seat stopped
        # between the two writes, or the claim could not be closed) is
        # finished too. A last line of "failed" that released its claim for a
        # retry is a retry that was in flight: still open.
        if _claim_status(path) != SENDING or key in finished:
            continue
        rid, _, rest = key.partition(".")
        day, _, hhmm = rest.partition(".")
        routine = by_id.get(rid) or {}
        rec = Record(
            key=key,
            routine=rid,
            space=str(routine.get("space") or ""),
            recipients=couples_gate.recipients(str(routine.get("space") or ""), people),
            set_by=str(routine.get("set_by") or ""),
            scheduled=f"{day} {hhmm[:2]}:{hhmm[2:]}",
            timezone=str(state.get("timezone") or ""),
            at=_utc_now(now).astimezone(timezone.utc).isoformat(timespec="seconds"),
            status=STATUS_UNKNOWN,
            reason="the seat stopped while sending it",
            text=str(routine.get("text") or ""),
            retry=False,
        )
        write(rec)
        out.append(rec)
        logger.error("written_messages: %s was being sent when the seat stopped; not resent", key)
    return out


def prune(now: datetime | None = None) -> None:
    """Drop claims and ledger lines older than :data:`RETENTION_DAYS` days."""
    current = _utc_now(now)
    cutoff_day = (current - timedelta(days=RETENTION_DAYS)).date()
    folder = claims_dir()
    if folder.is_dir():
        for path in folder.iterdir():
            day = path.name.split(".")[1] if path.name.count(".") >= 2 else ""
            try:
                old = date.fromisoformat(day) < cutoff_day
            except ValueError:
                old = True
            if old:
                path.unlink(missing_ok=True)
    target = ledger_path()
    if not target.exists():
        return
    cutoff = current - timedelta(days=RETENTION_DAYS)
    with _lock:
        lines = target.read_text(encoding="utf-8").splitlines()
        keep = []
        for raw in lines:
            try:
                at = datetime.fromisoformat(json.loads(raw)["at"])
            except (ValueError, KeyError, TypeError):
                continue
            if at >= cutoff:
                keep.append(raw)
        if len(keep) == len(lines):
            return
        fd, tmp = tempfile.mkstemp(prefix=".ledger-", dir=str(target.parent))
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write("".join(line + "\n" for line in keep))
        os.replace(tmp, target)


__all__ = [
    "RETENTION_DAYS",
    "SENDING",
    "STATUS_FAILED",
    "STATUS_SENT",
    "STATUS_SKIPPED",
    "STATUS_UNKNOWN",
    "Record",
    "claim",
    "claims_dir",
    "close",
    "ledger_path",
    "load",
    "prune",
    "reconcile",
    "record",
    "release",
    "state_dir",
    "write",
]
