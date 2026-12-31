"""One test per fix from the 2026-12-05 review of builder C's files, each failing without its fix."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from document_deliverables.runs.core import declaration, reruns, store, versions
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.reference import actions_c
from document_deliverables.runs.reference.harness import Driver
from document_deliverables.runs.reference.scenarios.schema import Approve, Expect, Rerun, Scenario
from document_deliverables.runs.tests._support import KINDS, submit


def test_a_rerun_during_approval_posts_only_the_new_entry(tmp_path: Path) -> None:
    """Finding 1: a re-run merged into a job waiting on approval left the old act held and its wait open,
    so the first approval posted the old entry and a second posted the new one."""
    row = Scenario(
        id="review_rerun_approval",
        title="a re-run while an approval is open",
        kind="posting",
        inputs={"entry": "OLD"},
        level="prepares",
        script=(Rerun(inputs={"entry": "NEW"}), Approve(), Approve()),
        expect=Expect(state="finished", events=()),
    )
    Driver(row, tmp_path).drive()
    sdb = sqlite3.connect(tmp_path / "standins.db")
    posted = [json.loads(r[0]) for r in sdb.execute("SELECT payload_json FROM doorway_applied ORDER BY seq")]
    told = [r[0] for r in sdb.execute("SELECT which FROM responder_sent ORDER BY seq")]
    state = sqlite3.connect(tmp_path / "state.db").execute("SELECT state FROM jobs").fetchone()[0]
    assert (state, posted, told.count("here_it_is")) == ("finished", [{"entry": "NEW"}], 1)


def test_a_step_added_before_the_cursor_is_incompatible(rt: Runtime) -> None:
    """Finding 9: a new version adding a step before the job's place would never run that step."""
    job_id = submit(rt, "scripted", {"label": "note-1"})
    with rt.store.tx() as conn:
        conn.execute("UPDATE jobs SET cursor_step = 'work' WHERE id = ?", (job_id,))
        conn.execute(
            "INSERT INTO step_results (job_id, step, input_hash, generation, result_json, result_hash, source, "
            "committed_at) VALUES (?, 'prepare', 'h', 1, '{}', 'r', 'step', 0)",
            (job_id,),
        )
    raw = actions_c.read_decl(KINDS / "scripted" / "kind.toml")
    raw.update(version=2, resumes_from=[1])
    raw["step"] = [{"id": "intro", "mode": "code"}, *raw["step"]]
    problem = versions.incompatibility(rt.store.conn, job_id, 1, 1, declaration.parse(raw))
    assert problem is not None and "intro" in problem
    # Falsifier: the same release without the new step resumes.
    raw["step"] = raw["step"][1:]
    assert versions.incompatibility(rt.store.conn, job_id, 1, 1, declaration.parse(raw)) is None


def test_a_stopped_job_keeps_its_stop_through_after_help(rt: Runtime) -> None:
    """Finding 11: a re-run held during help must not restart a job a person stopped."""
    job_id = submit(rt, "scripted", {"label": "note-1"})
    with rt.store.tx() as conn:
        store.transition(conn, job_id, "stopped", "stopped", now=rt.now(), reason="stop_requested")
        conn.execute("UPDATE jobs SET pending_rerun_json = ? WHERE id = ?", ('{"note": "again"}', job_id))
        reruns.after_help(rt, conn, job_id, now=rt.now())
    row = store.job(rt.store.conn, job_id)
    assert (row["state"], row["generation"]) == ("stopped", 1)
