"""Steps: which runs next, one attempt's bookkeeping, the commit, and the Ctx reads. Builder A owns this file.

The skeleton implements the forward path the lead rows need: steps run in
declared order from the job's cursor, a Done commits its result and its acts in
one transaction, the last commit stages "Here it is.". Retries, timeouts,
failed checks, re-run walks (step_reused) and fresh steps are builder A's.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from workrunner.core import crashpoint, effects, events, hashing, responses, store
from workrunner.core.runtime import Claim, CtxRefused, Next, Runtime, StepRun

DONE_CURSOR = ""  # jobs.cursor_step after the last step; NULL means "the kind's first step"
MAX_BACKOFF_S = 3600


def retry_delay(backoff_s: int, attempt: int) -> float:
    """Seconds before attempt ``attempt + 1`` may run: ``backoff_s`` doubling per attempt, capped at an hour.

    Zero (every reference kind) means at once in the same claim (D18). A
    non-zero delay requeues the job with ``run_after``; the claim skips it until then.
    """
    if backoff_s <= 0:
        return 0.0
    return float(min(MAX_BACKOFF_S, backoff_s * 2 ** max(0, attempt - 1)))


def next_step(rt: Runtime, claim: Claim) -> str | None:
    """The step to run under this claim, or None when every step is done."""
    cursor = store.job(rt.store.conn, claim.job_id)["cursor_step"]
    if cursor is None:
        return claim.decl.first_step()
    if cursor == DONE_CURSOR:
        return None
    return str(cursor)


def result_hash_of(conn: sqlite3.Connection, job_id: int, step_id: str) -> str | None:
    row = conn.execute(
        "SELECT result_hash FROM step_results WHERE job_id = ? AND step = ? ORDER BY committed_at DESC, rowid DESC",
        (job_id, step_id),
    ).fetchone()
    return None if row is None else str(row[0])


def _inputs(rt: Runtime, job_id: int) -> dict[str, Any]:
    return json.loads(store.job(rt.store.conn, job_id)["inputs_json"])


def begin_attempt(rt: Runtime, claim: Claim, step_id: str) -> StepRun:
    """Record the attempt and compute the step's input hash (rev, reads, after results)."""
    step = claim.decl.step(step_id)
    inputs = _inputs(rt, claim.job_id)
    reads = {name: inputs.get(name) for name in step.reads}
    after = {a: result_hash_of(rt.store.conn, claim.job_id, a) or "" for a in step.after}
    input_hash = hashing.step_input_hash(step.rev, reads, after)
    now = rt.now()
    with rt.store.tx() as conn:
        store.fence(conn, claim.job_id, claim.epoch)
        number = int(store.job(conn, claim.job_id)["attempt"]) + 1
        conn.execute("UPDATE jobs SET attempt = ? WHERE id = ?", (number, claim.job_id))
        cur = conn.execute(
            "INSERT INTO attempts (job_id, generation, step, number, input_hash, started_at) VALUES (?, ?, ?, ?, ?, ?)",
            (claim.job_id, claim.generation, step_id, number, input_hash, now),
        )
    return StepRun(claim=claim, step=step, number=number, input_hash=input_hash, attempt_id=int(cur.lastrowid or 0))


def on_done(rt: Runtime, run: StepRun, result: Any, verdict: dict[str, Any] | None) -> Next:
    """Commit a Done: the result, step_committed, the acts, the cursor; "Here it is." after the last step."""
    if run.step.check and not (verdict or {}).get("ok", False):
        return on_attempt_failed(rt, run, "check_failed")
    if effects.level_refuses(rt, run):
        return effects.open_kind_defect(rt, run, "an act was staged where the level only surfaces")
    now = rt.now()
    claim = run.claim
    with rt.store.tx() as conn:
        store.fence(conn, claim.job_id, claim.epoch)
        commit_result(conn, run, result, source="step", now=now)
        _ids, held = effects.stage_step_effects(rt, conn, run, now=now)
        following = claim.decl.next_after(run.step.id)
        conn.execute(
            "UPDATE jobs SET cursor_step = ?, attempt = 0 WHERE id = ? AND lease_epoch = ?",
            (following if following is not None else DONE_CURSOR, claim.job_id, claim.epoch),
        )
        if following is None:
            # Every act of the generation, so "Here it is." follows each one's read-back.
            needs = effects.act_ids(conn, claim.job_id, claim.generation)
            responses.stage_here_it_is(conn, claim.job_id, needs, now=now)
    crashpoint.hit("step_committed", claim.job_id)
    effects.send_outbox(rt, claim.job_id)
    return "release" if held else "continue"


def commit_result(conn: sqlite3.Connection, run: StepRun, result: Any, *, source: str, now: float) -> None:
    """Save a step's result and record step_committed, inside the caller's transaction (also used by a step-in)."""
    conn.execute(
        "INSERT OR REPLACE INTO step_results (job_id, step, input_hash, generation, result_json, result_hash, "
        "fingerprints_json, source, committed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            run.job_id,
            run.step.id,
            run.input_hash,
            run.claim.generation,
            hashing.canonical(result),
            hashing.sha256_of(result),
            hashing.canonical(run.fingerprints),
            source,
            now,
        ),
    )
    conn.execute("UPDATE attempts SET ended_at = ?, outcome = 'done' WHERE id = ?", (now, run.attempt_id))
    events.append(conn, run.job_id, "step_committed", now, {"step": run.step.id})


def on_attempt_failed(rt: Runtime, run: StepRun, why: str) -> Next:
    """A Retry, a timeout, a failed check or a crashed step (``why``: retry, timeout, check_failed, error).

    D18: ``step_retry`` / ``step_timed_out`` / ``check_failed`` is recorded and
    the step runs again at once (``continue``) unless retry_delay says to wait,
    in which case the job is requeued with ``run_after``. At max_attempts help
    opens with ``attempts_exhausted``; a second failed check opens it with
    ``check_failed``.
    """
    raise NotImplementedError(f"builder A: steps.on_attempt_failed ({why})")


# -- Ctx reads -----------------------------------------------------------------------------------


def ctx_inputs(rt: Runtime, run: StepRun) -> dict[str, Any]:
    inputs = _inputs(rt, run.job_id)
    return {name: inputs[name] for name in run.step.reads if name in inputs}


def ctx_result_of(rt: Runtime, run: StepRun, step_id: str) -> Any:
    if step_id not in run.step.after:
        raise CtxRefused(f"step {run.step.id!r} does not come after {step_id!r}")
    row = rt.store.conn.execute(
        "SELECT result_json FROM step_results WHERE job_id = ? AND step = ? ORDER BY committed_at DESC, rowid DESC",
        (run.job_id, step_id),
    ).fetchone()
    if row is None:
        raise CtxRefused(f"step {step_id!r} has no saved result")
    return json.loads(row[0])


def ctx_saved(rt: Runtime, run: StepRun) -> Any:
    row = rt.store.conn.execute(
        "SELECT value_json FROM checkpoints WHERE job_id = ? AND generation = ? AND step = ?",
        (run.job_id, run.claim.generation, run.step.id),
    ).fetchone()
    return None if row is None else json.loads(row[0])


def ctx_save(rt: Runtime, run: StepRun, value: Any) -> None:
    now = rt.now()
    with rt.store.tx() as conn:
        store.fence(conn, run.job_id, run.claim.epoch)
        conn.execute(
            "INSERT OR REPLACE INTO checkpoints (job_id, generation, step, value_json, saved_at) VALUES (?, ?, ?, ?, ?)",
            (run.job_id, run.claim.generation, run.step.id, hashing.canonical(value), now),
        )


def ctx_library_examples(rt: Runtime, run: StepRun, document_kind: str) -> list[dict[str, Any]]:
    found = rt.ports.library.examples(document_kind)
    run.fingerprints.extend({"examples": document_kind, "id": d["id"], "fp": d["fingerprint"]} for d in found)
    return found


def ctx_library_read(rt: Runtime, run: StepRun, doc_id: str) -> dict[str, Any]:
    doc = rt.ports.library.read(doc_id)
    run.fingerprints.append({"read": doc_id, "fp": doc["fingerprint"]})
    return doc


def ctx_read(rt: Runtime, run: StepRun, target: str, query: dict[str, Any]) -> Any:
    found = rt.ports.doorway.read(target, query)
    run.fingerprints.append({"source": target, "fp": hashing.sha256_of(found)})
    return found
