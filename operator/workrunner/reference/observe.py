"""What a driven row did, read from the runner's file and the stand-ins' file, and checked against the row.

``check_expect`` asserts the row's whole ``expect``. ``check_kill`` asserts
what D24 asks of a run with a kill in it: the same ending, each response at
most once, each act applied exactly once (or ``unknown`` and help where the
receiver has no lookup), and spend within the row's bounds plus one call per kill.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from workrunner.core import responses, spend
from workrunner.core.registry import Registry
from workrunner.reference.scenarios.schema import STANDIN_CALL_MICROS, Scenario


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


def _ro(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def observe(row: Scenario, state_dir: Path) -> Observed:
    progress = json.loads((state_dir / "progress.json").read_text())
    primary = int(progress["primary"])
    db, sdb = _ro(state_dir / "state.db"), _ro(state_dir / "standins.db")
    try:
        return _observe(db, sdb, primary, tuple(progress["companions"]), state_dir)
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
        job_id, generation, step = spend.parse_call_idem_key(key)
        if job_id == primary:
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
            for r in db.execute("SELECT step, stop_code FROM obstacles WHERE job_id = ? ORDER BY id", (primary,))
        ),
        step_in=bool(jobrow["step_in"]),
        spend=spend.spend_of(db, primary),
        inputs=json.loads(jobrow["inputs_json"]),
        cost_limit_hit=limit,
        companions=tuple(db.execute("SELECT state FROM jobs WHERE id = ?", (c,)).fetchone()[0] for c in companions),
        refused=tuple(r.code for r in Registry([state_dir / "kinds"]).refused),
    )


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
    # alternative (D14) is the job in help over an act whose outcome cannot be known.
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
