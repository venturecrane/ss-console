"""The one cost choke point. Builder A owns this file.

``Ctx.model`` is the only path to the Model port. It reserves first, in one
transaction, against this generation's cap plus grants and against the
allowance, then calls, then settles. After a kill, a reserved call that never
settled is ``presumed`` (still counted) and made again; a settled call replays
only when its request hash matches, so a step that asks something different on
its next attempt pays for it (plan, risk 10).

At a limit (``on_limit``) the client is asked the cost question, or, when the
cap is reached with presumed spend above zero, a person is asked for help; the
wait itself is builder B's.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from typing import Any

from workrunner.core import crashpoint, events, hashing, help, store, waits
from workrunner.core.runtime import Next, Runtime, StepRun
from workrunner.ports.errors import CostLimitReached
from workrunner.ports.model import ModelReply, is_window_elapsed


def set_allowance(st: store.Store, limit_micros: int | None) -> None:
    with st.tx() as conn:
        conn.execute("UPDATE allowance SET limit_micros = ? WHERE id = 1", (limit_micros,))


def set_proceed(st: store.Store, on: bool) -> None:
    """The seat's ``limits.mode: proceed`` for this store's jobs: on, no reservation is refused for the job's
    cap or the month's allowance (``_limit_hit``), and a work run given no ceiling is given one cap's worth
    however much is spent (``room``). What the job went past is read on the seat (workspace_broker/job_measures.py)."""
    with st.tx() as conn:
        conn.execute("UPDATE allowance SET proceed = ? WHERE id = 1", (1 if on else 0,))


def proceeds(conn: sqlite3.Connection) -> bool:
    return bool(conn.execute("SELECT proceed FROM allowance WHERE id = 1").fetchone()[0])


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


def with_model(run: StepRun, request: dict[str, Any]) -> dict[str, Any]:
    """The request with the step's declared model (kind.toml ``model``) when it names none: a request is hashed
    as sent, model included, so changing a step's model never replays an answer another model gave."""
    if "model" in request or run.step.model is None:
        return request
    return {**request, "model": run.step.model}


def ctx_model(rt: Runtime, run: StepRun, call_key: str, request: dict[str, Any]) -> dict[str, Any]:
    """Ctx.model on the runner's side. Returns the reply in wire form."""
    request = with_model(run, request)
    return paid_call(
        rt,
        run,
        call_key,
        request,
        price=lambda: int(rt.ports.model.price(request)),
        call=lambda idem_key, price: rt.ports.model.call(idem_key, request),
    )


def ctx_model_batch(rt: Runtime, run: StepRun, calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ctx.model_batch on the runner's side: many model calls at once, each reserved, settled and replayed exactly
    as one ``Ctx.model`` call with its key and request. A settled call replays; the others are reserved together
    (the whole batch's price checked against the limits first, so a limit reserves none of them), then the port
    answers them together when it can (``call_many``: a provider's half-price batch) or one by one, and each is
    settled as it is kept. A call the batch did not answer inside its window (``window_elapsed``) is not settled:
    its reservation is released and the step's own later call with that key is made directly. Returns each call's reply in wire form, in
    the order given. Two calls with the same key in one batch are refused."""
    asked = [(str(c["call_key"]), with_model(run, dict(c["request"]))) for c in calls]
    if len({key for key, _ in asked}) != len(asked):
        raise ValueError("a batch names one key twice")
    out: list[dict[str, Any] | None] = [None] * len(asked)
    todo: list[tuple[int, str, str, dict[str, Any], int]] = []
    for i, (key, request) in enumerate(asked):
        rhash = _try_hash(rt.store.conn, run, key, request, None)
        held = run.unsettled.pop(f"{key}:{rhash}", None)
        if held is not None:  # a store fault left this reply unsettled: settle it, never call again
            _settle(rt, run, int(held["call_id"]), int(held["price"]), ModelReply.from_wire(held["reply"]))
            out[i] = held["reply"]
            continue
        row = _call_row(rt.store.conn, run, key, rhash)
        if row is not None and row["settled"] is not None:
            out[i] = json.loads(row["reply_json"])
            continue
        todo.append((i, key, rhash, request, int(rt.ports.model.price(request))))
    if todo:
        _batch_fits(rt, run, sum(t[4] for t in todo))
        reserved = []
        for i, key, rhash, request, price in todo:
            call_id = _reserve(rt, run, key, rhash, price, _call_row(rt.store.conn, run, key, rhash), request)
            reserved.append((i, key, rhash, call_id, price, call_idem_key(run, key, rhash), request))
        crashpoint.hit("call_reserved", run.job_id)
        pairs = [(r[5], r[6]) for r in reserved]
        many = getattr(rt.ports.model, "call_many", None)
        replies = list(many(pairs)) if many is not None else [rt.ports.model.call(k, q) for k, q in pairs]
        crashpoint.hit("call_returned", run.job_id)
        for (i, key, rhash, call_id, price, _idem, _q), reply in zip(reserved, replies, strict=True):
            if not is_window_elapsed(reply):
                run.unsettled[f"{key}:{rhash}"] = {"call_id": call_id, "price": price, "reply": reply.to_wire()}
        for (i, key, rhash, call_id, price, _idem, _q), reply in zip(reserved, replies, strict=True):
            if is_window_elapsed(reply):  # not answered in the window: nothing kept, asked directly by the step
                _release(rt, run, call_id, price)
                out[i] = reply.to_wire()
                continue
            _settle(rt, run, call_id, price, reply)
            del run.unsettled[f"{key}:{rhash}"]
            out[i] = reply.to_wire()
        crashpoint.hit("call_settled", run.job_id)
    return [o if o is not None else {} for o in out]


def _release(rt: Runtime, run: StepRun, call_id: int, price: int) -> None:
    """A batch call the port did not answer inside its window (``window_elapsed``): its reservation given back
    and its row gone, so the step's own later call with the same key and request is a new direct call."""
    with rt.store.tx() as conn:
        store.fence(conn, run.job_id, run.claim.epoch)
        conn.execute("DELETE FROM calls WHERE id = ? AND settled IS NULL", (call_id,))
        conn.execute(
            "UPDATE runs SET reserved = reserved - ? WHERE job_id = ? AND generation = ?",
            (price, run.job_id, run.claim.generation),
        )
        conn.execute("UPDATE allowance SET reserved = reserved - ? WHERE id = 1", (price,))


def _batch_fits(rt: Runtime, run: StepRun, total: int) -> None:
    """Raise CostLimitReached when the whole batch's price does not fit, before any of it is reserved."""
    with rt.store.tx() as conn:
        limit = _limit_hit(conn, run.job_id, run.claim.generation, total)
    if limit is not None:
        run.limit_hit = limit
        raise CostLimitReached(limit)


def paid_call(
    rt: Runtime,
    run: StepRun,
    call_key: str,
    request: dict[str, Any],
    *,
    price: Callable[[], int],
    call: Callable[[str, int], ModelReply],
    keeps: Callable[[ModelReply], bool] | None = None,
) -> dict[str, Any]:
    """Every paid call, a model turn or a whole work run: reserve, call, settle; a settled call replays.

    A store fault while settling leaves the reply on the attempt
    (``run.unsettled``); the runner retries the same Ctx call, which settles
    that reply and never calls again (risk 8: a fault changes nothing).

    ``keeps`` says whether a reply is the key's answer. One it does not keep
    (a run that never got to work) is settled for what it cost, and the next
    call with the same key and request makes a new try on its own row, with
    its own idem key: the money is never lost and the reply never replayed.
    """
    rhash = _try_hash(rt.store.conn, run, call_key, request, keeps)
    memo = f"{call_key}:{rhash}"
    held = run.unsettled.get(memo)
    if held is not None:
        _settle(rt, run, int(held["call_id"]), int(held["price"]), ModelReply.from_wire(held["reply"]))
        del run.unsettled[memo]
        crashpoint.hit("call_settled", run.job_id)
        return held["reply"]
    row = _call_row(rt.store.conn, run, call_key, rhash)
    if row is not None and row["settled"] is not None:
        reply_wire = json.loads(row["reply_json"])
        if keeps is None or keeps(ModelReply.from_wire(reply_wire)):
            return reply_wire
        # A refused run that cost nothing (_try_hash): reserved and run again on its own row.
    reserved = price()
    call_id = _reserve(rt, run, call_key, rhash, reserved, row, request)
    crashpoint.hit("call_reserved", run.job_id)
    reply = call(call_idem_key(run, call_key, rhash), reserved)
    crashpoint.hit("call_returned", run.job_id)
    run.unsettled[memo] = {"call_id": call_id, "price": reserved, "reply": reply.to_wire()}
    _settle(rt, run, call_id, reserved, reply)
    del run.unsettled[memo]
    crashpoint.hit("call_settled", run.job_id)
    return reply.to_wire()


def _try_hash(
    conn: sqlite3.Connection,
    run: StepRun,
    call_key: str,
    request: dict[str, Any],
    keeps: Callable[[ModelReply], bool] | None,
) -> str:
    """The request hash of the try this call is: the first whose row is not a settled reply ``keeps`` refused.

    The first try's hash is the request's own, so a call that never has a reply refused hashes as it
    always did and a row settled before this existed still replays. A row set aside after help holds
    its try as a refused one does. A refused run that cost nothing (no time left to start one) is tried
    again on its own row, so the walk grows only with refused runs that were paid for and with help
    rounds, both bounded, never with every claim that found no time. With no ``keeps`` (a model call) every
    settled reply is the key's answer until help sets it aside (``set_aside_failed_calls``).
    """
    tries = 0
    while True:
        rhash = hashing.request_hash(request if tries == 0 else {"request": request, "try": tries})
        row = _call_row(conn, run, call_key, rhash)
        if row is None:
            if _call_row(conn, run, call_key, rhash + ASIDE) is None:
                return rhash
        elif keeps is None or row["settled"] is None or int(row["settled"]) == 0:
            return rhash  # pending, or a refused run that cost nothing: tried again on the same row
        elif keeps(ModelReply.from_wire(json.loads(row["reply_json"]))):
            return rhash
        tries += 1


#: On a settled reply's usage: its cost is presumed, not known (a work run that came back with no cost report
#: settles at its budget, core/work.py RunCost). Counted as presumed spend, as a killed call's reservation is.
PRESUMED = "presumed"

# A settled row set aside (its request hash carries this suffix) is no longer its key's answer, and
# still holds its try, so the next call makes a new try with its own idem key (work.set_aside_last_run).
ASIDE = "~aside"


def set_aside_failed_calls(conn: sqlite3.Connection, job_id: int, step: str | None) -> int:
    """Inside the caller's transaction (help_cleared at ``step``): each model call of the step that came back an
    error (content ``error``: the call was refused, or found no answer) is set aside, so the step asks it anew, as a
    new try with its own idem key: a batch the refused one went in is never read for it again. Every answer replays.

    Done at the clearance, not when help opens, so a job stopped before this existed carries on too. Of any
    generation: a later one replays an earlier one's calls. How many were set aside."""
    return conn.execute(
        "UPDATE calls SET request_hash = request_hash || ? WHERE job_id = ? AND step = ? AND settled IS NOT NULL "
        "AND substr(request_hash, -length(?)) != ? AND json_extract(reply_json, '$.content.error') IS NOT NULL",
        (ASIDE, job_id, step, ASIDE, ASIDE),
    ).rowcount


def set_aside_last_answer(conn: sqlite3.Connection, job_id: int, step: str | None) -> int:
    """Inside the caller's transaction (``work_failed`` cleared at ``step``, no call refused): the newest answer to a
    model call is set aside, so the one it stopped on is asked anew. Without this an answer the step could not use replays, and
    the step stops on it after every clearance. A work run's own rule is work.set_aside_last_run. How many."""
    newest = conn.execute(
        "SELECT id, request_hash, coalesce(json_extract(reply_json, '$.usage.work_run'), "
        "json_extract(reply_json, '$.content.error')) FROM calls WHERE job_id = ? AND step = ? "
        "AND settled IS NOT NULL AND json_extract(reply_json, '$.usage.second_run') IS NULL ORDER BY id DESC LIMIT 1",
        (job_id, step),
    ).fetchone()
    if newest is None or newest[2] or str(newest[1]).endswith(ASIDE):
        return 0
    return conn.execute("UPDATE calls SET request_hash = request_hash || ? WHERE id = ?", (ASIDE, newest[0])).rowcount


def room(rt: Runtime, run: StepRun) -> int:
    """What this generation may still spend under its cap and grants: a work run given no ceiling reserves all of it."""
    row = rt.store.conn.execute(
        "SELECT * FROM runs WHERE job_id = ? AND generation = ?", (run.job_id, run.claim.generation)
    ).fetchone()
    used = int(row["spent"]) + int(row["reserved"]) + int(row["presumed"])
    left = max(0, int(row["cost_cap"]) + int(row["cost_granted"]) - used)
    if proceeds(rt.store.conn):
        return max(left, int(row["cost_cap"]) + int(row["cost_granted"]))  # one cap's worth, past the cap
    return left


def _call_row(conn: sqlite3.Connection, run: StepRun, call_key: str, rhash: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM calls WHERE job_id = ? AND step = ? AND step_input_hash = ? AND call_key = ? "
        "AND request_hash = ?",
        (run.job_id, run.step.id, run.input_hash, call_key, rhash),
    ).fetchone()


def _reserve(
    rt: Runtime,
    run: StepRun,
    call_key: str,
    rhash: str,
    price: int,
    row: sqlite3.Row | None,
    request: dict[str, Any] | None = None,
) -> int:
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
            # The request rides beside the call: what the second agent is shown a run was asked.
            cur = conn.execute(
                "INSERT INTO calls (job_id, generation, step, step_input_hash, call_key, request_hash, price, "
                "reserved, created_at, request_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run.job_id,
                    gen,
                    run.step.id,
                    run.input_hash,
                    call_key,
                    rhash,
                    price,
                    price,
                    now,
                    None if request is None else hashing.canonical(request),
                ),
            )
            call_id = int(cur.lastrowid or 0)
        else:
            call_id = int(row["id"])
            # A refused run's row is pending again: unsettled, so a kill now is presumed as any other.
            conn.execute(
                "UPDATE calls SET reserved = ?, price = ?, settled = NULL, reply_json = NULL, settled_at = NULL "
                "WHERE id = ?",
                (price, price, call_id),
            )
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
    if proceeds(conn):
        return None  # the seat's limits.mode: proceed; what the job passes is read on the seat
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
    # A reply that says its cost is presumed (it came back with no cost report) is counted as a killed call's
    # reservation is (store.presume_reserved): presumed, not spent, so at the cap a person is asked.
    presumed = cost if reply.usage.get(PRESUMED) else 0
    with rt.store.tx() as conn:
        store.fence(conn, run.job_id, run.claim.epoch)
        conn.execute(
            "UPDATE calls SET reserved = 0, settled = ?, presumed = presumed + ?, reply_json = ?, settled_at = ? "
            "WHERE id = ?",
            (cost, presumed, hashing.canonical(reply.to_wire()), now, call_id),
        )
        conn.execute(
            "UPDATE runs SET reserved = reserved - ?, spent = spent + ?, presumed = presumed + ? "
            "WHERE job_id = ? AND generation = ?",
            (price, cost - presumed, presumed, run.job_id, run.claim.generation),
        )
        conn.execute("UPDATE allowance SET reserved = reserved - ?, spent = spent + ? WHERE id = 1", (price, cost))


def on_limit(rt: Runtime, run: StepRun) -> Next:
    """The step's child raised CostLimitReached at ``run.limit_hit`` ("cap" or "allowance").

    Records ``cost_limit_reached`` (data ``{"limit": ...}``, read by the
    harness), then asks the client the cost question (no figure) through
    builder B's wait, or, with presumed spend above zero, opens help with
    ``presumed_spend_at_cap``. Not an attempt (D9).

    The cost wait is builder B's own transaction, so the event and the
    uncounted attempt are written once per attempt (keyed by the attempt id in
    the event): a store fault in the wait's commit runs this again and finds
    them already there, rather than recording the limit twice.
    """
    limit = run.limit_hit or "cap"
    claim = run.claim
    now = rt.now()
    with rt.store.tx() as conn:
        store.fence(conn, claim.job_id, claim.epoch)
        data = {"limit": limit, "step": run.step.id, "attempt": run.attempt_id}
        seen = conn.execute(
            "SELECT 1 FROM events WHERE job_id = ? AND type = 'cost_limit_reached' AND data_json = ?",
            (claim.job_id, json.dumps(data, sort_keys=True)),
        ).fetchone()
        if seen is None:
            events.append(conn, claim.job_id, "cost_limit_reached", now, data)
            conn.execute(
                "UPDATE jobs SET attempt = ? WHERE id = ? AND lease_epoch = ?",
                (run.number - 1, claim.job_id, claim.epoch),
            )
        presumed = conn.execute(
            "SELECT presumed FROM runs WHERE job_id = ? AND generation = ?", (claim.job_id, claim.generation)
        ).fetchone()[0]
        if limit == "cap" and int(presumed) > 0:
            # The client is never asked to pay for our own crash: a person looks first.
            conn.execute("UPDATE attempts SET ended_at = ?, outcome = 'cost_limit' WHERE id = ?", (now, run.attempt_id))
            help.open_help(
                rt,
                conn,
                claim.job_id,
                step=run.step.id,
                stop_code="presumed_spend_at_cap",
                tried=f"presumed {int(presumed)} micros at the cap",
                now=now,
                epoch=claim.epoch,
            )
            return "release"
    return waits.open_cost_wait(rt, run, limit)


def absorb_presumed(conn: sqlite3.Connection, job_id: int, generation: int) -> int:
    """Inside the caller's transaction (help_cleared on a ``presumed_spend_at_cap`` obstacle): we
    absorb our own crash. The generation's presumed spend is counted as spent (it may have been
    paid, so the job's total does not change) and granted on top of the cap by the same amount,
    so the room it took is given back and the next limit asks the client. Returns the amount.

    A second call finds nothing presumed and changes nothing, so a repeated clearance is harmless.
    """
    presumed = int(
        conn.execute("SELECT presumed FROM runs WHERE job_id = ? AND generation = ?", (job_id, generation)).fetchone()[
            0
        ]
    )
    if presumed:
        conn.execute(
            "UPDATE runs SET presumed = 0, spent = spent + ?, cost_granted = cost_granted + ? "
            "WHERE job_id = ? AND generation = ?",
            (presumed, presumed, job_id, generation),
        )
    return presumed
