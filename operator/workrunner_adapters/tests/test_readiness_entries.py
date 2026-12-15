"""The runner-only folder entries of the readiness sweep (readiness_entries.py), on an invented home per kind.

One rule for every kind: the doorway reads only what the saved home laid out, and a home lacking what its
kind's first step needs ends ``missing_input:<what>``. A chronology rehearsed on an invented case folder (the
stand-in kind, case_folder ``run_case``) is replayed from its own laid-out records on its saved answers alone
and reaches filing; the same run saved while it was still waiting on help is judged by reaching its cursor
again and counted by that state. A demand and a records request: the entry reads the home's lay-out and
listing as they were kept, and a home without them is named, never guessed. Every name and value is invented.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest

from workrunner.core import intake, store
from workrunner.core.registry import Registry
from workrunner.standins.clock import SystemClock
from workrunner_adapters import case_folder, readiness_entries, readiness_finder, readiness_replay, readiness_sweep
from workrunner_adapters import rehearse_job, seat_job
from workrunner_adapters.tests.chron_fakes import MATTER, FakeTools
from workrunner_adapters.tests.test_case_folder import AGENT

STAND_IN = Path(__file__).parent / "chron_kind"


@pytest.fixture
def stand_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(case_folder, "PACK_KINDS", STAND_IN)
    monkeypatch.setattr(seat_job, "PACK_KINDS", STAND_IN)


def _chron_rehearsal(tmp: Path) -> Path:
    """A chronology rehearsed on this workspace on an invented case: its out folder holds records and state."""
    case = tmp / "case"
    (case / "matter").mkdir(parents=True)
    for fid, (name, data) in MATTER.items():
        (case / "matter" / f"{fid} {name}").write_bytes(data)
    (case / "request.txt").write_text("Please prepare a medical chronology.")
    for part in ("base", "examples"):
        (case / "library" / part).mkdir(parents=True)
        (case / "library" / part / f"{part}.docx").write_bytes(b"PK firm")
    client = {"matter": "FX-0412", "name": "Dana Whitcombe", "birth_date": "1984-03-17", "id_prefixed": True}
    (case / "client.json").write_text(json.dumps(client))
    (tmp / "agent.py").write_text(AGENT)
    out = tmp / "ws" / "workrunner" / "chron-rehearsal"
    args = rehearse_job.build_parser().parse_args(
        ["--kind", "medical_chronology", "--case", str(case), "--out", str(out), "--state", str(out / "state"),
         "--pages-left", "100", "--worker-cmd", f"{sys.executable} {tmp / 'agent.py'}"]
    )  # fmt: skip
    assert case_folder.run_case(args, tools=FakeTools())["ending"]["state"] == "finished"
    shutil.copytree(case / "library", out / "library")  # the firm's library, kept beside the laid-out records
    shutil.rmtree(case)  # the case is gone: only what the home laid out is left
    return out / "state" / "state.db"


def _library_seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
    """The firm's library as the seat holds it now: the same base and example the rehearsal's home kept."""
    if op == "library":
        for part, key in (("base", "base_dir"), ("examples", "examples_dir")):
            (Path(args[key]) / f"{part}.docx").write_bytes(b"PK firm")
        return {"ok": True, "base": 1, "examples": 1}
    if op == "rules":
        Path(args["dest"]).write_text("", encoding="utf-8")
        return {"ok": True}
    return {"ok": False, "error": "no_such_op"}


def test_a_chronology_runner_only_home_replays_from_its_own_records_and_reaches_filing(
    tmp_path: Path, stand_in: None
) -> None:
    db = _chron_rehearsal(tmp_path)
    saved, _ = readiness_finder.saved_requests(tmp_path / "ws" / "workrunner", tmp_path / "cases", tmp_path / "logs")
    (chron,) = [s for s in saved if s.kind == "medical_chronology"]
    assert chron.source == "runner_only" and chron.db == db
    line = readiness_replay.replay_runner(db, int(chron.runner_job or 0), tmp_path / "replay", timeout_s=120,
                                          tools=FakeTools(), seat=_library_seat)  # fmt: skip
    assert line["ending"] == "finished" and line["filed"] >= 1, line
    assert line["library"] == "today"  # the seat's library now, never the home's saved copy
    assert line["served"].get("no_saved_answer", 0) == 0 and line["served"].get("served_exact", 0) >= 1
    assert readiness_sweep.outcome(line, tmp_path / "replay") == {"outcome": "reached_filing"}


def test_a_chronology_saved_while_waiting_on_help_is_judged_at_its_cursor_and_counted_by_state(
    tmp_path: Path, stand_in: None
) -> None:
    db = _chron_rehearsal(tmp_path)
    order = Registry([STAND_IN]).get("medical_chronology").decl.order  # type: ignore[union-attr]
    conn = sqlite3.connect(db)
    paid = {s for (s,) in conn.execute("SELECT DISTINCT step FROM calls")}
    cursor = next(s for s in order if s in paid)  # the first paid step: the saved run stopped there for help
    later = order[order.index(cursor) :]
    for step in later:
        conn.execute("DELETE FROM calls WHERE step = ?", (step,))
    conn.execute("UPDATE jobs SET state = 'waiting_help', cursor_step = ?", (cursor,))
    conn.commit()
    conn.close()
    (row,) = readiness_finder.rows_of(db)
    line = readiness_replay.replay_runner(db, row.id, tmp_path / "replay", timeout_s=120, tools=FakeTools(),
                                          seat=_library_seat)  # fmt: skip
    assert line["old_state"] == "waiting_help" and line["saved_cursor"] is True, line
    assert line["no_saved_answer_by_stage"], line  # its answers ran out exactly where the saved run stopped
    assert readiness_sweep.outcome(line, tmp_path / "replay") == {"outcome": "reached_saved_cursor",
                                                                  "code": "waiting_help"}  # fmt: skip


def test_a_saved_run_that_stopped_on_its_own_question_still_counts_stopped(tmp_path: Path) -> None:
    """The cursor rule passes only a replay that ran out of saved answers there: one that ends on its own
    declared question or stop is that stop, so the sweep can still fail on it."""
    line = {"ending": "needs_firm:example_needed", "saved_cursor": True, "old_state": "waiting_help",
            "no_saved_answer_by_stage": {}}  # fmt: skip
    assert readiness_sweep.outcome(line, tmp_path) == {"outcome": "stopped", "code": "needs_firm:example_needed"}


def test_the_cursor_rule_says_no_when_the_replay_stopped_short(tmp_path: Path, stand_in: None) -> None:
    """A replay whose runner job stopped before the step the saved run was at did not reach it."""
    order = Registry([STAND_IN]).get("medical_chronology").decl.order  # type: ignore[union-attr]
    st = store.Store(tmp_path / "state.db")
    job = intake.submit(st, Registry([STAND_IN]), kind="medical_chronology", routine_id="t", reply_to=None,
                        inputs={"matter": "M-1", "ask": "a", "client_name": "C", "client_birth_date": "1990-01-01",
                                "pages_left": 1}, now=SystemClock().now(), cost_cap_micros=1)  # fmt: skip
    st.conn.execute("UPDATE jobs SET state = 'waiting_help', cursor_step = ? WHERE id = ?", (order[0], job))
    old = readiness_finder.Row(1, "medical_chronology", {}, "rehearsal", "", "waiting_help", order[-1])
    assert readiness_entries.saved_cursor(old, st.conn, job) is False
    old.cursor_step = order[0]
    assert readiness_entries.saved_cursor(old, st.conn, job) is True


def _runner_home(tmp: Path, kind: str, inputs: dict[str, Any]) -> Path:
    """An invented runner-only home: one runner job of ``kind`` in its state, as a rehearsal leaves it."""
    home = tmp / "ws" / "workrunner" / f"{kind}-rehearsal"
    (home / "state").mkdir(parents=True)
    st = store.Store(home / "state" / "state.db")
    intake.submit(st, Registry([seat_job.PACK_KINDS]), kind=kind, inputs=inputs, routine_id="rehearsal",
                  reply_to=None, now=SystemClock().now(), cost_cap_micros=1)  # fmt: skip
    st.conn.close()
    return home


DEMAND = {"matter": "M-7", "ask": "a demand please", "wants": ["gap_audit", "demand"]}
RECORDS = {"matter": "M-8", "ask": "the intake form please"}


@pytest.mark.parametrize(
    ("kind", "inputs", "code"),
    [("demand_letter", DEMAND, "missing_input:demand_layout"), ("matter_documents", RECORDS, "missing_input:listing"),
     ("discovery_responses", {"matter": "M-9", "ask": "responses"}, "missing_input:matter_files")],
)  # fmt: skip
def test_a_home_lacking_what_its_first_step_reads_is_named_never_guessed(
    tmp_path: Path, kind: str, inputs: dict[str, Any], code: str
) -> None:
    home = _runner_home(tmp_path, kind, inputs)
    line = readiness_replay.replay_runner(home / "state" / "state.db", 1, tmp_path / "replay", timeout_s=30)
    assert line == {"ending": code}
    assert readiness_sweep.outcome(line, tmp_path / "replay") == {"outcome": "not_replayable", "code": code}


def test_a_demand_home_is_read_through_its_own_layout(tmp_path: Path) -> None:
    from workrunner_adapters.demand_rehearsal import LAYOUT, DemandDoorway

    home = _runner_home(tmp_path, "demand_letter", DEMAND)
    (home / "layout" / "scan").mkdir(parents=True)
    (home / "base").mkdir()
    entry = readiness_entries.entry_of("demand_letter")
    assert entry is not None
    root = readiness_entries.laid_out_root(home / "state" / "state.db", entry.marker)
    door = entry.build(root, DEMAND, tmp_path / "scratch", tmp_path / "state", None)
    assert isinstance(door, DemandDoorway) and door.folders[LAYOUT] == home / "layout"
    assert door.read(LAYOUT, {"matter": "M-7"}) == {"path": str(home / "layout")}
    # Its scanned pages go to the shared page reader (demand_pages.py), with no page store in a replay.
    (home / "layout" / "laid_out.json").write_text(json.dumps({"documents": []}))
    assert door.read("stored_pages", {"matter": "M-7", "pages": [["doc-1", 1]]}) == {"pages": {}}
    assert door.folders["firm_base"] == home / "base" and door.folders["rules"].read_text() == ""


def test_a_records_home_is_read_through_its_served_listing_and_the_files_it_opened(tmp_path: Path) -> None:
    home = _runner_home(tmp_path, "matter_documents", RECORDS)
    rows = [{"id": "f1", "name": "Intake.pdf", "folder": "Client", "type": "pdf", "size": 9},
            {"id": "f2", "name": "Bill.pdf", "folder": "Billing", "type": "pdf", "size": 9}]  # fmt: skip
    (home / "listing.json").write_text(json.dumps(rows))
    (home / "opened" / "a1b2c3" / "Client").mkdir(parents=True)
    (home / "opened" / "a1b2c3" / "Client" / "Intake.pdf").write_bytes(b"%PDF intake")
    entry = readiness_entries.entry_of("matter_documents")
    assert entry is not None
    root = readiness_entries.laid_out_root(home / "state" / "state.db", entry.marker)
    door = entry.build(root, RECORDS, tmp_path / "scratch", tmp_path / "state", None)
    facts = door.read("file_facts", {"matter": "M-8", "files": ["f1", "f2"]})["facts"]
    assert facts["f1"]["sha256"] and facts["f2"]["sha256"] is None  # one the old run never opened: not invented
    listing = json.loads(Path(door.read("listing", {"matter": "M-8"})["path"]).read_text())
    assert [r["id"] for r in listing] == ["f1", "f2"]


def test_the_planner_has_no_entry_and_says_so(tmp_path: Path) -> None:
    assert readiness_entries.entry_of("work_order") is None
    assert readiness_entries.entry_of("legal_memo") is readiness_entries.DOCUMENTS


class _PullSeat:
    """The seat a cleaned chronology is laid out again through: its ledger row's matter id, the matter's files, the
    firm's library and rules. Every read only, as the dry seat sends them."""

    def __init__(self, matter_id: str = "m-0412") -> None:
        self.matter_id, self.ops = matter_id, []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(op)
        if op == "ledger_row":
            ok = args.get("matter_number") == "FX-0412" and self.matter_id
            return (
                {"ok": True, "job_id": "01JCHRONO", "matter_id": self.matter_id}
                if ok
                else {"ok": False, "error": "no_record"}
            )
        if op == "pull_matter":
            dest = Path(args["dest"])
            for fid, (name, data) in MATTER.items():
                (dest / f"{fid} {name}").write_bytes(data)
            return {"ok": True, "files": len(MATTER), "not_read": []}
        if op == "library":
            for part in ("base_dir", "examples_dir"):
                (Path(args[part]) / "firm.docx").write_bytes(b"PK firm")
            return {"ok": True, "base": 1, "examples": 1}
        if op == "rules":
            Path(args["dest"]).write_text("")
            return {"ok": True}
        if op == "matter_listing":
            return {
                "ok": True,
                "files": [{"id": fid, "name": name, "folderId": "f"} for fid, (name, _d) in MATTER.items()],
            }
        return {"ok": False, "error": "no_such_op"}


def test_a_chronology_whose_records_were_cleaned_is_laid_out_again_by_its_own_code(
    tmp_path: Path, stand_in: None
) -> None:
    """The quick run skipped seven chronologies missing_input:records: a delivered home keeps no records. Laid out
    again from its matter's id (its own ledger row), by the chronology's own lay-out, it replays and reaches filing."""
    db = _chron_rehearsal(tmp_path)
    for gone in ("records", "matter", "library"):
        shutil.rmtree(db.parent.parent / gone, ignore_errors=True)  # cleaned, as a delivered home is
    (row,) = readiness_finder.rows_of(db)
    assert readiness_entries.laid_out_root(db, "records/manifest.json") is None
    seat = _PullSeat()
    line = readiness_replay.replay_runner(db, row.id, tmp_path / "replay", timeout_s=120, tools=FakeTools(), seat=seat)
    assert line.get("relaid") == "through_seat_pull", line
    assert line["ending"] == "finished" and line["served"].get("no_saved_answer", 0) == 0, line
    assert {"ledger_row", "pull_matter", "library", "rules"} <= set(seat.ops)
    assert (tmp_path / "replay" / "relaid" / "inputs" / "records" / "manifest.json").is_file()  # on the workspace


def test_a_chronology_with_no_matter_record_stays_missing_and_says_why(tmp_path: Path, stand_in: None) -> None:
    db = _chron_rehearsal(tmp_path)
    shutil.rmtree(db.parent.parent / "records", ignore_errors=True)
    (row,) = readiness_finder.rows_of(db)
    line = readiness_replay.replay_runner(db, row.id, tmp_path / "replay", timeout_s=120, tools=FakeTools(),
                                          seat=_PullSeat(matter_id=""))  # fmt: skip
    assert line == {"ending": "missing_input:records", "relaid": "not_relaid:no_matter_record"}
