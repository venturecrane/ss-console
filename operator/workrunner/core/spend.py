"""The one cost choke point. Builder A owns this file.

``Ctx.model`` is the only path to the Model port. It reserves first, in one
transaction, against this generation's cap plus grants and against the
allowance, then calls, then settles. After a kill, a reserved call that never
settled is ``presumed`` (still counted) and made again; a settled call replays
only when its request hash matches, so a step that asks something different on
its next attempt pays for it (plan, risk 10).

The skeleton implements reserve, call, settle, replay and presumed. What
happens at a limit (``on_limit``: the cost question, or help when presumed
spend is above zero) is builder A's, with the wait itself builder B's.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from workrunner.core import crashpoint, hashing, store
from workrunner.core.runtime import Next, Runtime, StepRun
from workrunner.ports.errors import CostLimitReached
from workrunner.ports.model import ModelReply


def set_allowance(st: store.Store, limit_micros: int | None) -> None:
    with st.tx() as conn:
        conn.execute("UPDATE allowance SET limit_micros = ? WHERE id = 1", (limit_micros,))


def spend_of(conn: sqlite3.Connection, job_id: int) -> int:
    """What the job has cost across generations, presumed (crash) spend included (D21)."""
    row = conn.execute("SELECT COALESCE(SUM(spent + presumed), 0) FROM runs WHERE job_id = ?", (job_id,)).fetchone()
    return int(row[0])


def call_idem_key(run: StepRun, call_key: str, request_hash: str) -> str:
    return f"{run.job_id}:{run.claim.generation}:{run.step.id}:{call_key}:{request_hash[:16]}"


def parse_call_idem_key(key: str) -> tuple[int, int, str]:
    """(job, generation, step) of a model call's idem key."""
    job, generation, step = key.split(":")[:3]
    return int(job), int(generation), step


def ctx_model(rt: Runtime, run: StepRun, call_key: str, request: dict[str, Any]) -> dict[str, Any]:
    """Ctx.model on the runner's side. Returns the reply in wire form.

    A store fault while settling leaves the reply on the attempt
    (``run.unsettled``); the runner retries the same Ctx call, which settles
    that reply and never calls the model again (risk 8: a fault changes nothing).
    """
    rhash = hashing.request_hash(request)
    memo = f"{call_key}:{rhash}"
    held = run.unsettled.get(memo)
    if held is not None:
        _settle(rt, run, int(held["call_id"]), int(held["price"]), ModelReply.from_wire(held["reply"]))
        del run.unsettled[memo]
        crashpoint.hit("call_settled", run.job_id)
        return held["reply"]
    row = _call_row(rt.store.conn, run, call_key, rhash)
    if row is not None and row["settled"] is not None:
        return json.loads(row["reply_json"])
    price = int(rt.ports.model.price(request))
    call_id = _reserve(rt, run, call_key, rhash, price, row)
    crashpoint.hit("call_reserved", run.job_id)
    reply = rt.ports.model.call(call_idem_key(run, call_key, rhash), request)
    crashpoint.hit("call_returned", run.job_id)
    run.unsettled[memo] = {"call_id": call_id, "price": price, "reply": reply.to_wire()}
    _settle(rt, run, call_id, price, reply)
    del run.unsettled[memo]
    crashpoint.hit("call_settled", run.job_id)
    return reply.to_wire()


def _call_row(conn: sqlite3.Connection, run: StepRun, call_key: str, rhash: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM calls WHERE job_id = ? AND step = ? AND step_input_hash = ? AND call_key = ? "
        "AND request_hash = ?",
        (run.job_id, run.step.id, run.input_hash, call_key, rhash),
    ).fetchone()


def _reserve(rt: Runtime, run: StepRun, call_key: str, rhash: str, price: int, row: sqlite3.Row | None) -> int:
    now = rt.now()
    gen = run.claim.generation
    if row is not None and int(row["reserved"]) > 0:
        _presume(rt, run, row)
    with rt.store.tx() as conn:
        store.fence(conn, run.job_id, run.claim.epoch)
        limit = _limit_hit(conn, run.job_id, gen, price)
        if limit is not None:
            run.limit_hit = limit
            raise CostLimitReached(limit)
        if row is None:
            cur = conn.execute(
                "INSERT INTO calls (job_id, generation, step, step_input_hash, call_key, request_hash, price, "
                "reserved, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run.job_id, gen, run.step.id, run.input_hash, call_key, rhash, price, price, now),
            )
            call_id = int(cur.lastrowid or 0)
        else:
            call_id = int(row["id"])
            conn.execute("UPDATE calls SET reserved = ?, price = ? WHERE id = ?", (price, price, call_id))
        conn.execute(
            "UPDATE runs SET reserved = reserved + ? WHERE job_id = ? AND generation = ?", (price, run.job_id, gen)
        )
        conn.execute("UPDATE allowance SET reserved = reserved + ? WHERE id = 1", (price,))
    return call_id


def _presume(rt: Runtime, run: StepRun, row: sqlite3.Row) -> None:
    """A reserved, unsettled call met again with nothing held in memory: its reply is lost, so it may
    have been paid for. Counted, never forgotten.

    Recovery already does this for every call a kill left (store.recover); this
    covers an attempt dropped without a kill (its lease lost). Its own
    transaction, so the count stands even when the reservation that follows hits
    a limit (help, not the client, is asked then).
    """
    with rt.store.tx() as conn:
        store.fence(conn, run.job_id, run.claim.epoch)
        store.presume_reserved(conn, run.job_id)
    del row  # the row only proved a reservation exists; presume_reserved reads the current one


def _limit_hit(conn: sqlite3.Connection, job_id: int, generation: int, price: int) -> str | None:
    run = conn.execute("SELECT * FROM runs WHERE job_id = ? AND generation = ?", (job_id, generation)).fetchone()
    used = int(run["spent"]) + int(run["reserved"]) + int(run["presumed"])
    if used + price > int(run["cost_cap"]) + int(run["cost_granted"]):
        return "cap"
    allowance = conn.execute("SELECT * FROM allowance WHERE id = 1").fetchone()
    if allowance["limit_micros"] is not None:
        total = int(allowance["spent"]) + int(allowance["reserved"]) + price
        if total > int(allowance["limit_micros"]) + int(run["allowance_override"]):
            return "allowance"
    return None


def _settle(rt: Runtime, run: StepRun, call_id: int, price: int, reply: ModelReply) -> None:
    now = rt.now()
    cost = int(reply.cost_micros)
    with rt.store.tx() as conn:
        store.fence(conn, run.job_id, run.claim.epoch)
        conn.execute(
            "UPDATE calls SET reserved = 0, settled = ?, reply_json = ?, settled_at = ? WHERE id = ?",
            (cost, hashing.canonical(reply.to_wire()), now, call_id),
        )
        conn.execute(
            "UPDATE runs SET reserved = reserved - ?, spent = spent + ? WHERE job_id = ? AND generation = ?",
            (price, cost, run.job_id, run.claim.generation),
        )
        conn.execute("UPDATE allowance SET reserved = reserved - ?, spent = spent + ? WHERE id = 1", (price, cost))


def on_limit(rt: Runtime, run: StepRun) -> Next:
    """The step's child raised CostLimitReached at ``run.limit_hit`` ("cap" or "allowance").

    Records ``cost_limit_reached`` (data ``{"limit": ...}``, read by the
    harness), then asks the client the cost question (no figure) through
    builder B's wait, or, with presumed spend above zero, opens help with
    ``presumed_spend_at_cap``. Not an attempt (D9).
    """
    raise NotImplementedError("builder A: spend.on_limit (the cost limit; the wait itself is builder B's)")
