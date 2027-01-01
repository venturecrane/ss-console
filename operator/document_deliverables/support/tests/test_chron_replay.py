"""The $0 replay of a delivered chronology through the direct route (chron_replay.py): a direct call is served the
old session's answer only when its brief and every input file are the old run's unchanged; a reshaped call (the
gap's second turn) is refused unless asked for and then counted apart; an agent session is served the old run of
the same request; and anything else raises, so the step fails and no model is called.

The old task's state is made here in the shape the runner keeps (its calls and kept files). Every value is
invented; no model is called.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import common, direct as DR
from document_deliverables.support import chron_replay as RP

PAGES = "[visit 2025-03-04 | Example Clinic]\n=== FILE: Clinic.pdf (fileId f1) ===\n[p.1]\nKnee pain 5 of 10.\n"
ROWS = {"rows": [{"cat": "complaint", "fact": "knee pain 5 of 10", "file": "Clinic.pdf", "p": 1}]}


class Old:
    """An old task's state dir: one task, its calls, its kept files."""

    def __init__(self, tmp: Path) -> None:
        self.dir = tmp / "old"
        (self.dir / "kept" / "1").mkdir(parents=True)
        self.conn = sqlite3.connect(self.dir / "state.db")
        self.conn.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, kind TEXT, inputs_json TEXT)")
        self.conn.execute("CREATE TABLE step_results (job_id INT, step TEXT, generation INT, result_json TEXT)")
        self.conn.execute("CREATE TABLE calls (id INTEGER PRIMARY KEY, job_id INT, call_key TEXT, request_hash TEXT,"
                          " request_json TEXT, reply_json TEXT)")  # fmt: skip
        self.conn.execute("INSERT INTO jobs VALUES (1, 'medical_chronology', ?)", (json.dumps({"matter": "FX-1"}),))

    def keep(self, name: str, data: bytes) -> dict[str, Any]:
        sha = hashlib.sha256(data).hexdigest()
        (self.dir / "kept" / "1" / sha).write_bytes(data)
        return {"name": name, "sha256": sha, "size": len(data)}

    def run(self, key: str, request: dict[str, Any], answer: dict[str, bytes], rhash: str = "ab" * 32) -> None:
        files = [self.keep(n, d) for n, d in answer.items()]
        reply = {"content": {"ok": True, "files": files, "usage_micros": 900}, "cost_micros": 900, "usage": {}}
        self.conn.execute("INSERT INTO calls (job_id, call_key, request_hash, request_json, reply_json) "
                          "VALUES (1, ?, ?, ?, ?)", (key, rhash, json.dumps(request), json.dumps(reply)))  # fmt: skip
        self.conn.commit()


class Ctx:
    """Just enough of Ctx for ``direct.request``: kept texts."""

    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}

    def kept(self, ref: dict[str, Any]) -> bytes:
        return self.blobs[ref["sha256"]]


def _facts_request(old: Old, pages: str = PAGES) -> tuple[dict[str, Any], dict[str, Any]]:
    """(the old session's request, the new direct call's) for one chunk's facts run."""
    brief = common.brief("facts", "v4")
    ref = old.keep("pages.txt", PAGES.encode())
    texts = {hashlib.sha256(pages.encode()).hexdigest(): pages}
    new_ref = {"name": "pages.txt", "sha256": hashlib.sha256(pages.encode()).hexdigest(), "size": len(pages)}
    new = DR.request(Ctx(), "facts:v001:0.0", brief, [new_ref], "rows.json", texts, cache_inputs=True)
    assert new is not None
    return {"brief": brief, "reads": [ref], "timeout_s": 3600, "max_cost_micros": 4_000_000}, new


IDEM = "1:1:facts:facts:v001:0.0:0123456789abcdef"


def test_an_unchanged_call_is_served_the_old_sessions_answer_at_no_cost(tmp_path: Path) -> None:
    old = Old(tmp_path)
    was, new = _facts_request(old)
    old.run("facts:v001:0.0", was, {"rows.json": json.dumps(ROWS).encode()})
    model = RP.ReplayModel(RP.OldTask(old.dir))
    reply = model.call(IDEM, new)
    assert reply.content["json"] == ROWS and reply.cost_micros == 0
    assert dict(model.counts["served"]) == {"facts": 1} and not model.unreplayable


def test_a_call_whose_input_changed_is_refused_and_no_answer_is_made_up(tmp_path: Path) -> None:
    """A variation the replay was not built from: the same key, one character of the pages different."""
    old = Old(tmp_path)
    was, _new = _facts_request(old)
    old.run("facts:v001:0.0", was, {"rows.json": json.dumps(ROWS).encode()})
    _was, changed = _facts_request(old, PAGES.replace("5 of 10", "6 of 10"))
    model = RP.ReplayModel(RP.OldTask(old.dir))
    with pytest.raises(RP.Unreplayable):
        model.call(IDEM, changed)
    with pytest.raises(RP.Unreplayable):
        model.call("1:1:facts:facts:v009:0.0:0123456789abcdef", changed)  # a key the old task never had
    assert model.unreplayable == ["facts:v001:0.0", "facts:v009:0.0"] and not model.counts["served"]


def test_the_gaps_second_turn_is_unreplayable_unless_asked_and_then_counted_apart(tmp_path: Path) -> None:
    old = Old(tmp_path)
    was, new = _facts_request(old)
    old.run("gap:v001:0.0", {"brief": "gap brief", "reads": []}, {"rows.json": b'{"rows": []}'})
    turn = DR.follow_up(new, json.dumps(ROWS), "inputs/pages.txt is the file given in the first message.")
    idem = "1:1:facts:gap:v001:0.0:0123456789abcdef"
    with pytest.raises(RP.Unreplayable):
        RP.ReplayModel(RP.OldTask(old.dir)).call(idem, turn)
    model = RP.ReplayModel(RP.OldTask(old.dir), serve_reshaped=True)
    assert model.call(idem, turn).content["json"] == {"rows": []}
    assert dict(model.counts["reshaped"]) == {"gap": 1} and not model.counts["served"]


def test_an_agent_session_is_served_only_the_old_run_of_the_same_request(tmp_path: Path) -> None:
    old = Old(tmp_path)
    old.run("form", {"brief": "b"}, {"form.json": b'{"columns": []}'}, rhash="cd" * 32)
    worker = RP.ReplayWorker(RP.OldTask(old.dir))
    out = tmp_path / "out"
    out.mkdir()
    reply = worker.run("1:1:write:form:" + "cd" * 8, {"out_dir": str(out)})
    assert reply.ok and reply.usage_micros == 0 and (out / "form.json").read_bytes() == b'{"columns": []}'
    with pytest.raises(RP.Unreplayable):
        worker.run("1:1:write:form:" + "ef" * 8, {"out_dir": str(out)})
    assert worker.unreplayable == ["form"]


def test_the_listing_names_each_chronology_home_with_its_recorded_runs_and_nothing_else(tmp_path: Path) -> None:
    home = tmp_path / "homes" / "01JOBCHRON"
    (home / "state" / "c1").mkdir(parents=True)
    old = Old(tmp_path)
    old.run("sort:0", {"brief": "b", "reads": []}, {"sort.json": b"{}"})
    old.conn.close()
    (old.dir / "state.db").rename(home / "state" / "c1" / "state.db")
    (home / "envelope.json").write_text(json.dumps({"units": [{"unit": "c1", "client_name": "Robin Example"}]}))
    (home / ".DELIVERED").write_text("2026-12-09\n")
    (tmp_path / "homes" / "01JOBDRAFT").mkdir()
    (tmp_path / "homes" / "01JOBDRAFT" / "envelope.json").write_text(json.dumps({"kind": "discovery"}))
    listed = RP.listing(tmp_path / "homes")
    assert listed == [{"task": "01JOBCHRON", "delivered": "2026-12-09", "update": False, "recorded_runs": {"c1": 1}}]
    assert "Robin" not in json.dumps(listed), "ids and counts only"
