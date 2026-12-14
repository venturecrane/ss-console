"""The quick pass ranks a kind's candidates by how much of TODAY's kind their saved answers cover
(readiness_pick ``coverage``), newest as the tiebreak; a seat ledger row re-laid fresh covers nothing.

An invented kind of five parts (four model or agent steps and one declared question, plus a code step that
needs no answer): a newer home whose runner state answered none of them loses to an older home that answered
four. Read from the state files alone; nothing is laid out.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from workrunner.core.registry import Registry
from workrunner_adapters import readiness_pick
from workrunner_adapters.readiness_finder import Saved

KIND_TOML = """kind = "fb_cov"
version = 1
plugin = "plugin.py"

[cost]
cap_micros = 1000000

[questions.which]
text = "which set?"

[[step]]
id = "index"
mode = "code"
timeout_s = 30
"""
for _id in ("pick", "read", "draft", "check"):
    KIND_TOML += f'\n[[step]]\nid = "{_id}"\nmode = "agent"\npaid = true\nmodel = "standin-model"\ncheck = true\ntimeout_s = 30\n'


def _registry(tmp: Path) -> Registry:
    kind = tmp / "packs" / "fb_cov"
    kind.mkdir(parents=True)
    (kind / "kind.toml").write_text(KIND_TOML)
    (kind / "plugin.py").write_text("")
    return Registry([tmp / "packs"])


def _home(root: Path, job: str, answered_steps: list[str], answered_questions: list[str], version: int = 1) -> Path:
    """A seat job's home: its runner state with one seat-submitted job and the answers it settled."""
    home = root / job
    (home / "state").mkdir(parents=True)
    conn = sqlite3.connect(home / "state" / "state.db")
    conn.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, kind TEXT, inputs_json TEXT, routine_id TEXT, "
                 "submit_key TEXT, state TEXT, cursor_step TEXT, kind_version INTEGER)")  # fmt: skip
    conn.execute("CREATE TABLE calls (id INTEGER PRIMARY KEY, job_id INTEGER, step TEXT, reply_json TEXT)")
    conn.execute("CREATE TABLE waits (id INTEGER PRIMARY KEY, job_id INTEGER, wait_kind TEXT, code TEXT, state TEXT)")
    conn.execute("INSERT INTO jobs VALUES (1, 'fb_cov', ?, 'seat:fb_cov', ?, 'finished', '', ?)",
                 (json.dumps({}), job, version))  # fmt: skip
    for step in answered_steps:
        conn.execute("INSERT INTO calls (job_id, step, reply_json) VALUES (1, ?, '{}')", (step,))
    conn.execute("INSERT INTO calls (job_id, step, reply_json) VALUES (1, 'draft', NULL)")  # asked, never settled
    for code in answered_questions:
        conn.execute("INSERT INTO waits (job_id, wait_kind, code, state) VALUES (1, 'client_answer', ?, 'answered')",
                     (code,))  # fmt: skip
    conn.commit()
    conn.close()
    return home


NEWER, OLDER, LEDGER = "01JQ7Z8K3M4N5P6R7S8T9V0W2Z", "01JQ0A1B2C3D4E5F6G7H8J9K0M", "01JQ9Z9Z9Z9Z9Z9Z9Z9Z9Z9Z9Z"


def test_an_older_home_with_more_saved_answers_ranks_first(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    newer = _home(tmp_path / "ws", NEWER, [], [])
    older = _home(tmp_path / "ws", OLDER, ["pick", "read", "check"], ["which"])
    requests = [
        Saved(NEWER, "memo", "workspace_home", False, 200.0, home=newer),
        Saved(OLDER, "memo", "workspace_home", False, 100.0, home=older),
        Saved(LEDGER, "memo", "seat_ledger", False, 0.0, lane="drafting"),  # re-laid fresh: no saved answers
    ]
    by_id = {s.job_id: s for s in requests}
    assert readiness_pick.coverage(by_id[NEWER], registry) == (0, 5)
    assert readiness_pick.coverage(by_id[OLDER], registry) == (4, 5)  # the unsettled draft call is no answer
    assert readiness_pick.coverage(by_id[LEDGER], registry)[0] == 0
    ranked = [s.job_id for s in readiness_pick.candidates(requests, "memo", registry)]
    assert ranked == [OLDER, NEWER, LEDGER]
    # Without today's kind to measure against, the order is the newest first, as before.
    assert [s.job_id for s in readiness_pick.candidates(requests, "memo")] == [NEWER, OLDER, LEDGER]


def test_equal_coverage_keeps_the_newest_first(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    a = _home(tmp_path / "ws", OLDER, ["pick"], [])
    b = _home(tmp_path / "ws", NEWER, ["read"], [])
    requests = [Saved(OLDER, "memo", "workspace_home", False, 100.0, home=a),
                Saved(NEWER, "memo", "workspace_home", False, 200.0, home=b)]  # fmt: skip
    assert [s.job_id for s in readiness_pick.candidates(requests, "memo", registry)] == [NEWER, OLDER]


def test_answers_from_an_earlier_declaration_of_the_kind_cover_no_step(tmp_path: Path) -> None:
    """Only answers that would be served unchanged count: a step answered under an earlier version of the kind
    (its briefs, reads or models may have changed) covers nothing, as a replay refuses a changed work run; a
    client's answer to a declared question still counts."""
    registry = _registry(tmp_path)
    old = _home(tmp_path / "ws", OLDER, ["pick", "read", "check"], ["which"], version=0)
    assert readiness_pick.coverage(Saved(OLDER, "memo", "workspace_home", False, 100.0, home=old), registry) == (1, 5)
