"""The readiness sweep's second round (2026-12-13 field run, 0 of 23 reaching filing), each cause on invented fixtures.

* The finder read only the seat's queue files and job dirs, which the seat wipes: a kind the seat ran by its own
  route (no workspace home) read ``never_requested``. Every job is now found from the seat's ledgers
  (``ledger_jobs``), one rule for every lane.
* A revision's ``revise`` block was not rebuilt (``envelope_no_revise_block``): it is now, as the broker's route
  builds it for one filed draft, from the ledger's record of the job it revises.
* A delivered home keeps no inputs (seat_home ``keep_as_delivered``): a cleaned demand or records home is laid
  out again through its seat job, its envelope rebuilt from the ledger row and the saved request.
* The chronology's drain fell at the replay's start (``continue:start_0``): the wall now puts it at the limit.
* Where a replay's time went was not measured (``replay_timeout:before_runner``): every seat call is timed, and a
  cut replay names the call it was in.
* A chronology stopped on its base (``base_not_short_form``) did not say which base: the saved home's and
  today's library base are each reported, and a home that kept no base is given today's.

Every name, matter and request here is invented; a planted name never reaches a line the sweep prints or writes.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import readiness_bound, readiness_entries, readiness_finder, readiness_rebuild
from workrunner_adapters import readiness_replay, readiness_sweep, seat_job, sitting
from workrunner_adapters.readiness_finder import Saved
from workrunner_adapters.tests.test_readiness_sweep import PLANTED, WorkspaceSeat, _where

BRIEF = "01JBRIEFLEDGERONLYBRIEFLED"
RECORDS = "01JRECORDSLEDGERONLYRECORD"
REVISION = "01JREVISIONREVISIONREVISIO"
PRIOR = "01JPRIORPRIORPRIORPRIORPRI"
WORDS = f"please draft the mediation brief for {PLANTED}"


class LedgerSeat(WorkspaceSeat):
    """The fake seat whose ledgers hold a mediation brief its own route ran (failed, no home here, no queue file)
    and a records request; its drafting record keeps the request's words, as the broker's does."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "ledger_jobs":
            return {"ok": True, "jobs": [
                {"tag": "drafting_jobs", "job": BRIEF, "state": "failed", "document_class": "mediation_brief", "revise": False},
                {"tag": "records_jobs", "job": RECORDS, "state": "delivered", "document_class": "", "revise": False},
            ]}  # fmt: skip
        if op == "drafting_record" and args.get("job") == BRIEF:
            return {"ok": True, "job_id": BRIEF, "matter_id": "m-7", "matter_number": "M-7",
                    "document_class": "mediation_brief", "requester": "a@firm.example", "request_ref": "<b@mail>",
                    "file_to_matter_id": None, "state": "failed", "request_words": WORDS, "revise_of": ""}  # fmt: skip
        return super().__call__(op, args)


def test_a_kind_the_seat_ran_by_its_own_route_is_found_from_its_ledger_and_replayed(tmp_path: Path) -> None:
    seat = LedgerSeat()
    report = readiness_sweep.run(_where(tmp_path), seat, tmp_path / "out", kinds=["mediation_brief", "depo_outline"])
    assert report["found"]["seat_ledger"] == "read"
    assert report["found"]["seat_ledger_jobs"] == {"mediation_brief": 1, seat_job.RECORDS: 1}
    brief = report["kinds"]["mediation_brief"]
    assert brief["requests_found"]["seat_ledger"] == 1 and brief["hand_work_known"] == 1  # a failed row: hand work
    (row,) = [r for r in brief["replays"] if r["job"] == BRIEF]
    assert row["source"] == "seat_ledger" and row["envelope"] == "from_record"  # rebuilt from its row and words
    assert row["outcome"] != "not_replayable" and brief["verdict"] != "never_requested"
    assert row["seat_ops"]["envelope"]["calls"] >= 1  # every seat call timed
    assert report["kinds"]["depo_outline"]["verdict"] == "never_requested"  # the ledgers were read and hold none
    written = (tmp_path / "out" / "readiness.json").read_text()
    assert PLANTED not in written and "please draft" not in written  # the request's words never leave the replay


def test_a_ledger_row_of_a_lane_no_builder_rebuilds_is_named_never_run(tmp_path: Path) -> None:
    """A chronology's clients are in neither the ledger nor the request index (a litigation list's row is rebuilt
    since 2026-12-14: test_readiness_litigation_rebuild.py)."""
    s = Saved("01JCHRONOLOGYCHRONOLOGYCHR", seat_job.CHRONOLOGY, "seat_ledger", False, 0.0, lane="medchron")
    got = readiness_sweep.replay_one(s, tmp_path / "r", LedgerSeat(), 60, tmp_path / "none")
    assert got["outcome"] == "not_replayable" and got["code"] == "envelope_not_rebuilt:medchron"


def test_a_records_row_is_rebuilt_from_its_ledger_row_and_the_seats_request_index() -> None:
    """Every lane whose own builder makes its envelope from its ledger row and the request's words is replayable:
    a records request's words read from the seat's request index by its message id, its envelope by
    records_ledger.validate_envelope; the words stay in the replay's memory."""
    from workrunner_adapters import readiness_finder

    asked: list[dict[str, Any]] = []

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op in ("records_envelope", "kept_envelope"):
            return {"ok": False, "error": "not_queued"}
        if op == "ledger_row":
            return {"ok": True, "job_id": RECORDS, "matter_id": None, "requester": "a@firm.example",
                    "request_ref": "AAMkAGI2invented", "message_ref": "AAMkAGI2invented", "trigger": "request",
                    "ack": "turn", "state": "delivered"}  # fmt: skip
        if op == "request_text":
            asked.append(args)
            return {"ok": True, "text": f"please send the intake forms for {PLANTED}"}
        return {"ok": False, "error": "no_such_op"}

    lane = readiness_rebuild.lanes()["records"]
    door = readiness_rebuild.RebuiltEnvelope(seat, RECORDS, {"job": RECORDS}, "", revise=False, lane="records")
    got = door(lane.op, {"job": RECORDS})
    assert door.rebuilt == "from_record", door.rebuilt
    assert got["job"]["kind"] == "records" and got["job"]["request_text"].startswith("please send")
    assert asked == [{"ref": "AAMkAGI2invented"}]
    s = Saved(RECORDS, seat_job.RECORDS, "seat_ledger", False, 0.0, lane="records")
    assert readiness_finder.SOURCES and readiness_sweep.rebuilt_lanes() >= {"records", "demand", "drafting"}
    from workrunner_adapters import readiness_pick

    assert readiness_pick.replayable(s)


def test_the_ledger_listing_reads_every_lane_named_by_its_broker_ledger() -> None:
    asked: list[Any] = []

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        asked.append(args["specs"])
        return {"ok": True, "jobs": [{"tag": "litigation_jobs", "job": "01JL", "state": "delivered", "document_class": "",
                                      "revise": False},
                                     {"tag": "drafting_jobs", "job": "01JV", "state": "held", "document_class": "memo",
                                      "revise": True}]}  # fmt: skip

    got, how = readiness_finder.seat_ledger_requests(seat)
    assert how == "read" and got is not None
    assert {(s.job_id, s.kind, s.hand_work) for s in got} == {("01JL", seat_job.LITIGATION, False),
                                                              ("01JV", "revise_memo", True)}  # fmt: skip
    tables = {spec[0] for spec in asked[0]}
    assert len(tables) == 6 and all(t.endswith("_jobs") for t in tables)  # each as its broker ledger names it
    assert {s.lane for s in got} == {"litigation", "drafting"}  # the rebuild lane, else the table's stem


class ReviseSeat:
    """A seat whose drafting record names the job a revision revises, and that job's delivered parts."""

    def __init__(self, klass: str = "memo", state: str = "delivered", drafts: int = 1) -> None:
        self.klass, self.state, self.drafts = klass, state, drafts
        self.ops: list[str] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(op)
        if op == "envelope":
            return {"ok": False, "error": "not_queued"}
        if op == "drafting_record":
            return {"ok": True, "job_id": REVISION, "matter_id": "m-7", "matter_number": "M-7",
                    "document_class": self.klass, "requester": "a@firm.example", "request_ref": "<r@mail>",
                    "file_to_matter_id": None, "request_words": "shorten it", "revise_of": PRIOR}  # fmt: skip
        if op == "revise_parts":
            files = [{"role": "draft", "name": f"Draft {n}.docx", "size": 10 + n} for n in range(self.drafts)]
            proven = [{"file_id": f"f{n}", "size": 10 + n, "sha256": "c" * 64} for n in range(self.drafts)]
            return {"ok": True, "state": self.state, "document_class": self.klass, "folder_id": "fold-9",
                    "files": files, "proven": proven}  # fmt: skip
        return {"ok": False, "error": "no_such_op"}


def test_a_revision_is_rebuilt_with_the_block_the_brokers_route_builds() -> None:
    door = readiness_rebuild.RebuiltEnvelope(ReviseSeat(), REVISION, {"job": REVISION}, "", revise=False)
    got = door("envelope", {"job": REVISION})
    assert door.rebuilt == "from_record" and got["ok"]
    env = got["job"]
    assert env["revise"]["prior_job_id"] == PRIOR and env["revise"]["folder_id"] == "fold-9"
    assert [f["file_id"] for f in env["revise"]["files"]] == ["f0"]
    assert env["request_text"] == "shorten it" and env["document_class"] == "memo" and env["job_id"] == REVISION


@pytest.mark.parametrize(
    ("seat", "code"),
    [
        (ReviseSeat(klass="discovery_set"), "revise_snapshot_unread"),
        (ReviseSeat(state="failed"), "revise_prior_not_delivered"),
        (ReviseSeat(drafts=2), "revise_not_one_draft"),
    ],
)
def test_a_revision_the_route_would_not_build_as_one_draft_is_named(seat: ReviseSeat, code: str) -> None:
    door = readiness_rebuild.RebuiltEnvelope(seat, REVISION, {"job": REVISION}, "", revise=True)
    assert door("envelope", {"job": REVISION}) == {"ok": False, "error": code}
    assert door.rebuilt == code  # never a revision run as a fresh draft


def test_the_job_dirs_copy_is_used_before_any_rebuild() -> None:
    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "kept_envelope":
            return {"ok": True, "job": {"job_id": REVISION, "document_class": "memo"}}
        return {"ok": False, "error": "not_queued"}

    door = readiness_rebuild.RebuiltEnvelope(seat, REVISION, {"job": REVISION}, "", revise=False)
    assert door("envelope", {"job": REVISION})["job"]["job_id"] == REVISION and door.rebuilt == "kept_copy"


MATTER = "0a1b2c3d-0000-4000-8000-000000000007"


def test_a_cleaned_demand_home_gets_its_envelope_rebuilt_from_its_ledger_row() -> None:
    asked: list[dict[str, Any]] = []

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "ledger_row":
            asked.append(args)
            return {"ok": True, "job_id": "01JDEM", "matter_id": MATTER, "matter_number": "2024-0007",
                    "file_to_matter_id": None, "requester": "A@Firm.example", "request_ref": "<req1@mail.example>"}  # fmt: skip
        return {"ok": False, "error": "not_queued"}

    lane = readiness_rebuild.lanes()["demand"]
    door = readiness_rebuild.RebuiltEnvelope(seat, "01JDEM", {"job": "01JDEM"}, "a demand please", revise=False,
                                             lane="demand", wants=["demand"])  # fmt: skip
    got = door(lane.op, {"job": "01JDEM"})
    assert door.rebuilt == "from_record", door.rebuilt
    assert got["job"]["matter"] == {"id": MATTER, "number": "2024-0007"} and got["job"]["deliverables"] == ["demand"]
    assert got["job"]["requested_by"] == "a@firm.example" and got["job"]["kind"] == "demand"
    assert asked[0]["table"] == "demand_jobs" and "request_text" not in asked[0]["cols"]


def test_a_cleaned_home_is_relaid_only_for_a_lane_that_rebuilds_it() -> None:
    assert readiness_replay._relay_lane(seat_job.DEMAND) == "demand"
    assert readiness_replay._relay_lane(seat_job.RECORDS) == "records"
    assert readiness_replay._relay_lane("discovery_responses") == "drafting"
    assert readiness_replay._relay_lane(seat_job.CHRONOLOGY) is None  # its ledger keeps no clients: named, not run


def test_the_replay_wall_puts_the_chronologys_drain_and_the_drafting_deadline_at_the_limit() -> None:
    before = sitting.PAUSE_BEFORE_S
    with readiness_replay.replay_wall(600):
        now = time.monotonic()
        assert abs(sitting.pause_time(None) - (now + 600)) < 5  # not at once (``continue:start_0``)
        assert abs(seat_job.STARTED + seat_job.WALL_S - seat_job.DELIVER_MARGIN_S - (now + 600)) < 5
    assert sitting.PAUSE_BEFORE_S == before


def test_every_seat_call_is_timed_and_a_cut_replay_names_the_call_it_was_in(tmp_path: Path) -> None:
    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": op != "rules", "error": "not_found"}

    timed = readiness_bound.Timed(seat, tmp_path)
    timed("envelope", {})
    timed("rules", {})
    ops = readiness_bound.seat_ops(tmp_path)
    assert ops["envelope"]["calls"] == 1 and ops["rules"]["calls"] == 1
    assert "end rules" in (tmp_path / readiness_bound.SEAT_OPS).read_text() and "not_found" in (
        tmp_path / readiness_bound.SEAT_OPS).read_text()  # fmt: skip
    with (tmp_path / readiness_bound.SEAT_OPS).open("a") as log:
        log.write("start pull_matter\n")  # a call that never returned
    assert readiness_bound.in_flight(tmp_path) == "pull_matter"
    assert readiness_bound.step_reached(tmp_path) == "before_runner:pull_matter"
    assert readiness_bound.seat_ops(tmp_path)["pull_matter"]["open"] == 1


def test_a_replay_cut_inside_a_seat_read_names_that_read(tmp_path: Path) -> None:
    def hangs(where: Path) -> dict[str, Any]:
        def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "pull_matter":
                time.sleep(60)
            return {"ok": True}

        timed = readiness_bound.Timed(seat, where)
        timed("envelope", {})
        timed("pull_matter", {})
        return {"outcome": "reached_filing"}

    got = readiness_bound.bounded(hangs, (tmp_path / "r",), tmp_path / "r", timeout_s=0.5)
    assert got["code"] == "replay_timeout:before_runner:pull_matter"
    assert got["seat_ops"]["pull_matter"]["open"] == 1 and got["seat_ops"]["envelope"]["calls"] == 1


def _short_form() -> bytes:
    from packs.law_ca.tests import chron_support as cs

    return cs.SHORT_FORM_BASE


def test_the_base_facts_say_which_base_failed(tmp_path: Path) -> None:
    assert readiness_entries.base_facts(None) == "present=no,docx=0,picks=no"
    empty = tmp_path / "empty"
    empty.mkdir()
    assert readiness_entries.base_facts(empty) == "present=yes,docx=0,picks=no"
    good = tmp_path / "good"
    good.mkdir()
    (good / f"{PLANTED} base.docx").write_bytes(_short_form())
    (good / "broken.docx").write_bytes(b"not a zip")
    facts = readiness_entries.base_facts(good)
    assert facts == "present=yes,docx=2,picks=yes" and PLANTED not in facts


def test_a_home_that_kept_no_base_gets_todays_library_never_an_empty_one(tmp_path: Path) -> None:
    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        assert op in ("library", "rules", "voice") and args["kind"] == "medical_chronology"
        if op == "voice":
            return {"ok": False, "error": "no_such_op"}  # a chronology's voice not read: laid out all the same
        if op == "rules":
            Path(args["dest"]).write_text("", encoding="utf-8")
            return {"ok": True}
        (Path(args["base_dir"]) / "base.docx").write_bytes(_short_form())
        return {"ok": True, "base": 1, "examples": 0}

    root, scratch = tmp_path / "home" / "inputs", tmp_path / "scratch"
    root.mkdir(parents=True)
    assert readiness_entries.base_dir_of(root) is None
    assert readiness_entries.todays_library(seat, seat_job.CHRONOLOGY, scratch) == "today"
    folders = readiness_entries._library(root, scratch)
    assert folders["firm_base"] == scratch / "firm_base" and readiness_entries.base_facts(folders["firm_base"]) == (
        "present=yes,docx=1,picks=yes")  # fmt: skip
    assert readiness_entries.todays_library(None, seat_job.CHRONOLOGY, scratch) == "today_unread"
    assert readiness_entries.todays_library(seat, seat_job.DEMAND, scratch) == "no_library"  # its own slot


def test_a_stop_on_the_base_carries_its_facts_into_the_kinds_stops(tmp_path: Path) -> None:
    line = {"ending": "help_base_not_short_form", "base": {"saved": "present=no,docx=0,picks=no",
                                                           "today": "present=yes,docx=1,picks=yes"}}  # fmt: skip
    got = readiness_sweep.outcome(line, tmp_path)
    assert got["outcome"] == "stopped" and got["base"] == (
        "saved:present=no,docx=0,picks=no today:present=yes,docx=1,picks=yes")  # fmt: skip


def test_the_report_never_carries_the_rebuilt_envelope(tmp_path: Path) -> None:
    """A replay's row keeps how its envelope was found, never the envelope."""
    s = Saved(BRIEF, "mediation_brief", "seat_ledger", True, 0.0, lane="drafting")
    got = readiness_sweep.replay_one(s, tmp_path / "r", LedgerSeat(), 120, tmp_path / "none")
    assert got["envelope"] == "from_record"
    assert PLANTED not in json.dumps(got) and "please draft" not in json.dumps(got)


LONG = ("draft the brief; " * 400)[:6000]  # 6000 characters, past the broker's 4000-character copy


class WordsSeat:
    """A seat whose drafting row keeps the broker's copy of the words cut at its cap, and whose request index keeps
    the whole request, or none (``indexed``)."""

    def __init__(self, indexed: bool) -> None:
        from workspace_broker.drafting_new_ask import MAX_WORDS

        self.indexed, self.cut = indexed, LONG[:MAX_WORDS]
        self.asked: list[dict[str, Any]] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "envelope":
            return {"ok": False, "error": "not_queued"}
        if op == "drafting_record":
            return {"ok": True, "job_id": BRIEF, "matter_id": "m-7", "matter_number": "M-7",
                    "document_class": "mediation_brief", "requester": "a@firm.example", "request_ref": "<long@mail>",
                    "file_to_matter_id": None, "request_words": self.cut, "revise_of": ""}  # fmt: skip
        if op == "request_text":
            self.asked.append(args)
            return {"ok": True, "text": LONG} if self.indexed else {"ok": False, "error": "no_request"}
        return {"ok": False, "error": "no_such_op"}


def test_a_long_request_is_rebuilt_whole_from_the_seats_request_index() -> None:
    seat = WordsSeat(indexed=True)
    door = readiness_rebuild.RebuiltEnvelope(seat, BRIEF, {"job": BRIEF}, "", revise=False)
    got = door("envelope", {"job": BRIEF})
    assert door.rebuilt == "from_record" and len(got["job"]["request_text"]) == len(LONG) == 6000
    assert seat.asked == [{"ref": "<long@mail>"}]  # by the request's own reference


def test_a_request_cut_at_the_cap_with_no_whole_copy_is_refused_never_replayed_short() -> None:
    door = readiness_rebuild.RebuiltEnvelope(WordsSeat(indexed=False), BRIEF, {"job": BRIEF}, "", revise=False)
    assert door("envelope", {"job": BRIEF}) == {"ok": False, "error": "request_words_truncated"}
    assert door.rebuilt == "request_words_truncated"


def test_the_seats_request_index_read_returns_the_whole_words_by_reference(tmp_path: Path) -> None:
    """The seat-side script of ``request_text`` (seat_kept ``REQUEST_SCRIPT``) on an invented request index."""
    import sqlite3
    import subprocess
    import sys

    from workrunner_adapters.seat_calls import RealSeat
    from workrunner_adapters.seat_kept import REQUEST_SCRIPT

    db = tmp_path / "requests.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE requests (vendor_message_id TEXT, internet_message_id TEXT, received_at TEXT, "
                 "request_text TEXT)")  # fmt: skip
    conn.execute("INSERT INTO requests VALUES ('AAMk-long', '<long@mail>', '2026-12-01', ?)", (LONG,))
    conn.commit()
    conn.close()

    def read(ref: str) -> dict[str, Any]:
        argv = [sys.executable, "-I", "-c", REQUEST_SCRIPT, str(db), ref]
        done = subprocess.run(argv, capture_output=True, check=True)  # noqa: S603 - this repo's own script
        return RealSeat._payload(done.stdout)

    assert read("<long@mail>") == {"ok": True, "text": LONG, "subject": ""}
    assert read("AAMk-long") == {"ok": True, "text": LONG, "subject": ""}  # a records row names it by its message id
    assert read("<other@mail>") == {"ok": False, "error": "no_request"}


def _state_with(db: Path, jobs: list[tuple[str, str, dict[str, Any]]]) -> None:
    """A runner state holding these jobs: (kind, submit key, inputs)."""
    import sqlite3

    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, kind TEXT, inputs_json TEXT, routine_id TEXT, "
                 "submit_key TEXT, state TEXT, cursor_step TEXT)")  # fmt: skip
    for kind, key, inputs in jobs:
        conn.execute("INSERT INTO jobs (kind, inputs_json, routine_id, submit_key, state, cursor_step) "
                     "VALUES (?, ?, 'seat:x', ?, 'finished', '')", (kind, json.dumps(inputs), key))  # fmt: skip
    conn.commit()
    conn.close()


def test_a_mixed_state_never_hands_one_job_another_jobs_words(tmp_path: Path) -> None:
    db = tmp_path / "home" / "state" / "state.db"
    _state_with(db, [
        (seat_job.DEMAND, "01JOTHER:1", {"matter": "M-1", "ask": "the other demand's words", "wants": ["demand"]}),
        (seat_job.RECORDS, "01JMINE:1", {"matter": "M-2", "ask": "my records request"}),
    ])  # fmt: skip
    assert readiness_replay.saved_request([db], "01JMINE").ask == "my records request"
    assert readiness_replay.saved_request([db], "01JOTHER").wants == ["demand"]
    assert readiness_replay.saved_request([db], "01JNOBODY") == readiness_replay.Asked()  # none: never another's


def test_a_relayed_home_replays_its_own_rows_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = tmp_path / "home" / "state" / "state.db"
    _state_with(db, [
        (seat_job.DEMAND, "", {"matter": "M-1", "ask": "the first job's words", "request_ref": "<a1@mail.example>"}),
        (seat_job.DEMAND, "", {"matter": "M-2", "ask": "the second job's words", "request_ref": "<a2@mail.example>"}),
    ])  # fmt: skip
    seen: dict[str, Any] = {}

    def fake_replay(saved: Any, job: str, out: Path, seat: Any, **kw: Any) -> dict[str, Any]:
        seen["asked"] = kw["asked"]
        return {"ending": "delivered"}

    monkeypatch.setattr(readiness_replay, "replay", fake_replay)

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "job_id": "01JSEATDEMAND"}

    second = readiness_finder.rows_of(db)[1]
    readiness_replay.relay(db, second, tmp_path / "out", seat, 60, tmp_path / "none")
    assert seen["asked"].ask == "the second job's words"  # its own row, never the state's first job
