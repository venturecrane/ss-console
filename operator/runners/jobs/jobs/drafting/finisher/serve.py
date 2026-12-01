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
kept: the first may pass on the newest base, the second resumes its filing.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any, Callable

from . import finish as finish_mod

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
    happened. Never ``base_changed`` (the newest base may take the same rows)
    nor ``filed: false`` (the same call resumes the filing)."""
    if not out.get("ok") or out.get("filed") is False:
        return False
    return not any(isinstance(r, dict) and r.get("code") == "base_changed" for r in out.get("reasons") or [])


def answer(d: Any, req: dict[str, Any], **kw: Any) -> dict[str, Any]:
    """One marker's answer. Never raises."""
    job_id = str(req.get("job_id") or "")
    try:
        if req.get("op") == "inputs":
            return finish_mod.inputs(d, job_id, **kw)
        edits = req.get("edits")
        key = finish_mod.work_key(job_id, edits, finish_mod.handed_sha(d, job_id))
        try:
            return json.loads(_kept(d, job_id, key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        out = finish_mod.finish(d, job_id, edits, **kw)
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


def _run(d: Any, req: dict[str, Any], kw: dict[str, Any]) -> None:
    job_id, key = str(req["job_id"]), str(req["key"])
    try:
        out = answer(d, req, **kw)
        try:
            _write_answer(d.queue, job_id, key, out)
        except OSError:
            logger.exception("the finisher's answer for job %s could not be written", job_id)
    finally:
        with _lock:
            _running.pop(job_id, None)


def take(d: Any, *, spawn: Callable[..., Any] | None = None, **kw: Any) -> list[str]:
    """Start an answer for every marker in the lane's queue. Never raises.
    ``spawn(target, args)`` runs one answer (a thread on the seat; inline in a test)."""
    started: list[str] = []
    try:
        markers = sorted(d.queue.glob(f"{MARKER_PREFIX}*.json")) if d.queue.is_dir() else []
    except OSError:
        logger.exception("the finisher's markers could not be listed")
        return started
    for marker in markers:
        try:
            req = json.loads(marker.read_text(encoding="utf-8"))
            job_id, key = str(req["job_id"]), str(req["key"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.error("unreadable finisher marker %s: %s", marker.name, type(exc).__name__)
            marker.unlink(missing_ok=True)
            continue
        marker.unlink(missing_ok=True)
        with _lock:
            busy = _running.get(job_id)
            if busy is None:
                _running[job_id] = key
        if busy is not None:
            msg = "the finisher is already working on this job; call again with the same edits for its answer"
            _write_answer(d.queue, job_id, key, {"ok": False, "error": "finish_underway", "message": msg})
            continue
        if spawn is None:
            threading.Thread(target=_run, args=(d, req, kw), name=f"finisher-{job_id[-6:]}", daemon=True).start()
        else:
            spawn(_run, (d, req, kw))
        started.append(job_id)
    return started


__all__ = ["ANSWER_PREFIX", "MARKER_PREFIX", "answer", "take"]
