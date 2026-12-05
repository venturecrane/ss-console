"""The finisher's markers, answered by the root daemon (the broker's half is
``workspace_broker/drafting_finish.py``; the split is ``request_additions``'s,
for the same reason: the broker cannot read a job dir).

The broker drops ``queue/.finish-<job>-<key>.json`` (``{"op": "inputs" |
"finish", "job_id", "key", "edits"?}``) and waits for
``queue/.finished-<job>-<key>.json``. ``take`` runs on the lane's thread with
every other marker, so it must never block it: each marker is answered on a
thread of its own (a finish files and reads back for minutes). One finish per
job at a time; a second key while one runs answers ``finish_underway``.

ONCE PER (job, edits, base). A finish's answer is kept in the job dir
(``finisher/<work key>/answer.json``) when it is the gate's refusal or a
filing that happened (``keepable``), and the same edits asked again get the
same answer: the broker's wait can end before a filing does, and the agent
calls again with the same rows. The marker key is the sha256 of the job id and
the canonical rows, computed on both sides; the kept answer's key adds the
sha256 of the base ``inputs`` handed out (``finish.work_key``), so rows against
a newer base are asked afresh. ``base_changed`` and ``filed: false`` are never
kept: the first may pass on the newest base; the second is the flight's to finish.
A job reads at most ``MAX_ROUNDS`` distinct submissions (``rounds.json`` in its
finisher dir): the reader is paid per read, and the bound holds whatever asks.

THE SCAN. Each ``take`` also advances, at most once a minute, every filing in
flight (``flight.py``) that no thread here holds: a crash or a restart
mid-filing is finished from the flight's own record, never from the agent's
rows. The root verb ``drafting_job_finish_resume`` drops an ``op: resume``
marker that does the same, and is the only way past a ``finisher_partial`` row.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable

from . import finish as finish_mod, flight

logger = logging.getLogger("jobs.daemon")

MARKER_PREFIX = ".finish-"
ANSWER_PREFIX = ".finished-"
ANSWER = "answer.json"

_lock = threading.Lock()
_running: dict[str, str] = {}  # job id -> the key being answered


def _write_answer(queue: Path, job_id: str, key: str, out: dict[str, Any]) -> None:
    path = queue / f"{ANSWER_PREFIX}{job_id}-{key}.json"
    tmp = path.with_name(f".tmp-{path.name}")
    tmp.write_text(json.dumps(out, default=str), encoding="utf-8")
    os.chmod(tmp, 0o644)  # the queue dir is what is closed; the broker deletes it on read
    tmp.replace(path)


def _kept(d: Any, job_id: str, key: str) -> Path:
    return d.job_dir(job_id) / finish_mod.DIR / key / ANSWER


def keepable(out: dict[str, Any]) -> bool:
    """An answer given again on a repeat: the gate's refusal, or a filing that
    happened. Never ``base_changed`` (the newest base may take the same rows),
    nor ``filed: false`` (the flight's own recovery decides what happens next)."""
    if not out.get("ok") or out.get("filed") is False:
        return False
    return not any(isinstance(r, dict) and r.get("code") == "base_changed" for r in out.get("reasons") or [])


def answer(d: Any, req: dict[str, Any], **kw: Any) -> dict[str, Any]:
    """One marker's answer. Never raises."""
    job_id = str(req.get("job_id") or "")
    try:
        if req.get("op") == "inputs":
            return finish_mod.inputs(d, job_id, **_only(kw, INPUTS_KW))
        if req.get("op") == "resume":  # the root verb: the flight finished from its own record
            return flight.advance(d, job_id, kw.get("seat_factory") or _seat, forced=True)
        edits, asks = req.get("edits"), req.get("asks")
        key = finish_mod.work_key(job_id, edits, finish_mod.handed_sha(d, job_id), asks)
        try:
            return json.loads(_kept(d, job_id, key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        spent = _round(d, job_id, key)
        if spent is not None:
            return spent
        out = finish_mod.finish(d, job_id, edits, asks=asks, **_only(kw, FINISH_KW))
        if keepable(out):
            p = _kept(d, job_id, key)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(out, default=str), encoding="utf-8")
        return out
    except finish_mod.Stop as exc:
        return exc.answer()
    except Exception as exc:  # the agent hears that it failed, never that it landed
        logger.exception("the finisher's %s for job %s failed", req.get("op"), job_id)
        return {"ok": False, "error": "finisher_error", "message": type(exc).__name__}


#: Distinct submissions a job may have read (the reader is paid per read): the
#: wrapper's own cap, ``finisher-seat`` MAX_SUBMITS. A repeat of a key already
#: counted is not a new round.
MAX_ROUNDS = 2
ROUNDS = "rounds.json"


def _round(d: Any, job_id: str, key: str) -> dict[str, Any] | None:
    """Count ``key`` as one of the job's rounds, or the refusal when they are spent."""
    p = d.job_dir(job_id) / finish_mod.DIR / ROUNDS
    try:
        keys = json.loads(p.read_text(encoding="utf-8"))
        keys = [str(k) for k in keys] if isinstance(keys, list) else []
    except FileNotFoundError:
        keys = []
    except (OSError, ValueError):
        keys = [""] * MAX_ROUNDS  # a count that cannot be read is spent: never an unbounded reader
    if key in keys:
        return None
    if len(keys) >= MAX_ROUNDS:
        msg = f"job {job_id} has had its {MAX_ROUNDS} submissions read; nothing was filed"
        return {"ok": False, "error": "rounds_spent", "message": msg}
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".tmp-{ROUNDS}")
    tmp.write_text(json.dumps([*keys, key]), encoding="utf-8")
    tmp.replace(p)
    return None


#: The keyword arguments ``inputs`` takes (``finish`` takes the rest too).
INPUTS_KW = ("seat_factory", "classify_factory", "preflight_fn")
FINISH_KW = ("seat_factory", "firm_name", "ask_factory", "lane_check_fn")


def _only(kw: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {k: v for k, v in kw.items() if k in keys}


def _seat() -> Any:
    from ... import hand_notify

    return hand_notify._seat_client()


def _claim(job_id: str, key: str) -> bool:
    with _lock:
        if job_id in _running:
            return False
        _running[job_id] = key
        return True


def _release(job_id: str) -> None:
    with _lock:
        _running.pop(job_id, None)


def _run(d: Any, req: dict[str, Any], kw: dict[str, Any]) -> None:
    job_id, key = str(req["job_id"]), str(req["key"])
    try:
        out = answer(d, req, **kw)
        try:
            _write_answer(d.queue, job_id, key, out)
        except OSError:
            logger.exception("the finisher's answer for job %s could not be written", job_id)
    finally:
        _release(job_id)


def _recover(d: Any, job_id: str, kw: dict[str, Any]) -> None:
    try:
        out = flight.advance(d, job_id, kw.get("seat_factory") or _seat)
        if out.get("ok") or out.get("error") not in (flight.PARTIAL, "no_flight"):
            logger.info("job %s: the finisher's filing in flight was advanced: %s", job_id, out)
    except Exception:
        logger.exception("the finisher's flight for job %s could not be advanced", job_id)
    finally:
        _release(job_id)


#: How often the scan looks for a flight no thread holds (a crash's leftover).
SCAN_SECONDS = 60.0
_scanned: dict[int, float] = {}  # id(lane) -> when it last scanned


def scan(d: Any, *, spawn: Callable[..., Any] | None = None, now: float | None = None, **kw: Any) -> list[str]:
    """Advance every flight no live thread holds (``flight.advance``): a filing
    a crash or a restart cut short is finished from its record, never redone.
    A flight whose ledger says ``finisher_partial`` is left to the root verb."""
    t = time.monotonic() if now is None else now
    if t - _scanned.get(id(d), -SCAN_SECONDS) < SCAN_SECONDS:
        return []
    _scanned[id(d)] = t
    started: list[str] = []
    for job_id in flight.flights(d):
        try:
            if flight.partial(d, job_id):
                continue
        except Exception:
            logger.exception("the finisher's flight for job %s could not be read", job_id)
            continue
        if not _claim(job_id, "scan"):
            continue
        if spawn is None:
            threading.Thread(target=_recover, args=(d, job_id, kw), name=f"flight-{job_id[-6:]}", daemon=True).start()
        else:
            spawn(_recover, (d, job_id, kw))
        started.append(job_id)
    return started


def take(d: Any, *, spawn: Callable[..., Any] | None = None, **kw: Any) -> list[str]:
    """Start an answer for every marker in the lane's queue, then the scan.
    Never raises. ``spawn(target, args)`` runs one answer (a thread on the
    seat; inline in a test)."""
    started: list[str] = []
    try:
        markers = sorted(d.queue.glob(f"{MARKER_PREFIX}*.json")) if d.queue.is_dir() else []
    except OSError:
        logger.exception("the finisher's markers could not be listed")
        markers = []
    for marker in markers:
        try:
            req = json.loads(marker.read_text(encoding="utf-8"))
            job_id, key = str(req["job_id"]), str(req["key"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.error("unreadable finisher marker %s: %s", marker.name, type(exc).__name__)
            marker.unlink(missing_ok=True)
            continue
        marker.unlink(missing_ok=True)
        if not _claim(job_id, key):
            msg = "the finisher is already working on this job; call again with the same edits for its answer"
            _write_answer(d.queue, job_id, key, {"ok": False, "error": "finish_underway", "message": msg})
            continue
        if spawn is None:
            threading.Thread(target=_run, args=(d, req, kw), name=f"finisher-{job_id[-6:]}", daemon=True).start()
        else:
            spawn(_run, (d, req, kw))
        started.append(job_id)
    try:
        started += scan(d, spawn=spawn, **kw)
    except Exception:
        logger.exception("the finisher's scan failed")
    return started


__all__ = ["ANSWER_PREFIX", "MARKER_PREFIX", "SCAN_SECONDS", "answer", "scan", "take"]
