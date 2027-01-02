"""What a seat is running and how busy it is, for the fleet table (ss seat fleet scaling).

Eight heartbeat fields, read fresh on every beat by :func:`read_fleet_facts`:

* ``image_ref`` — the Fly image the Machine booted (``FLY_IMAGE_REF``, which Fly
  sets on every Machine). A rollout's read-back compares this to the release it
  deployed; nothing else on the seat can say which image is actually running.
* ``config_digest`` — sha256 of the root-owned ``customer.yaml`` the seat obeys,
  so the console can tell which published config a seat has adopted.
* ``skills_version`` — the skills release the root ``skills_applier`` committed
  (``/var/lib/smd-skills/current/VERSION``).
* ``bundles`` — which copy of each capability bundle runs (ADR 0100 W3):
  ``{"jobs": "<version>"}`` when the boot mounted a published bundle,
  ``{"jobs": "image"}`` when the image's own copy runs, and absent on a seat
  that authors no kind of work. Written by ``entrypoint-bundles.sh`` into
  ``/run/smd-bundles/<name>`` (a fresh tmpfs every boot, so it can only describe
  this boot). The release controller reads it back after a bundle restart.
  ``build_payload`` puts it on the wire together with the ingest column that
  stores it (ss-console#3661), so the field and its reader land in one change.
* ``firm_inputs`` — which version of each kind's firm inputs the seat runs:
  ``{"litigation": {"etag8": "1a2b3c4d", "verdict": "fetched", "applied_at":
  "<ISO>"}}``, with ``"verdict": "rejected"`` and ``rejected_etag8`` when the
  vault holds a version the validator refused (the live copy stays). Read from
  the root firm-inputs applier's ``/run/smd-firm-inputs/state.json``; absent on
  a seat that authors no kind of work with firm inputs. The validator's detail line
  stays on the seat (it can name a firm's own values).
* ``tasks_running`` / ``tasks_queued`` / ``wakes_pending`` — sums over every kind's
  heartbeat file. The rollout's busy gate reads these before it restarts a seat.

NULL IS UNKNOWN, ZERO IS NONE. Every reader returns ``None`` when it cannot
look, and the heartbeat omits a ``None`` field (the receiver stores absence as
NULL). For the task counts this is the whole design: a kind of work whose heartbeat file
is present but stale (its daemon is wedged, or a long task has stopped its
beats) makes all three sums unknown, never 0, because a 0 is what tells a
rollout it may restart the seat. A kind file that is ABSENT contributes 0: the
kind of work is not installed on this seat, and a kind of work that is not installed has no
tasks. A file that is present but unreadable or malformed is unknown, the same
as stale.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import NamedTuple

from shared import seat_layout

logger = logging.getLogger("hermes-smd-fleet-facts")

DEFAULT_CONFIG_PATH = seat_layout.CUSTOMER_YAML
DEFAULT_SKILLS_VERSION_PATH = "/var/lib/smd-skills/current/VERSION"
DEFAULT_WORK_KIND_RUN_DIR = seat_layout.TASKS_RUN
DEFAULT_BUNDLE_STATE_DIR = "/run/smd-bundles"
DEFAULT_FIRM_INPUTS_STATE = "/run/smd-firm-inputs/state.json"
#: What the ingest accepts for ``firm_inputs`` (src/lib/operator/heartbeat-parsers.ts).
FIRM_INPUT_KINDS = (
    "demand",
    "drafting",
    "litigation",
    "medchron",
    "attorneys",
)
FIRM_INPUT_VERDICTS = ("fetched", "rejected")
_ETAG8 = re.compile(r"\A[0-9a-f]{8}\Z")
_ISO_Z = re.compile(r"\A[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
#: Bundle names and values the ingest accepts (src/pages/api/internal/heartbeat.ts).
_BUNDLE_NAME = re.compile(r"\A[a-z][a-z0-9-]{0,31}\Z")
_BUNDLE_VALUE = re.compile(r"\A(?:image|[0-9]{12}-[0-9a-f]{8})\Z")
MAX_BUNDLES = 8
#: Same env var the kinds read, so a seat that moves its run dir moves both.
WORK_KIND_RUN_DIR_ENV = "SMD_TASKS_RUN_DIR"

#: Every kind's heartbeat file the tasks runners write (ss-console
#: operator/runners/tasks/tasks/*_work_kind.py ``HEARTBEAT``), without ``.json``.
WORK_KIND_HEARTBEATS = (
    "heartbeat",
    "demand-heartbeat",
    "drafting-heartbeat",
    "litigation-heartbeat",
    "negotiation-heartbeat",
    "note-heartbeat",
)

#: A kind file older than this is stale. Kinds beat every poll (seconds) and the
#: negotiation/litigation kinds every 30 s while a task runs.
WORK_KIND_STALE_SECONDS = 180.0

#: Cap on any single string field, matching the receiver's own cap.
MAX_TEXT = 300


class FleetFacts(NamedTuple):
    image_ref: str | None
    config_digest: str | None
    skills_version: str | None
    tasks_running: int | None
    tasks_queued: int | None
    wakes_pending: int | None
    bundles: dict[str, str] | None = None
    firm_inputs: dict[str, dict[str, str | None]] | None = None


class WorkKindCounts(NamedTuple):
    running: int | None
    queued: int | None
    wakes_pending: int | None


_UNKNOWN = WorkKindCounts(None, None, None)


def read_image_ref(env: dict[str, str] | None = None) -> str | None:
    value = (os.environ if env is None else env).get("FLY_IMAGE_REF", "").strip()
    return value[:MAX_TEXT] or None


def read_config_digest(path: str | Path = DEFAULT_CONFIG_PATH) -> str | None:
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    return hashlib.sha256(data).hexdigest()


def read_skills_version(path: str | Path = DEFAULT_SKILLS_VERSION_PATH) -> str | None:
    try:
        text = Path(path).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text[:MAX_TEXT] or None


def read_bundles(path: str | Path = DEFAULT_BUNDLE_STATE_DIR) -> dict[str, str] | None:
    """``{name: version | "image"}`` from the boot's state dir; None when absent.

    A file whose name or value the ingest would refuse is left out rather than
    sent: one bad entry must not cost the beat its other fields.
    """
    try:
        entries = sorted(os.scandir(path), key=lambda e: e.name)
    except OSError:
        return None
    bundles: dict[str, str] = {}
    for entry in entries:
        if len(bundles) >= MAX_BUNDLES or not _BUNDLE_NAME.match(entry.name):
            continue
        try:
            if not entry.is_file(follow_symlinks=False):
                continue
            value = Path(entry.path).read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            continue
        if _BUNDLE_VALUE.match(value):
            bundles[entry.name] = value
    return bundles or None


def read_firm_inputs(
    path: str | Path = DEFAULT_FIRM_INPUTS_STATE,
) -> dict[str, dict[str, str | None]] | None:
    """Each kind's firm-inputs version from the applier's state file; None when absent.

    Only the fields the ingest stores, each checked against its shape: an entry
    the ingest would refuse is left out rather than sent.
    """
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(doc, dict):
        return None
    out: dict[str, dict[str, str | None]] = {}
    for work_kind in FIRM_INPUT_KINDS:
        entry = doc.get(work_kind)
        if not isinstance(entry, dict) or entry.get("verdict") not in FIRM_INPUT_VERDICTS:
            continue
        etag = entry.get("etag8")
        applied = entry.get("applied_at")
        row: dict[str, str | None] = {
            "etag8": etag if isinstance(etag, str) and _ETAG8.match(etag) else None,
            "verdict": entry["verdict"],
            "applied_at": applied if isinstance(applied, str) and _ISO_Z.match(applied) else None,
        }
        rejected = entry.get("rejected_etag8")
        if entry["verdict"] == "rejected" and isinstance(rejected, str) and _ETAG8.match(rejected):
            row["rejected_etag8"] = rejected
        out[work_kind] = row
    return out or None


def _count(value: object) -> int | None:
    """A non-negative count from a kind's field; ``None`` when it is not one."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    return None


def _running(value: object) -> int | None:
    """``running`` is a task id (str), ``None`` when idle, or a list of ids."""
    if value is None or value == "":
        return 0
    if isinstance(value, str):
        return 1
    if isinstance(value, list):
        return len(value)
    return _count(value)


def _work_kind_counts(path: Path, now: float) -> WorkKindCounts:
    """One kind's counts; absent file = (0, 0, 0), stale or malformed = unknown."""
    try:
        st = path.stat()
    except FileNotFoundError:
        return WorkKindCounts(0, 0, 0)
    except OSError:
        return _UNKNOWN
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return _UNKNOWN
    if not isinstance(doc, dict):
        return _UNKNOWN
    polled = doc.get("last_poll_at")
    if isinstance(polled, bool) or not isinstance(polled, (int, float)):
        polled = st.st_mtime
    if now - float(polled) > WORK_KIND_STALE_SECONDS:
        return _UNKNOWN
    return WorkKindCounts(
        _running(doc.get("running")),
        _count(doc.get("queued")),
        _count(doc.get("wakes_pending")),
    )


def _sum(values: Iterable[int | None]) -> int | None:
    total = 0
    for value in values:
        if value is None:
            return None
        total += value
    return total


def read_work_kind_counts(
    run_dir: str | Path | None = None,
    *,
    names: Iterable[str] = WORK_KIND_HEARTBEATS,
    clock: Callable[[], float] = time.time,
) -> WorkKindCounts:
    """Sum running/queued/wakes_pending across every kind's heartbeat file."""
    root = Path(run_dir or os.environ.get(WORK_KIND_RUN_DIR_ENV) or DEFAULT_WORK_KIND_RUN_DIR)
    now = clock()
    per_work_kind = [_work_kind_counts(root / f"{name}.json", now) for name in names]
    return WorkKindCounts(
        _sum(c.running for c in per_work_kind),
        _sum(c.queued for c in per_work_kind),
        _sum(c.wakes_pending for c in per_work_kind),
    )


def read_fleet_facts(
    *,
    env: dict[str, str] | None = None,
    config_path: str | Path = DEFAULT_CONFIG_PATH,
    skills_version_path: str | Path = DEFAULT_SKILLS_VERSION_PATH,
    bundle_state_dir: str | Path = DEFAULT_BUNDLE_STATE_DIR,
    firm_inputs_state: str | Path = DEFAULT_FIRM_INPUTS_STATE,
    run_dir: str | Path | None = None,
    clock: Callable[[], float] = time.time,
) -> FleetFacts:
    work_kinds = read_work_kind_counts(run_dir, clock=clock)
    return FleetFacts(
        image_ref=read_image_ref(env),
        config_digest=read_config_digest(config_path),
        skills_version=read_skills_version(skills_version_path),
        tasks_running=work_kinds.running,
        tasks_queued=work_kinds.queued,
        wakes_pending=work_kinds.wakes_pending,
        bundles=read_bundles(bundle_state_dir),
        firm_inputs=read_firm_inputs(firm_inputs_state),
    )


__all__ = [
    "DEFAULT_BUNDLE_STATE_DIR",
    "DEFAULT_CONFIG_PATH",
    "DEFAULT_FIRM_INPUTS_STATE",
    "DEFAULT_WORK_KIND_RUN_DIR",
    "DEFAULT_SKILLS_VERSION_PATH",
    "WORK_KIND_HEARTBEATS",
    "WORK_KIND_STALE_SECONDS",
    "FleetFacts",
    "WorkKindCounts",
    "read_bundles",
    "read_config_digest",
    "read_firm_inputs",
    "read_fleet_facts",
    "read_image_ref",
    "read_work_kind_counts",
    "read_skills_version",
]
