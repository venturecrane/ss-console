"""Steps: which runs next, the memo, one attempt's bookkeeping, the commit, and the Ctx reads.

Steps run in declared order from the task's cursor; a Done commits its result
and its acts in one transaction, and the last commit stages "Here it is.".

The memo. A saved result is keyed by the step's input hash (rev, the values of
its reads, the result hash of each step in its after). What the step met while
it ran (the library documents and outside records it read, the answers and the
clearance it consumed) is saved beside the result, and a saved result is used
again only while every one of those still reads the same. So a re-run redoes
exactly the steps its change touches. A ``fresh`` step (a survey of what the
client's system holds now) is used again only inside the generation that ran
it, so it runs once every generation and its result feeds the hashes below it.

Nothing is reused while resuming at a cursor: the cursor step has no result for
its inputs yet, so the walk only ever passes steps a re-run sent it back over (D12).
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from document_deliverables.runs.core import crashpoint, effects, events, hashing, help, responses, store
from document_deliverables.runs.core.runtime import Claim, CtxRefused, Next, Runtime, StepRun
from document_deliverables.runs.ports.errors import LibraryUnavailable, NotSupported

DONE_CURSOR = ""  # jobs.cursor_step after the last step; NULL means "the kind's first step"
MAX_BACKOFF_S = 3600


def retry_delay(backoff_s: int, attempt: int) -> float:
    """Seconds before attempt ``attempt + 1`` may run: ``backoff_s`` doubling per attempt, capped at an hour.

    Zero (every reference kind) means at once in the same claim (D18). A
    non-zero delay requeues the task with ``run_after``; the claim skips it until then.
    """
    if backoff_s <= 0:
        return 0.0
    return float(min(MAX_BACKOFF_S, backoff_s * 2 ** max(0, attempt - 1)))


def next_step(rt: Runtime, claim: Claim) -> str | None:
    """The step to run under this claim, or None when every step is done.

    Walks past every step whose saved result still holds (``step_reused``),
    each in its own fenced transaction, so a store fault mid-walk leaves the
    cursor on the last step decided and the walk carries on from there.
    """
    while True:
        cursor = store.task(rt.store.conn, claim.task_id)["cursor_step"]
        if cursor == DONE_CURSOR:
            return None
        step_id = claim.decl.first_step() if cursor is None else str(cursor)
        if not _reuse(rt, claim, step_id):
            return step_id


def _pre_hash(rt: Runtime, claim: Claim, step_id: str) -> str:
    step = claim.decl.step(step_id)
    inputs = _inputs(rt, claim.task_id)
    reads = {name: inputs.get(name) for name in step.reads}
    after = {a: result_hash_of(rt.store.conn, claim.task_id, a) or "" for a in step.after}
    return hashing.step_input_hash(step.rev, reads, after)


def _reuse(rt: Runtime, claim: Claim, step_id: str) -> bool:
    """Keep the step's saved result when it still holds; True when the cursor moved past the step."""
    step = claim.decl.step(step_id)
    row = rt.store.conn.execute(
        "SELECT generation, source, fingerprints_json FROM step_results "
        "WHERE job_id = ? AND step = ? AND input_hash = ?",
        (claim.task_id, step_id, _pre_hash(rt, claim, step_id)),
    ).fetchone()
    if row is None:
        return False
    # A helper's handed-back result carries no record of what it read, so like a fresh step's
    # it holds only inside the generation that made it.
    own_generation_only = step.fresh or row["source"] == "step_in"
    if own_generation_only and int(row["generation"]) != claim.generation:
        return False
    if not _still_reads_the_same(rt, json.loads(row["fingerprints_json"])):
        return False
    now = rt.now()
    with rt.store.tx() as conn:
        store.fence(conn, claim.task_id, claim.epoch)
        following = claim.decl.next_after(step_id)
        conn.execute(
            "UPDATE jobs SET cursor_step = ?, attempt = 0 WHERE id = ? AND lease_epoch = ?",
            (following if following is not None else DONE_CURSOR, claim.task_id, claim.epoch),
        )
        events.append(conn, claim.task_id, "step_reused", now, {"step": step_id})
        if following is None:
            needs = effects.act_ids(conn, claim.task_id, claim.generation)
            responses.stage_here_it_is(conn, claim.task_id, needs, now=now)
    return True


def _still_reads_the_same(rt: Runtime, met: list[dict[str, Any]]) -> bool:
    """Every library document and outside record the step met reads as it did. Reads cost nothing.

    A library or receiver that cannot be looked at now is not proof the result
    still holds, so the step runs again and meets the failure itself. An answer
    or clearance consumed stands as given: it is a person's word, not a source.
    """
    try:
        return all(_reads_the_same(rt, entry) for entry in met)
    except (LibraryUnavailable, NotSupported, KeyError):
        return False


def _reads_the_same(rt: Runtime, entry: dict[str, Any]) -> bool:
    if "examples" in entry:
        return hashing.sha256_of(rt.ports.library.examples(str(entry["examples"]))) == entry["fp"]
    if "read" in entry:
        return rt.ports.library.read(str(entry["read"]))["fingerprint"] == entry["fp"]
    if "source" in entry:
        found = rt.ports.doorway.read(str(entry["source"]), dict(entry.get("query") or {}))
        return hashing.sha256_of(found) == entry["fp"]
    return True


def result_hash_of(conn: sqlite3.Connection, task_id: int, step_id: str) -> str | None:
    row = conn.execute(
        "SELECT result_hash FROM step_results WHERE job_id = ? AND step = ? ORDER BY committed_at DESC, rowid DESC",
        (task_id, step_id),
    ).fetchone()
    return None if row is None else str(row[0])


def _inputs(rt: Runtime, task_id: int) -> dict[str, Any]:
    return json.loads(store.task(rt.store.conn, task_id)["inputs_json"])


def begin_attempt(rt: Runtime, claim: Claim, step_id: str) -> StepRun:
    """Record the attempt and compute the step's input hash (rev, reads, after results)."""
    step = claim.decl.step(step_id)
    input_hash = _pre_hash(rt, claim, step_id)
    now = rt.now()
    with rt.store.tx() as conn:
        store.fence(conn, claim.task_id, claim.epoch)
        number = int(store.task(conn, claim.task_id)["attempt"]) + 1
        conn.execute("UPDATE jobs SET attempt = ? WHERE id = ?", (number, claim.task_id))
        cur = conn.execute(
            "INSERT INTO attempts (job_id, generation, step, number, input_hash, started_at) VALUES (?, ?, ?, ?, ?, ?)",
            (claim.task_id, claim.generation, step_id, number, input_hash, now),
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
        store.fence(conn, claim.task_id, claim.epoch)
        commit_result(conn, run, result, source="step", now=now)
        _ids, held = effects.stage_step_effects(rt, conn, run, now=now)
        following = claim.decl.next_after(run.step.id)
        conn.execute(
            "UPDATE jobs SET cursor_step = ?, attempt = 0 WHERE id = ? AND lease_epoch = ?",
            (following if following is not None else DONE_CURSOR, claim.task_id, claim.epoch),
        )
        if following is None:
            # Every act of the generation, so "Here it is." follows each one's read-back.
            needs = effects.act_ids(conn, claim.task_id, claim.generation)
            responses.stage_here_it_is(conn, claim.task_id, needs, now=now)
    crashpoint.hit("step_committed", claim.task_id)
    effects.send_outbox(rt, claim.task_id)
    return "release" if held else "continue"


def commit_result(conn: sqlite3.Connection, run: StepRun, result: Any, *, source: str, now: float) -> None:
    """Save a step's result and record step_committed, inside the caller's transaction (also used by a step-in)."""
    conn.execute(
        "INSERT OR REPLACE INTO step_results (job_id, step, input_hash, generation, result_json, result_hash, "
        "fingerprints_json, source, committed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            run.task_id,
            run.step.id,
            run.input_hash,
            run.claim.generation,
            hashing.canonical(result),
            hashing.sha256_of(result),
            hashing.canonical(_met(run)),
            source,
            now,
        ),
    )
    conn.execute("UPDATE attempts SET ended_at = ?, outcome = 'done' WHERE id = ?", (now, run.attempt_id))
    events.append(conn, run.task_id, "step_committed", now, {"step": run.step.id})


def on_attempt_failed(rt: Runtime, run: StepRun, why: str) -> Next:
    """A Retry, a timeout, a failed check or a crashed step (``why``: retry, timeout, check_failed, error).

    D18: ``step_retry`` / ``step_timed_out`` / ``check_failed`` is recorded and
    the step runs again at once (``continue``) unless retry_delay says to wait,
    in which case the task is requeued with ``run_after``. At max_attempts help
    opens with ``attempts_exhausted``; a second failed check opens it with
    ``check_failed``. A step child that crashed has no event of its own: it is
    a retry the step did not ask for, recorded as ``step_retry`` with its why.
    Opening help starts the step's count again, so a cleared step gets its
    full number of attempts.
    """
    claim = run.claim
    now = rt.now()
    with rt.store.tx() as conn:
        store.fence(conn, claim.task_id, claim.epoch)
        conn.execute("UPDATE attempts SET ended_at = ?, outcome = ? WHERE id = ?", (now, why, run.attempt_id))
        event = FAILED_EVENTS.get(why, "step_retry")
        events.append(conn, claim.task_id, event, now, {"step": run.step.id, "why": why})
        stop_code = _help_code(conn, run, why)
        if stop_code is not None:
            conn.execute("UPDATE jobs SET attempt = 0 WHERE id = ? AND lease_epoch = ?", (claim.task_id, claim.epoch))
            help.open_help(
                rt, conn, claim.task_id, step=run.step.id, stop_code=stop_code, tried=why, now=now, epoch=claim.epoch
            )
            return "release"
        delay = retry_delay(claim.decl.retry_backoff_s, run.number)
        if delay <= 0:
            return "continue"
        conn.execute(
            "UPDATE jobs SET run_after = ? WHERE id = ? AND lease_epoch = ?", (now + delay, claim.task_id, claim.epoch)
        )
        store.transition(conn, claim.task_id, "queued", "requeued", now=now, epoch=claim.epoch, bump_epoch=True)
    return "release"


FAILED_EVENTS = {"retry": "step_retry", "timeout": "step_timed_out", "check_failed": "check_failed"}
CHECK_FAILURES_BEFORE_HELP = 2


def _help_code(conn: sqlite3.Connection, run: StepRun, why: str) -> str | None:
    """The stop code help opens with after this failure, or None when the step may run again."""
    if why == "check_failed":
        # The attempts since the step's count last started (jobs.attempt counts them), this one included.
        recent = conn.execute(
            "SELECT outcome FROM attempts WHERE job_id = ? AND step = ? AND id <= ? ORDER BY id DESC LIMIT ?",
            (run.task_id, run.step.id, run.attempt_id, run.number),
        ).fetchall()
        if sum(1 for r in recent if r[0] == "check_failed") >= CHECK_FAILURES_BEFORE_HELP:
            return "check_failed"
    max_attempts = int(store.task(conn, run.task_id)["max_attempts"])
    return "attempts_exhausted" if run.number >= max_attempts else None


def _met(run: StepRun) -> list[dict[str, Any]]:
    """What the attempt read and consumed, saved with its result for the memo (see the module doc)."""
    consumed = [{"consumed": k, "fp": hashing.sha256_of(v)} for k, v in sorted(run.consumed.items())]
    return [*run.fingerprints, *consumed]


# -- Ctx reads -----------------------------------------------------------------------------------


def ctx_inputs(rt: Runtime, run: StepRun) -> dict[str, Any]:
    inputs = _inputs(rt, run.task_id)
    return {name: inputs[name] for name in run.step.reads if name in inputs}


def ctx_result_of(rt: Runtime, run: StepRun, step_id: str) -> Any:
    if step_id not in run.step.after:
        raise CtxRefused(f"step {run.step.id!r} does not come after {step_id!r}")
    row = rt.store.conn.execute(
        "SELECT result_json FROM step_results WHERE job_id = ? AND step = ? ORDER BY committed_at DESC, rowid DESC",
        (run.task_id, step_id),
    ).fetchone()
    if row is None:
        raise CtxRefused(f"step {step_id!r} has no saved result")
    return json.loads(row[0])


def ctx_saved(rt: Runtime, run: StepRun) -> Any:
    """The step's checkpoint for these inputs. Keyed by the input hash, not the generation: a
    checkpoint saved for other inputs (a re-run merged mid-generation) is never offered to this run,
    and an unchanged step in a later generation is reused whole by the memo before it runs at all."""
    row = rt.store.conn.execute(
        "SELECT value_json FROM checkpoints WHERE job_id = ? AND step = ? AND input_hash = ?",
        (run.task_id, run.step.id, run.input_hash),
    ).fetchone()
    return None if row is None else json.loads(row[0])


def ctx_save(rt: Runtime, run: StepRun, value: Any) -> None:
    """Keep the value, and the step's newest call id as its save point (``call_mark``).

    Saving the value already held changes nothing, its save point included: a step that replays to the
    same point after a clearance must not move it past the runs made after it the first time.
    """
    now = rt.now()
    canonical = hashing.canonical(value)
    with rt.store.tx() as conn:
        store.fence(conn, run.task_id, run.claim.epoch)
        held = conn.execute(
            "SELECT value_json FROM checkpoints WHERE job_id = ? AND step = ? AND input_hash = ?",
            (run.task_id, run.step.id, run.input_hash),
        ).fetchone()
        if held is not None and held[0] == canonical:
            return
        mark = conn.execute(
            "SELECT COALESCE(MAX(id), 0) FROM calls WHERE job_id = ? AND step = ?", (run.task_id, run.step.id)
        ).fetchone()[0]
        conn.execute(
            "INSERT OR REPLACE INTO checkpoints (job_id, step, input_hash, value_json, saved_at, call_mark) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (run.task_id, run.step.id, run.input_hash, canonical, now, int(mark)),
        )


def ctx_library_examples(rt: Runtime, run: StepRun, document_kind: str) -> list[dict[str, Any]]:
    found = rt.ports.library.examples(document_kind)
    # The whole list, so an example added or removed later is a change, not only one edited.
    run.fingerprints.append({"examples": document_kind, "fp": hashing.sha256_of(found)})
    return found


def ctx_library_read(rt: Runtime, run: StepRun, doc_id: str) -> dict[str, Any]:
    doc = rt.ports.library.read(doc_id)
    run.fingerprints.append({"read": doc_id, "fp": doc["fingerprint"]})
    return doc


def ctx_read(rt: Runtime, run: StepRun, target: str, query: dict[str, Any]) -> Any:
    found = rt.ports.doorway.read(target, query)
    run.fingerprints.append({"source": target, "query": query, "fp": hashing.sha256_of(found)})
    return found
