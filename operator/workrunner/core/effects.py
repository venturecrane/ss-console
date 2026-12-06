"""The outbox: every response, outside act and request to a person is a row here first.

An effect is staged in the transaction that decided it, then sent in staging
order. Before a perform the row is marked ``attempted`` in its own commit, so
after a kill the runner knows the act may have happened: a receiver with a
lookup is asked first, and one without goes ``unknown`` and is never sent
again (D14). A tell whose ``needs`` are not all confirmed waits, so "Here it
is." never goes out before the act it reports is read back. Nothing is told
to the client while the job is ``waiting_help``.

Ownership: the tell path, sending order and finishing are the skeleton's; the
act path's failure branches (a raise, an unknown, a read-back mismatch) and the
level's ``prepares`` branch are builder A's (approval waits are builder B's).
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from workrunner.core import crashpoint, events, help, store, waits
from workrunner.core.runtime import Claim, CtxRefused, Next, Runtime, RunnerDefect, StepRun
from workrunner.ports.errors import NotSupported, ReceiverError

ACT_KINDS = ("act", "prepare")
ASK_KINDS = ("ask_helper", "ask_approver")


# -- staging -----------------------------------------------------------------------------------


def ctx_effect(rt: Runtime, run: StepRun, key: str, target: str, payload: dict[str, Any]) -> None:
    """Ctx.effect: hold the act on the attempt until the step commits; an attempt that fails stages nothing."""
    verb = key.partition(":")[0]
    if verb not in run.step.effects:
        raise CtxRefused(f"step {run.step.id!r} declares no effect {verb!r}")
    if any(e["key"] == key for e in run.effects):
        raise CtxRefused(f"step {run.step.id!r} already staged {key!r}")
    run.effects.append({"key": key, "verb": verb, "target": target, "payload": payload})


def level_refuses(rt: Runtime, run: StepRun) -> bool:
    """An act staged where the level only surfaces is a kind defect (D17)."""
    return bool(run.effects) and _level(rt, run) == "surfaces"


def _level(rt: Runtime, run: StepRun) -> str:
    routine = store.job(rt.store.conn, run.job_id)["routine_id"]
    return rt.ports.level.level(str(routine))


def stage_step_effects(
    rt: Runtime, conn: sqlite3.Connection, run: StepRun, *, now: float
) -> tuple[tuple[int, ...], bool]:
    """Write the attempt's acts inside the step's commit, after its step_committed (D4).

    The idem key carries the step's input hash. A re-run merged into the same
    generation (D11) commits the step again: with the same inputs that stages
    nothing new; with changed inputs it stages new acts, and any earlier act of
    the step that was never attempted is cancelled in the same transaction, so
    the job does not do both the old and the new act.

    Returns (act ids, held): held is True when the level only prepares and an
    approval wait was opened, so the claim must be released.
    """
    level = _level(rt, run)
    keys = [act_idem_key(run, e["key"]) for e in run.effects]
    _cancel_superseded(conn, run, keys, now=now)
    ids: list[int] = []
    new: list[int] = []
    for e, key in zip(run.effects, keys, strict=True):
        found = conn.execute("SELECT id FROM effects WHERE idem_key = ?", (key,)).fetchone()
        if found is not None:
            ids.append(int(found[0]))
            continue
        new.append(_insert_act(conn, run, e, key, level, now=now))
        ids.append(new[-1])
    held = level != "handles" and bool(new)
    if held:
        waits.open_approval(rt, conn, run, tuple(new), now=now)
    return tuple(ids), held


def act_idem_key(run: StepRun, key: str) -> str:
    return f"{run.job_id}:{run.claim.generation}:{run.step.id}:{run.input_hash[:16]}:{key}"


def _cancel_superseded(conn: sqlite3.Connection, run: StepRun, keys: list[str], *, now: float) -> None:
    rows = conn.execute(
        "SELECT id, idem_key, verb FROM effects WHERE job_id = ? AND generation = ? AND step = ? "
        "AND act IN ('act', 'prepare') AND attempted = 0 AND state IN ('held', 'pending') ORDER BY id",
        (run.job_id, run.claim.generation, run.step.id),
    ).fetchall()
    for row in rows:
        if row["idem_key"] in keys:
            continue
        conn.execute("UPDATE effects SET state = 'cancelled', updated_at = ? WHERE id = ?", (now, row["id"]))
        events.append(conn, run.job_id, "effect_cancelled", now, {"verb": row["verb"], "effect": row["id"]})


def _insert_act(conn: sqlite3.Connection, run: StepRun, e: dict[str, Any], key: str, level: str, *, now: float) -> int:
    state, event = ("pending", "effect_staged") if level == "handles" else ("held", "effect_held")
    cur = conn.execute(
        "INSERT INTO effects (job_id, generation, step, idem_key, act, verb, target, payload_json, "
        "level_at_stage, state, staged_at, updated_at) VALUES (?, ?, ?, ?, 'act', ?, ?, ?, ?, ?, ?, ?)",
        (
            run.job_id,
            run.claim.generation,
            run.step.id,
            key,
            e["verb"],
            e["target"],
            json.dumps(e["payload"], sort_keys=True),
            level,
            state,
            now,
            now,
        ),
    )
    effect_id = int(cur.lastrowid or 0)
    events.append(conn, run.job_id, event, now, {"verb": e["verb"], "effect": effect_id})
    return effect_id


def act_ids(conn: sqlite3.Connection, job_id: int, generation: int) -> tuple[int, ...]:
    rows = conn.execute(
        "SELECT id FROM effects WHERE job_id = ? AND generation = ? AND act IN ('act', 'prepare') "
        "AND state <> 'cancelled' ORDER BY id",
        (job_id, generation),
    )
    return tuple(int(r[0]) for r in rows)


# -- sending -----------------------------------------------------------------------------------


def sendable_ids(
    conn: sqlite3.Connection, job_id: int | None = None, *, skip: set[int] | frozenset[int] = frozenset()
) -> list[int]:
    """Effects to send now, in staging order. ``skip`` is the jobs the runner has set aside."""
    rows = conn.execute(
        "SELECT e.id, e.job_id, e.act, e.needs, j.state FROM effects e JOIN jobs j ON j.id = e.job_id "
        "WHERE e.state IN ('pending', 'sent') ORDER BY e.id"
    ).fetchall()
    out: list[int] = []
    for row in rows:
        owner = int(row["job_id"])
        if (job_id is not None and owner != job_id) or owner in skip:
            continue
        if row["act"] == "tell" and row["state"] == "waiting_help":
            continue
        if not _needs_met(conn, json.loads(row["needs"])):
            continue
        out.append(int(row["id"]))
    return out


def _needs_met(conn: sqlite3.Connection, needs: list[int]) -> bool:
    for eid in needs:
        found = conn.execute("SELECT state FROM effects WHERE id = ?", (eid,)).fetchone()
        if found is None or found[0] != "confirmed":
            return False
    return True


def send_outbox(rt: Runtime, job_id: int | None = None) -> None:
    """Send everything sendable, in staging order; with job_id, only that job's (D3).

    A job the runner has set aside (``rt.set_aside``) is skipped. An SQLite
    error while sending is the runner's defect about that job, raised as
    RunnerDefect so the runner sets the job aside and goes on with the rest.
    """
    tried: set[int] = set()
    while True:
        ids = [i for i in sendable_ids(rt.store.conn, job_id, skip=rt.set_aside) if i not in tried]
        if not ids:
            return
        tried.add(ids[0])
        try:
            _send_one(rt, ids[0])
        except sqlite3.Error as exc:
            owner = int(_effect(rt, ids[0])["job_id"])
            raise RunnerDefect(f"job {owner}: sending effect {ids[0]}: {exc!r}", owner) from exc


def _effect(rt: Runtime, effect_id: int) -> sqlite3.Row:
    row = rt.store.conn.execute("SELECT * FROM effects WHERE id = ?", (effect_id,)).fetchone()
    if row is None:
        raise KeyError(effect_id)
    return row


def _send_one(rt: Runtime, effect_id: int) -> None:
    eff = _effect(rt, effect_id)
    if eff["state"] == "pending":
        if not _perform(rt, eff):
            return
        eff = _effect(rt, effect_id)
    if eff["state"] == "sent":
        _confirm(rt, eff)


def _perform(rt: Runtime, eff: sqlite3.Row) -> bool:
    """Apply the effect at most once. False when it was not (and must not be) marked sent.

    A receipt held from a perform whose marking hit a store fault is recorded
    as it is: the act happened, and asking the receiver again (or, with no
    lookup, calling it unknown) would be wrong.
    """
    effect_id = int(eff["id"])
    held = rt.performed.get(effect_id)
    if held is not None:
        _mark_sent(rt, eff, held)
        del rt.performed[effect_id]
        crashpoint.hit("effect_sent", int(eff["job_id"]))
        return True
    if eff["attempted"]:
        try:
            receipt = _lookup(rt, eff)
        except NotSupported:
            on_unknown(rt, eff)
            return False
        if receipt is not None:
            _mark_sent(rt, eff, receipt)
            return True
    else:
        with rt.store.tx() as conn:
            conn.execute("UPDATE effects SET attempted = 1, updated_at = ? WHERE id = ?", (rt.now(), eff["id"]))
    try:
        receipt = _do_perform(rt, eff)
    except ReceiverError:
        on_raise(rt, eff)
        return False
    crashpoint.hit("effect_performed", int(eff["job_id"]))
    rt.performed[effect_id] = receipt
    _mark_sent(rt, eff, receipt)
    del rt.performed[effect_id]
    crashpoint.hit("effect_sent", int(eff["job_id"]))
    return True


def _mark_sent(rt: Runtime, eff: sqlite3.Row, receipt: dict[str, Any]) -> None:
    now = rt.now()
    with rt.store.tx() as conn:
        conn.execute(
            "UPDATE effects SET state = 'sent', receipt_json = ?, updated_at = ? WHERE id = ? AND state = 'pending'",
            (json.dumps(receipt, sort_keys=True), now, eff["id"]),
        )
        if eff["act"] in ACT_KINDS:
            events.append(conn, int(eff["job_id"]), "effect_sent", now, {"verb": eff["verb"], "effect": eff["id"]})


def _confirm(rt: Runtime, eff: sqlite3.Row) -> None:
    receipt = json.loads(eff["receipt_json"] or "{}")
    if eff["act"] == "tell":
        try:
            ok = rt.ports.responder.lookup(eff["idem_key"])
        except NotSupported:
            ok = True  # a receiver with no lookup confirms at send (D14)
        if not ok:
            on_unknown(rt, eff)
            return
        _mark_confirmed(rt, eff, "response_sent", {"which": eff["verb"]})
    elif eff["act"] in ACT_KINDS:
        try:
            held = rt.ports.doorway.read_back(eff["idem_key"], receipt)
        except NotSupported:
            held = json.loads(eff["payload_json"])
        if held != json.loads(eff["payload_json"]):
            on_readback_mismatch(rt, eff)
            return
        _mark_confirmed(rt, eff, "effect_confirmed", {"verb": eff["verb"], "effect": eff["id"]})
    else:
        _mark_confirmed(rt, eff, None, None)
    crashpoint.hit("effect_confirmed", int(eff["job_id"]))


def _mark_confirmed(rt: Runtime, eff: sqlite3.Row, event: str | None, data: dict[str, Any] | None) -> None:
    now = rt.now()
    with rt.store.tx() as conn:
        conn.execute("UPDATE effects SET state = 'confirmed', updated_at = ? WHERE id = ?", (now, eff["id"]))
        if event is not None:
            events.append(conn, int(eff["job_id"]), event, now, data)


def _do_perform(rt: Runtime, eff: sqlite3.Row) -> dict[str, Any]:
    payload = json.loads(eff["payload_json"])
    key, act = str(eff["idem_key"]), str(eff["act"])
    if act == "tell":
        rt.ports.responder.send(key, str(eff["target"]), payload)
        return {}
    if act in ACT_KINDS:
        return rt.ports.doorway.perform(key, str(eff["verb"]), str(eff["target"]), payload)
    if act == "ask_approver":
        rt.ports.approver.request(key, payload)
        return {}
    if eff["verb"] == "step_in":
        rt.ports.helper.step_in(key, payload)
    else:
        rt.ports.helper.request(key, payload)
    return {}


def _lookup(rt: Runtime, eff: sqlite3.Row) -> dict[str, Any] | None:
    key, act = str(eff["idem_key"]), str(eff["act"])
    if act in ACT_KINDS:
        return rt.ports.doorway.lookup(key)
    if act == "tell":
        found = rt.ports.responder.lookup(key)
    elif act == "ask_approver":
        found = rt.ports.approver.lookup(key)
    else:
        found = rt.ports.helper.lookup(key)
    return {} if found else None


# -- builder A: what happens when an outside act goes wrong ------------------------------------


# Where a job can be when one of its effects goes wrong and help may still open for it. A job
# already waiting (on a person, or on help for another obstacle) is not asked again: the
# effect's state records the obstacle, and finish() opens help for it if the job comes back.
_HELP_FROM = ("running", "queued")


def on_raise(rt: Runtime, eff: sqlite3.Row) -> None:
    """The receiver raised while performing (D14): ``effect_raised`` and requeue, or unknown and help.

    Whether the receiver keeps a lookup is asked of the receiver itself (a
    lookup that raises NotSupported). With one, the effect stays pending and
    ``attempted``, so the next send looks it up before performing; a job
    running under a claim goes back to queued for that. Without one the act
    may or may not have happened, so it is never sent again.
    """
    lookup = _has_lookup(rt, eff)
    now = rt.now()
    job_id = int(eff["job_id"])
    with rt.store.tx() as conn:
        events.append(conn, job_id, "effect_raised", now, {"verb": eff["verb"], "effect": eff["id"]})
        if not lookup:
            _record_unknown(rt, conn, eff, now=now)
        elif store.job(conn, job_id)["state"] == "running":
            store.transition(conn, job_id, "queued", "requeued", now=now, bump_epoch=True)


def _has_lookup(rt: Runtime, eff: sqlite3.Row) -> bool:
    try:
        _lookup(rt, eff)
    except NotSupported:
        return False
    return True


def on_unknown(rt: Runtime, eff: sqlite3.Row) -> None:
    """The outcome cannot be known: ``effect_unknown``, never sent again, help with ``effect_unknown``."""
    with rt.store.tx() as conn:
        _record_unknown(rt, conn, eff, now=rt.now())


def _record_unknown(rt: Runtime, conn: sqlite3.Connection, eff: sqlite3.Row, *, now: float) -> None:
    conn.execute("UPDATE effects SET state = 'unknown', updated_at = ? WHERE id = ?", (now, eff["id"]))
    events.append(conn, int(eff["job_id"]), "effect_unknown", now, {"verb": eff["verb"], "effect": eff["id"]})
    _open_effect_help(rt, conn, eff, "effect_unknown", now=now)


def on_readback_mismatch(rt: Runtime, eff: sqlite3.Row) -> None:
    """Mark the act ``failed``, record ``readback_mismatch`` and open help (D15)."""
    now = rt.now()
    with rt.store.tx() as conn:
        conn.execute("UPDATE effects SET state = 'failed', updated_at = ? WHERE id = ?", (now, eff["id"]))
        events.append(conn, int(eff["job_id"]), "readback_mismatch", now, {"verb": eff["verb"], "effect": eff["id"]})
        _open_effect_help(rt, conn, eff, "readback_mismatch", now=now)


def _open_effect_help(rt: Runtime, conn: sqlite3.Connection, eff: sqlite3.Row, code: str, *, now: float) -> None:
    """Help over one effect, inside the caller's transaction.

    A request to a person (a helper or an approver) whose delivery is unknown
    opens no help of its own: the job already waits on that person, and that
    wait's deadline decides what happens next.
    """
    job_id = int(eff["job_id"])
    if eff["act"] in ASK_KINDS or store.job(conn, job_id)["state"] not in _HELP_FROM:
        return
    help.open_help(rt, conn, job_id, step=eff["step"], stop_code=code, tried=f"{eff['verb']} {eff['id']}", now=now)


# -- finishing ---------------------------------------------------------------------------------


FINISH_BLOCKERS = {"unknown": "effect_unknown", "failed": "readback_mismatch"}


def finish(rt: Runtime, claim: Claim) -> Next:
    """After the last step: ``finished`` only when every effect of the generation is confirmed.

    Each other state has one answer, so no job can loop here:
    - pending or sent: still on its way; back to queued, the outbox phase sends
      it and the next claim ends the job.
    - unknown: help with ``effect_unknown``; failed (a read-back that did not
      match): help with ``readback_mismatch``. The helper's clearance settles
      it (``resolve_after_help``).
    - cancelled: a held act that was refused or expired; that job ends
      could_not by its own path, so a cancelled act stops nothing here.
    - held: cannot reach here (a held act keeps the job waiting on approval),
      so it is the runner's defect, not the job's.
    """
    now = rt.now()
    with rt.store.tx() as conn:
        store.fence(conn, claim.job_id, claim.epoch)
        counts = dict(
            conn.execute(
                "SELECT state, COUNT(*) FROM effects WHERE job_id = ? AND generation = ? GROUP BY state",
                (claim.job_id, claim.generation),
            ).fetchall()
        )
        blocker = next((code for state, code in FINISH_BLOCKERS.items() if counts.get(state)), None)
        if counts.get("held"):
            raise RunnerDefect(f"job {claim.job_id}: a held act at the end of the steps", claim.job_id)
        if blocker is not None:
            help.open_help(
                rt,
                conn,
                claim.job_id,
                step=_last_act_step(conn, claim),
                stop_code=blocker,
                tried="",
                now=now,
                epoch=claim.epoch,
            )
        elif counts.get("pending") or counts.get("sent"):
            store.transition(conn, claim.job_id, "queued", "requeued", now=now, epoch=claim.epoch)
        else:
            store.transition(conn, claim.job_id, "finished", "finished", now=now, epoch=claim.epoch)
    return "release"


def _last_act_step(conn: sqlite3.Connection, claim: Claim) -> str | None:
    row = conn.execute(
        "SELECT step FROM effects WHERE job_id = ? AND generation = ? AND state IN ('unknown', 'failed') "
        "ORDER BY id DESC",
        (claim.job_id, claim.generation),
    ).fetchone()
    return None if row is None else row[0]


def resolve_after_help(conn: sqlite3.Connection, effect_id: int, *, applied: bool, now: float) -> None:
    """The helper's clearance of an ``effect_unknown`` or ``readback_mismatch`` obstacle, inside the
    caller's transaction (builder B's help_cleared). The lead's ruling allows exactly two answers:

    - applied: the act happened; it is confirmed (``effect_confirmed``, or ``response_sent`` for a tell).
    - not applied: it goes back to pending with ``attempted`` cleared, so it is performed again under
      the same idem key, which the receiver has never applied.

    Anything not unknown or failed is refused: a settled act is never reopened.
    """
    row = conn.execute("SELECT job_id, act, verb, state FROM effects WHERE id = ?", (effect_id,)).fetchone()
    if row is None or row["state"] not in FINISH_BLOCKERS:
        raise ValueError(f"effect {effect_id} is {row['state'] if row else 'missing'}, not unknown or failed")
    if not applied:
        conn.execute(
            "UPDATE effects SET state = 'pending', attempted = 0, receipt_json = NULL, updated_at = ? WHERE id = ?",
            (now, effect_id),
        )
        return
    conn.execute("UPDATE effects SET state = 'confirmed', updated_at = ? WHERE id = ?", (now, effect_id))
    if row["act"] == "tell":
        events.append(conn, int(row["job_id"]), "response_sent", now, {"which": row["verb"]})
    elif row["act"] in ACT_KINDS:
        events.append(conn, int(row["job_id"]), "effect_confirmed", now, {"verb": row["verb"], "effect": effect_id})


def open_kind_defect(rt: Runtime, run: StepRun, detail: str) -> Next:
    """D17: the step's commit is not written; help opens with ``kind_defect`` at that step."""
    with rt.store.tx() as conn:
        help.open_help(
            rt,
            conn,
            run.job_id,
            step=run.step.id,
            stop_code="kind_defect",
            tried=detail,
            now=rt.now(),
            epoch=run.claim.epoch,
        )
    return "release"
