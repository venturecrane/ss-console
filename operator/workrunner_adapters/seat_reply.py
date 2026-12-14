"""A reply's own discovery job on the work runner: its facts laid out, and what its reply step decided acted on.

The broker queues a reply in the thread of filed propounded sets that may ask for more as a job of its own, its
queue record carrying ``reply_of`` (the delivered job) and ``reply_facts`` (the matter's delivered sets and the
defendants, workspace_broker/drafting_reply_facts.py). Here, for the seat driver (seat_job.py):

* ``lay_out``: the facts as ``reply_facts.json`` beside the job's inputs, each party given the roles the
  delivered job's own order verified when its runner state is in this workspace (so a reply's "the driver" can be
  told by code), served by every Doorway as the read ``reply_facts`` (packs/law_ca/documents/reply_read.py);
* ``inputs``: ``reply_of`` among the runner's inputs, which turns the kind's ``reply`` step on;
* ``after``: once the runner finished, the reply step's route. ``revision`` and ``new_and_revision`` hand the
  reply (its agreed change quotes, for both) back to the revision of that delivery, once, through the seat's
  ``hand_back`` (workrunner_adapters/seat_hand_back.py; the broker's drafting_hand_back.py); never for reads that
  did not agree (no other route reaches it). ``revision`` and ``not_a_request`` then end the seat job with nothing
  filed or sent (``reply_<route>``); ``new_and_revision`` goes on to deliver its new sets.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from records_contract import set_names

from workrunner_adapters.seat_calls import SeatCall

FACTS_FILE = "reply_facts.json"
TARGET = "reply_facts"
#: Beside a job's home: the hand-back made, so a later sitting never hands the same reply back twice.
HANDED = "handed_back.json"
_RESULT_SQL = "SELECT result_json FROM step_results WHERE step = ? ORDER BY generation DESC LIMIT 1"


def inputs(job: dict[str, Any]) -> dict[str, Any]:
    """``reply_of`` for the runner's inputs, when the broker queued the job as a reply's."""
    return {"reply_of": str(job["reply_of"])} if job.get("reply_of") else {}


def _step(home: Path, step: str) -> Any:
    db = home / "state" / "state.db"
    if not db.exists():
        return None
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        row = conn.execute(_RESULT_SQL, (step,)).fetchone()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    try:
        return json.loads(row[0]) if row else None
    except (TypeError, ValueError):
        return None


def _roles(facts: dict[str, Any], prior_home: Path) -> dict[str, Any]:
    """The facts with each party's verified roles from the delivered job's own order, matched by printed name."""
    made = _step(prior_home, "order")
    known = {set_names.norm(str(p.get("name_as_printed") or "")).rstrip("."): p
             for p in (made or {}).get("parties") or [] if isinstance(p, dict)}  # fmt: skip
    parties = []
    for p in facts.get("parties") or []:
        hit = known.get(set_names.norm(str(p.get("name_as_printed") or "")).rstrip("."))
        if hit is not None:
            p = {**p, "role": hit.get("role"), "roles": list(hit.get("roles") or [])}
        parties.append(p)
    return {**facts, "parties": parties}


def lay_out(job: dict[str, Any], inputs_dir: Path, folders: dict[str, Path]) -> None:
    """``reply_facts.json`` beside the inputs and its read, for a reply's job; nothing for any other."""
    if not job.get("reply_of") or not isinstance(job.get("reply_facts"), dict):
        return
    path = inputs_dir / FACTS_FILE
    if not path.exists():
        inputs_dir.mkdir(parents=True, exist_ok=True)
        facts = _roles(job["reply_facts"], inputs_dir.parent.parent / str(job["reply_of"]))
        path.write_text(json.dumps(facts, sort_keys=True), encoding="utf-8")
    folders[TARGET] = path


def after(seat: SeatCall, home: Path, job: dict[str, Any], end: str) -> str | None:
    """What the reply step decided, acted on as soon as it is decided, whatever the job's ending: its change
    handed back (once), and the ending of a finished job that drafts nothing; None to go on as usual."""
    from packs.law_ca.documents import reply_read

    got = reply_read.loaded(_step(home, "reply"))
    if got is None:
        return None
    route = got["route"]
    if route in reply_read.HANDED_BACK and not (home / HANDED).exists():
        changes = [str(c["quote"]) for c in got.get("changes") or [] if isinstance(c, dict) and c.get("quote")]
        words = "\n".join(changes) if route == reply_read.BOTH else str(job.get("request_text") or "")
        asked = {"job": str(job["job_id"]), "record": job, "revise_of": str(job["reply_of"]), "words": words}
        back = seat("hand_back", asked)
        if not back.get("ok"):
            # Not handed back: a finished job waits here, so the next sitting asks again before anything else.
            return f"hand_back_{back.get('error') or 'failed'}" if end == "finished" else None
        (home / HANDED).write_text(json.dumps({"job": back.get("job_id")}), encoding="utf-8")
    if end != "finished" or route not in reply_read.ENDS:
        return None
    stopped = seat("stop", {"job": str(job["job_id"])})
    return f"reply_{route}" if stopped.get("ok") else f"stop_{stopped.get('error')}"


__all__ = ["FACTS_FILE", "HANDED", "TARGET", "after", "inputs", "lay_out"]
