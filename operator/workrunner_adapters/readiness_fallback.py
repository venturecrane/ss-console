"""A firm question a replayed job asks, answered by a generic fallback built from its declared shape (readiness
sweep ``--fallback-answers``, stub only).

A replay that reaches a question to the firm would end there (``asked_firm:<code>``), so every step after it
went unexercised. With fallbacks, the open question is answered through the runner's own signal (firm_answer
``signal``, as a real reply is) by a value built from what the kind declares the answer is (kind.toml
``[questions.<code>] answer``, declaration ``AnswerSpec``), and nothing else:

* ``choice``: the FIRST declared choice (``picked: first_choice``);
* ``library``: the library's own answer, "added to the library" (seat_job ``answer_wait``): the step then reads
  the library again itself;
* ``text`` / ``attachment_or_text``: a generic placeholder sentence (``PLACEHOLDER``), never a name, a date, a
  number or any other client-shaped value.

A question that declares no answer is not answered (a real one goes to SMD): the replay ends on it as before.
Each answer is counted by the replay as a fallback step (``question:<code>``), and the replay is never a quality
pass. Made only inside a stub sitting (stub_worker ``assert_stub``).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from workrunner.core import signals, store
from workrunner.core.declaration import AnswerSpec
from workrunner.core.registry import Registry
from workrunner.standins.clock import SystemClock
from workrunner_adapters.stub_worker import assert_stub, state_dbs

PLACEHOLDER = "Generic replay fallback answer: no client value."
LIBRARY_ANSWER = "added to the library"
#: How many questions one replay answers by fallback before it ends on the next as it is.
MAX_QUESTIONS = 3
#: The endings of a sitting that stopped on a question to the firm (seat_job ``ask_firm``, firm_answer ``waiting``).
ASKED = ("asked_firm:", "awaiting_firm:", "needs_firm:")
#: The newest open firm question in a runner state, and the same for one runner job: two whole statements.
OPEN_WAIT = (
    "SELECT j.id, w.id, w.code, w.deadline, j.kind, w.step FROM waits w JOIN jobs j ON j.id = w.job_id WHERE "
    "w.state = 'open' AND w.wait_kind = 'client_answer' ORDER BY w.id DESC LIMIT 1"
)
OPEN_WAIT_OF_JOB = (
    "SELECT j.id, w.id, w.code, w.deadline, j.kind, w.step FROM waits w JOIN jobs j ON j.id = w.job_id WHERE "
    "w.state = 'open' AND w.wait_kind = 'client_answer' AND j.id = ? ORDER BY w.id DESC LIMIT 1"
)


def value_of(spec: AnswerSpec | None) -> tuple[str, str] | None:
    """(the answer, how it was picked) from the declared shape alone; None when nothing is declared."""
    if spec is None:
        return None
    if spec.shape == "choice":
        return (spec.choices[0], "first_choice") if spec.choices else None
    if spec.shape == "library":
        return LIBRARY_ANSWER, "library"
    return PLACEHOLDER, "placeholder"


def asked(ending: str) -> bool:
    return ending.startswith(ASKED) and ending != "needs_firm:none"


def _spec(registry: Registry, kind: str, code: str) -> AnswerSpec | None:
    found = registry.get(kind)
    return found.decl.answers.get(code) if found is not None else None


def _note(code: str, spec: AnswerSpec | None, how: str, asked_by: object = "") -> dict[str, Any]:
    """A question answered by fallback: its code, how its answer was picked, when, and the step that asked it."""
    import time

    return {"step": f"question:{code}", "shape": spec.shape if spec else "", "picked": how, "at": time.time(),
            "asked_by": str(asked_by or "")}  # fmt: skip


#: A replay that stopped on a step whose input or answer came from a fallback: "plumbing proven up to <step>",
#: never the job's own failure and never a pass (``reached_fallback_wall:<step>``).
FALLBACK_WALL = "reached_fallback_wall"
#: Endings that wait on someone (the firm, SMD, a later sitting): not a failure of the job.
WAITS = ("needs_firm:", "asked_firm:", "awaiting_firm:", "needs_smd:", "continue:", "waiting_")
#: The open help request of a runner state, the start of the failing step's last attempt, and the runner's own
#: second consult in that attempt (``second-<n>``, made after the step decided to stop): three whole statements.
OPEN_HELP = "SELECT job_id, step, opened_at FROM help_requests WHERE state = 'open' ORDER BY id DESC LIMIT 1"
LAST_ATTEMPT = "SELECT started_at FROM attempts WHERE job_id = ? AND step = ? ORDER BY id DESC LIMIT 1"
CONSULT = ("SELECT MIN(created_at) FROM calls WHERE job_id = ? AND step = ? AND call_key LIKE 'second-%' "
           "AND created_at >= ?")  # fmt: skip


def replay_states(root: Path) -> list[Path]:
    """Every runner state under a replay's scratch, at any depth (a run's own working copies left out)."""
    if not root.is_dir():
        return []
    return sorted(p for p in root.rglob("state.db") if "work" not in p.relative_to(root).parts[:-1])


def failure_at(home: Path) -> tuple[float, str] | None:
    """(when the failing step decided to stop, the step), from the replay's own runner state: its second consult's
    call, else its help request's opening; None when no help request is open (a crash, a stop with no help row).
    Every runner state under the replay's scratch is read (``replay_states``): a runner-only job laid out again
    through its seat job keeps its state under ``home/<job>/state``, not the scratch's own ``state``."""
    for db in replay_states(home):
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            row = conn.execute(OPEN_HELP).fetchone()
            if row is None or row[1] is None:
                continue
            start = conn.execute(LAST_ATTEMPT, (row[0], row[1])).fetchone()
            consult = conn.execute(CONSULT, (row[0], row[1], start[0] if start else 0.0)).fetchone()
        except sqlite3.Error:
            continue
        finally:
            conn.close()
        return min(x for x in (consult[0] if consult else None, float(row[2])) if x is not None), str(row[1])
    return None


def judged(got: dict[str, Any], line: dict[str, Any], home: Path) -> dict[str, Any]:
    """A replay's outcome; a failure ends ``reached_fallback_wall:<step>`` (its own ending kept beside it as
    ``failed``) ONLY when it can be dated (``failure_at``: the failing step's open help request) and that step was
    itself fed a fallback before it decided to stop. An undatable failure (a recorder's refusal, a crash in the
    sitting or finish code, a help request with no step) or one on a step no fallback fed is the job's own: it
    would fail live."""
    used = int((line.get("fallback_steps") or {}).get("n") or 0)
    code = str(got.get("code") or "")
    failed = got.get("outcome") == "crashed" or (got.get("outcome") == "stopped" and not code.startswith(WAITS))
    if not used or not failed:
        return got
    at = failure_at(home)
    if at is None:
        return got
    fed = [t for t, step in line.get("fallback_marks") or [] if step == at[1] and float(t) < at[0]]
    if not fed:
        return got  # no fallback fed the failing step before it stopped (a second consult after it does not count)
    return {"outcome": FALLBACK_WALL, "code": f"{FALLBACK_WALL}:{at[1]}", "failed": got}


def answer_open(home: Path, job_id: str, registry: Registry) -> dict[str, Any] | None:
    """The seat job's open firm question answered by fallback, in whichever runner state under ``home`` holds it,
    and its asked mark cleared so the next sitting runs it on. None when none is open or none is declared."""
    from workrunner_adapters import firm_answer

    assert_stub()
    for db in state_dbs(home) + ([home / "state.db"] if (home / "state.db").is_file() else []):
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            row = conn.execute(OPEN_WAIT).fetchone()
        finally:
            conn.close()
        if row is None:
            continue
        runner_job, wait_id, code, deadline, kind = int(row[0]), int(row[1]), str(row[2]), float(row[3]), str(row[4])
        spec = _spec(registry, kind, code)
        got = value_of(spec)
        if got is None:
            return None
        firm_answer.signal(home, job_id, (runner_job, wait_id, code, deadline), got[0], source="replay_fallback",
                           state_dir=db.parent)  # fmt: skip
        for marks in home.rglob(firm_answer.MARKS):
            kept = json.loads(marks.read_text(encoding="utf-8"))
            kept.pop(f"{code}:{wait_id}", None)
            marks.write_text(json.dumps(kept, indent=1), encoding="utf-8")
        return _note(code, spec, got[1], row[5])
    return None


def answer_in_store(st: store.Store, job: int, registry: Registry) -> dict[str, Any] | None:
    """A runner-only job's open firm question answered by fallback in its own store; None as ``answer_open``."""
    assert_stub()
    row = st.conn.execute(OPEN_WAIT_OF_JOB, (job,)).fetchone()
    if row is None:
        return None
    wait_id, code, kind = int(row[1]), str(row[2]), str(row[4])
    spec = _spec(registry, kind, code)
    got = value_of(spec)
    if got is None:
        return None
    signals.receive(st, job_id=job, idem_key=f"replay_fallback:{job}:{wait_id}",
                    payload={"type": "answer", "code": code, "value": got[0], "wait": wait_id},
                    now=SystemClock().now())  # fmt: skip
    return _note(code, spec, got[1], row[5])


def counted(by_stage: dict[str, int], questions: list[dict[str, Any]]) -> dict[str, Any]:
    """A replay's fallback steps: how many, and which (a model or session call by its stage, a question by code)."""
    steps = dict(by_stage)
    for q in questions:
        steps[q["step"]] = steps.get(q["step"], 0) + 1
    return {"n": sum(steps.values()), "steps": steps}


__all__ = ["FALLBACK_WALL", "LIBRARY_ANSWER", "failure_at", "judged", "MAX_QUESTIONS", "PLACEHOLDER", "answer_in_store", "answer_open", "asked", "counted",
           "value_of"]  # fmt: skip
