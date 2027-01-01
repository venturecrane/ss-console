"""What a driven row did, read from the runner's file and the stand-ins' file, and checked against the row.

``check_expect`` asserts the row's whole ``expect``. ``check_kill`` asserts
what D24 asks of a run with a kill in it: the same ending, each response at
most once, each act applied exactly once (or ``unknown`` and help where the
receiver has no lookup), and spend within the row's bounds plus one call per kill.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import responses, spend
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.reference import actions_f, actions_g
from document_deliverables.runs.reference.scenarios.schema import STANDIN_CALL_MICROS, Scenario
from document_deliverables.runs.reference.scenarios.schema_batch import BatchExpect
from document_deliverables.runs.reference.scenarios.schema_second import SecondExpect

# The refusal a step sees for a keep over its ceiling, as its log records it (core/child.py).
_KEEP_REFUSED = re.compile(r"a kept file is at most (\d+) bytes")


@dataclass
class Observed:
    state: str
    reason: str | None
    generation: int
    events: tuple[str, ...]
    responses: tuple[tuple[str, str | None], ...]
    response_counts: dict[str, int]
    acts: dict[str, tuple[int, str]]
    applied_counts: dict[str, int]
    calls: dict[tuple[str, int], int]
    obstacles: tuple[tuple[str | None, str], ...]
    step_in: bool
    spend: int
    inputs: dict[str, Any]
    cost_limit_hit: str | None
    companions: tuple[str, ...]
    refused: tuple[str, ...] = field(default_factory=tuple)
    # The many-batch rows (D43): worker runs per call key in generation 1, the ceilings the runs were
    # given and the call rows reserved, the kept exhibit's size, and a refused keep's ceiling.
    worker_runs: dict[str, int] = field(default_factory=dict)
    run_ceilings: frozenset[int] = frozenset()
    kept_exhibit_bytes: int | None = None
    keep_refused_at: int | None = None
    # The second-agent rows (D46): help rows the second agent cleared, the draft step's result, and what each
    # consult was shown.
    second_rounds: int = 0
    draft_note: str | None = None
    consults: tuple[tuple[str, tuple[str, ...]], ...] = ()


def _ro(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def observe(row: Scenario, state_dir: Path) -> Observed:
    progress = json.loads((state_dir / "progress.json").read_text())
    primary = int(progress["primary"])
    db, sdb = _ro(state_dir / "state.db"), _ro(state_dir / "standins.db")
    try:
        obs = _observe(db, sdb, primary, tuple(progress["companions"]), state_dir)
        if isinstance(row.expect, (BatchExpect, SecondExpect)):
            _observe_batches(obs, db, sdb, primary, state_dir)
        if isinstance(row.expect, SecondExpect):
            _observe_second(obs, db, sdb, primary)
        return obs
    finally:
        db.close()
        sdb.close()


def _observe(
    db: sqlite3.Connection, sdb: sqlite3.Connection, primary: int, companions: tuple[int, ...], state_dir: Path
) -> Observed:
    jobrow = db.execute("SELECT * FROM jobs WHERE id = ?", (primary,)).fetchone()
    evs = db.execute("SELECT type, data_json FROM events WHERE job_id = ? ORDER BY id", (primary,)).fetchall()
    limit = next((json.loads(e[1] or "{}").get("limit") for e in evs if e[0] == "cost_limit_reached"), None)
    sent = [
        r
        for r in sdb.execute("SELECT idem_key, which, code FROM responder_sent ORDER BY seq")
        if responses.parse_idem_key(r[0])[0] == primary
    ]
    applied = Counter(r[0] for r in sdb.execute("SELECT idem_key FROM doorway_applied"))
    acts: dict[str, tuple[int, str]] = {}
    act_keys: dict[str, int] = {}
    for eff in db.execute(
        "SELECT idem_key, verb, state FROM effects WHERE job_id = ? AND act IN ('act', 'prepare') ORDER BY id",
        (primary,),
    ):
        before = acts.get(eff[1], (0, ""))[0]
        acts[eff[1]] = (before + applied[eff[0]], eff[2])
        act_keys[eff[0]] = applied[eff[0]]
    calls: Counter[tuple[str, int]] = Counter()
    for (key,) in sdb.execute("SELECT idem_key FROM model_calls"):
        task_id, generation, step = spend.parse_call_idem_key(key)
        if task_id == primary:
            calls[(step, generation)] += 1
    return Observed(
        state=jobrow["state"],
        reason=jobrow["reason_code"],
        generation=int(jobrow["generation"]),
        events=tuple(e[0] for e in evs),
        responses=tuple((r[1], r[2]) for r in sent),
        response_counts=dict(Counter(r[0] for r in sent)),
        acts=acts,
        applied_counts=act_keys,
        calls=dict(calls),
        obstacles=tuple(
            (r[0], r[1])
            for r in db.execute(
                "SELECT step, stop_code FROM obstacles WHERE job_id = ? AND cleared_by IS NULL ORDER BY id", (primary,)
            )
        ),
        step_in=bool(jobrow["step_in"]),
        spend=spend.spend_of(db, primary),
        inputs=json.loads(jobrow["inputs_json"]),
        cost_limit_hit=limit,
        companions=tuple(db.execute("SELECT state FROM jobs WHERE id = ?", (c,)).fetchone()[0] for c in companions),
        refused=tuple(r.code for r in Registry([state_dir / "kinds"]).refused),
    )


def _observe_batches(
    obs: Observed, db: sqlite3.Connection, sdb: sqlite3.Connection, primary: int, state_dir: Path
) -> None:
    if actions_f.has_runs_table(sdb):
        for (key,) in sdb.execute("SELECT DISTINCT call_key FROM worker_runs WHERE job_id = ?", (primary,)):
            obs.worker_runs[key] = actions_f.worker_runs(sdb, primary, key)
        reserved = {int(r[0]) for r in db.execute("SELECT price FROM calls WHERE job_id = ?", (primary,))}
        obs.run_ceilings = frozenset(actions_f.ceilings(sdb, primary) | reserved)
    found = db.execute(
        "SELECT result_json FROM step_results WHERE job_id = ? AND step = 'exhibits'", (primary,)
    ).fetchone()
    exhibit = (json.loads(found[0]) or {}).get("exhibit") if found else None
    obs.kept_exhibit_bytes = int(exhibit["size"]) if exhibit else None
    log = state_dir / "steps.log"
    hit = _KEEP_REFUSED.search(log.read_text(errors="replace")) if log.exists() else None
    obs.keep_refused_at = int(hit.group(1)) if hit else None


def _observe_second(obs: Observed, db: sqlite3.Connection, sdb: sqlite3.Connection, primary: int) -> None:
    obs.second_rounds = int(
        db.execute(
            "SELECT COUNT(*) FROM help_requests WHERE job_id = ? AND cleared_by = 'second'", (primary,)
        ).fetchone()[0]
    )
    found = db.execute(
        "SELECT result_json FROM step_results WHERE job_id = ? AND step = 'draft'", (primary,)
    ).fetchone()
    obs.draft_note = (json.loads(found[0]) or {}).get("note") if found else None
    obs.consults = tuple((key, tuple(files)) for key, files, _ in actions_g.consults_seen(sdb, primary))


def _check_second(e: SecondExpect, obs: Observed, out: list[str]) -> None:
    runs = obs.worker_runs
    if e.draft_runs is not None and runs.get("draft", 0) != e.draft_runs:
        out.append(f"draft runs: got {runs.get('draft', 0)}, expected {e.draft_runs}")
    consults = sum(n for key, n in runs.items() if key.startswith("second-"))
    if e.second_runs is not None and consults != e.second_runs:
        out.append(f"consult runs: got {consults}, expected {e.second_runs}")
    if e.second_rounds is not None and obs.second_rounds != e.second_rounds:
        out.append(f"rows the second agent cleared: got {obs.second_rounds}, expected {e.second_rounds}")
    if e.note_reached is not None and (obs.draft_note is not None) != e.note_reached:
        out.append(f"note reached the draft: got {obs.draft_note!r}, expected {e.note_reached}")


def _check_batches(e: BatchExpect, obs: Observed, out: list[str]) -> None:
    if e.worker_runs is not None:
        got = tuple(obs.worker_runs.get(f"b{n}", 0) for n in range(1, len(e.worker_runs) + 1))
        if got != e.worker_runs:
            out.append(f"worker runs: got {got!r}, expected {e.worker_runs!r}")
    if e.run_ceiling_micros is not None and obs.run_ceilings - {e.run_ceiling_micros}:
        out.append(f"run ceilings: got {sorted(obs.run_ceilings)}, expected only {e.run_ceiling_micros}")
    if e.kept_exhibit_bytes is not None and obs.kept_exhibit_bytes != e.kept_exhibit_bytes:
        out.append(f"kept exhibit: got {obs.kept_exhibit_bytes!r} bytes, expected {e.kept_exhibit_bytes}")
    if e.keep_refused_at is not None and obs.keep_refused_at != e.keep_refused_at:
        out.append(f"keep refused at: got {obs.keep_refused_at!r}, expected {e.keep_refused_at}")


def check_expect(row: Scenario, obs: Observed) -> list[str]:
    e = row.expect
    out: list[str] = []

    def same(what: str, got: Any, want: Any) -> None:
        if got != want:
            out.append(f"{what}: got {got!r}, expected {want!r}")

    same("state", obs.state, e.state)
    same("reason", obs.reason, e.reason)
    same("generation", obs.generation, e.generation)
    same("events", obs.events, e.events)
    same("responses", obs.responses, tuple((s.response, s.code) for s in e.responses))
    same("acts", obs.acts, {a.verb: (a.applied, a.final) for a in e.acts})
    for c in e.paid_calls:
        same(f"paid calls {c.step}/{c.generation}", obs.calls.get((c.step, c.generation), 0), c.count)
    same("obstacles", obs.obstacles, tuple((o.step, o.stop_code) for o in e.obstacles))
    same("step_in", obs.step_in, e.step_in)
    if not e.spend_min <= obs.spend <= e.spend_max:
        out.append(f"spend: {obs.spend} outside {e.spend_min}..{e.spend_max}")
    if e.final_inputs is not None:
        same("final inputs", obs.inputs, e.final_inputs)
    same("cost limit hit", obs.cost_limit_hit, e.cost_limit_hit)
    if e.kind_refused is not None and e.kind_refused not in obs.refused:
        out.append(f"kind_refused: {e.kind_refused} not among {obs.refused}")
    same("companions", obs.companions, tuple(c.state_at_primary_end for c in row.companions))
    if isinstance(e, BatchExpect):
        _check_batches(e, obs, out)
    if isinstance(e, SecondExpect):
        _check_second(e, obs, out)
    return out


def check_kill(row: Scenario, obs: Observed, kills: int) -> list[str]:
    e = row.expect
    out: list[str] = []
    unknown_ok = not row.world.receiver_lookup and any(final == "unknown" for _, final in obs.acts.values())
    if unknown_ok:
        if obs.state != "waiting_help" or "effect_unknown" not in [code for _, code in obs.obstacles]:
            out.append(f"ending: an unknown act must end in help, got {obs.state}")
    elif (obs.state, obs.reason) != (e.state, e.reason):
        out.append(f"ending: got {obs.state}/{obs.reason}, expected {e.state}/{e.reason}")
    twice = {k: n for k, n in obs.response_counts.items() if n > 1}
    if twice:
        out.append(f"responses sent more than once: {twice}")
    # A kill cannot lose a response either: each is sent exactly once. The one permitted
    # alternative (D14) is the task in help over an act whose outcome cannot be known.
    want = Counter((s.response, s.code) for s in e.responses)
    got = Counter(obs.responses)
    if not unknown_ok and got != want:
        out.append(f"responses: sent {dict(got)}, expected each of {dict(want)} exactly once")
    over = {k: n for k, n in obs.applied_counts.items() if n > 1}
    if over:
        out.append(f"acts applied more than once: {over}")
    for act in e.acts:
        applied = obs.acts.get(act.verb, (0, ""))[0]
        if applied != act.applied and not (unknown_ok and applied <= 1):
            out.append(f"act {act.verb}: applied {applied}, expected {act.applied}")
    if not e.spend_min <= obs.spend <= e.spend_max + kills * STANDIN_CALL_MICROS:
        out.append(f"spend: {obs.spend} outside {e.spend_min}..{e.spend_max} + {kills} call(s)")
    return out
