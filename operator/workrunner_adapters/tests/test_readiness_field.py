"""The readiness sweep's field fixes (2026-12-13, the first sweep on a firm's workspace), each on invented data.

* Saved runner state is found at any depth under every root searched (the work runner's own, the firm's hand
  runs ``~/work/<firm>``), never in an environment or a run's working copies; SMD's own rehearsals only with
  ``--include-rehearsals``, labelled ``rehearsal``; each root reported with its census by kind and state.
* A seat read that refuses carries the reader's own reason beside its code, and the sweep shows that reason's
  fixed text (ids out), never only an exit code.
* A past request is no waiting job: the dry sitting makes the lanes' reads of it as dry reads.
* A document job whose queue file is gone is read from its job dir's copy; one whose copy is gone too has its
  envelope rebuilt from its request record on the seat and the request its saved state holds; a runner-only
  run whose folders were cleaned is laid out again through its seat job, on its own saved answers.
* A job the seat keeps only as its job dir's copy is classed ``kept_without_envelope``.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import dry_sitting, readiness_finder, readiness_replay, readiness_sweep, seat_take
from workrunner_adapters.readiness_finder import Root
from workrunner_adapters.tests.test_readiness_sweep import PLANTED, WorkspaceSeat, _rehearse
from workrunner_adapters.tests.test_rehearse_job import FAKE


def _runner_state(where: Path, kind: str = "discovery_responses", routine: str = "rehearsal") -> Path:
    """An invented runner state at ``where`` (its state.db), one job of ``kind``."""
    from workrunner.core import intake, store
    from workrunner.core.registry import Registry
    from workrunner.standins.clock import SystemClock
    from workrunner_adapters import seat_job

    where.mkdir(parents=True, exist_ok=True)
    st = store.Store(where / "state.db")
    intake.submit(st, Registry([seat_job.PACK_KINDS]), kind=kind, inputs={"matter": "M-1", "ask": "please"},
                  routine_id=routine, reply_to=None, now=SystemClock().now(), cost_cap_micros=1)  # fmt: skip
    st.conn.close()
    return where / "state.db"


def test_runner_state_is_found_at_any_depth_in_every_root_and_rehearsals_only_when_asked(tmp_path: Path) -> None:
    firm_runs = tmp_path / "work" / "fake-firm"
    _runner_state(firm_runs / "a" / "b" / "c" / "d" / "state")  # a hand-driven run, deep down
    _runner_state(firm_runs / ".venv" / "lib" / "state")  # an environment: never searched
    _runner_state(firm_runs / "x" / "state" / "work" / "run1")  # a run's working copy: never searched
    _runner_state(tmp_path / "dry" / "r1" / "state", kind="legal_memo")
    roots = [Root("~/workrunner", tmp_path / "workrunner"), Root("~/work/fake-firm", firm_runs)]
    saved, found = readiness_finder.saved_requests(roots, tmp_path / "cases", tmp_path / "logs")
    assert [(s.kind, s.source) for s in saved] == [("discovery_response", "runner_only")]
    assert found["roots"]["~/work/fake-firm"]["state_files"] == 1
    assert found["roots"]["~/work/fake-firm"]["runner_jobs_by_kind"] == {"discovery_responses": 1}
    assert found["roots"]["~/workrunner"]["state_files"] == 0  # searched, and said so
    with_dry = [*roots, Root("~/dry", tmp_path / "dry", rehearsal=True)]
    saved, found = readiness_finder.saved_requests(with_dry, tmp_path / "cases", tmp_path / "logs")
    assert sorted((s.kind, s.source) for s in saved) == [("discovery_response", "runner_only"), ("memo", "rehearsal")]
    assert found["roots"]["~/dry"]["rehearsal"] is True


def test_the_default_roots_are_the_work_runners_and_the_firms_hand_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", "/home/ops")
    a = readiness_sweep.build_parser().parse_args(["--firm", "fake-firm", "--out", "/o"])
    assert [(r.label, r.rehearsal) for r in readiness_sweep.roots_of(a)] == [
        ("~/workrunner", False), ("~/work/fake-firm", False)
    ]  # fmt: skip
    a = readiness_sweep.build_parser().parse_args(["--firm", "fake-firm", "--out", "/o", "--include-rehearsals"])
    assert [r.label for r in readiness_sweep.roots_of(a) if r.rehearsal] == ["~/dry", "~/fmt-proof-out"]


def test_a_refused_seat_read_is_named_by_the_readers_fixed_code_never_its_words() -> None:
    """One refusal helper (seat_take ``refusal_code``, #4612): the seat's code, else named from a pre-code seat's
    fixed words; the sweep shows the read and its code beside the stop."""
    said = {"ok": False, "refused": f"job 01JABCDEFGHJKMNPQRSTVWXYZ0 of {PLANTED} has no envelope on this seat"}
    assert seat_take.refusal_code(said) == "no_envelope"
    assert seat_take.refusal_code({"ok": False, "refused": "x", "code": "not_waiting"}) == "not_waiting"
    line = {"ending": "inputs_refused:not_waiting",
            "seat_refusals": [{"op": "demand_inputs", "error": "inputs_refused:not_waiting"}]}  # fmt: skip
    assert readiness_sweep.outcome(line, Path("/nowhere")) == {
        "outcome": "stopped", "code": "inputs_refused:not_waiting", "seat_read": "demand_inputs inputs_refused:not_waiting"
    }  # fmt: skip


def test_a_past_requests_lane_reads_are_dry_reads(tmp_path: Path) -> None:
    seen: list[tuple[str, dict[str, Any]]] = []

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        seen.append((op, args))
        return {"ok": False, "error": "inputs_refused:not_waiting"}

    dry = dry_sitting.DrySeat(seat, tmp_path)
    for op in ("demand_inputs", "records_plan", "negotiation_plan"):
        dry(op, {"job": "01JX"})
    assert [a.get("dry") for _op, a in seen] == [True, True, True]
    assert dry.refusals[0] == {"op": "demand_inputs", "error": "inputs_refused:not_waiting"}


def test_a_real_envelope_read_is_the_queues_alone_and_the_job_dir_copy_is_a_dry_read_only(tmp_path: Path) -> None:
    """Review of #4608: the copy a drafting job's dir keeps exists only once the seat's daemon claimed the job. A
    real sitting's or a finish's envelope read is the queue's alone (a claimed job is never drafted or filed
    again); only the dry sitting, replaying a past request, reads that copy (``kept_envelope``)."""
    from workrunner_adapters.seat_calls import RealSeat

    seat = RealSeat.__new__(RealSeat)
    seat.layout = {"DRAFTING_QUEUE": "/q", "JOBS_RUN": "/run"}
    seat.log = lambda _line: None  # type: ignore[method-assign]
    files = {"/run/drafting-jobs/01JKEPT/envelope.json": b'{"job_id": "01JKEPT", "document_class": "memo"}'}
    seat._read_file = lambda path: files.get(path)  # type: ignore[method-assign]
    assert seat.op_envelope("01JKEPT") == {"ok": False, "error": "not_queued"}  # claimed by the seat: not ours
    assert seat.op_kept_envelope("01JKEPT") == {"ok": True, "job": {"job_id": "01JKEPT", "document_class": "memo"}}
    dry = dry_sitting.DrySeat(seat, tmp_path)
    assert dry("envelope", {"job": "01JKEPT"})["job"]["job_id"] == "01JKEPT"  # the dry sitting's read only
    assert dry("envelope", {"job": "01JGONE"}) == {"ok": False, "error": "not_queued"}


def test_finish_from_refuses_a_replays_manifest_and_a_job_the_seat_no_longer_queues(tmp_path: Path) -> None:
    """Defense in depth: a readiness replay's manifest is marked and never filed for real; and a finish whose
    job is not in the drafting queue now (claimed or ended on the seat) files nothing."""
    import json

    from workrunner_adapters import finish_from
    from workrunner_adapters.dry_sitting import FINISH

    out = tmp_path / "dry"
    out.mkdir()
    (out / "record.json").write_text("{}")
    manifest = {"lane": "drafting", "job_id": "01JPAST", "matter_id": "m-7", "message_ref": "", "document_class": "memo",
                "revise_folder_id": "", "filings": [], "record_sha256": finish_from.sha256_of(out / "record.json")}  # fmt: skip
    (out / FINISH).write_text(json.dumps({**manifest, "replay": True}))
    assert finish_from.check_outputs("01JPAST", out) == "finish_replay_manifest"
    (out / FINISH).write_text(json.dumps(manifest))
    seat_ops: list[str] = []

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        seat_ops.append(op)
        return {"ok": False, "error": "not_queued"}  # the seat claimed it: its queue file is gone

    got = finish_from.finish_document("01JPAST", out=out, home=tmp_path / "home", seat=seat, claims=tmp_path / "none")
    assert got == "envelope_not_queued" and seat_ops == ["envelope"]  # nothing filed, nothing sent


RELAID = "01JRELAIDRELAIDRELAIDRELAI"


class RecordSeat(WorkspaceSeat):
    """The fake seat that keeps no envelope of the relaid job, only its request record (``drafting_record``)."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "drafting_record":
            self.asked = [*getattr(self, "asked", []), dict(args)]
            return {"ok": True, "job_id": RELAID, "matter_id": "m-7", "matter_number": "M-9",
                    "document_class": "discovery_response", "requester": "a@firm.example", "request_ref": "",
                    "file_to_matter_id": None, "state": "delivered"}  # fmt: skip
        if op == "envelope" and args["job"] == RELAID:
            return {"ok": False, "error": "not_queued"}
        if op == "pull_matter":
            (Path(args["dest"]) / "Special Interrogatories.pdf").write_bytes(b"%PDF fake")
            return {"ok": True, "files": 1}
        return super().__call__(op, args)


def test_a_rehearsal_whose_folders_were_cleaned_is_laid_out_again_through_its_seat_job(tmp_path: Path) -> None:
    (tmp_path / "fake.py").write_text(FAKE)
    home = tmp_path / "work" / "fake-firm" / "set-rerun"
    _rehearse(tmp_path, home)
    (tmp_path / "fake.py").unlink()  # no agent from here on
    for folder in ("matter", "base", "no-examples", "filed"):
        shutil.rmtree(home / folder, ignore_errors=True)  # cleaned, as the field found them
    (row,) = readiness_finder.rows_of(home / "state" / "state.db")
    seat = RecordSeat()
    line = readiness_replay.replay_runner(home / "state" / "state.db", row.id, tmp_path / "replay", timeout_s=120,
                                          seat=seat, lane_data=tmp_path / "none")  # fmt: skip
    assert seat.asked == [
        {"request_ref": "", "matter_number": "M-9", "document_class": "discovery_response"},
        {"job": RELAID},
    ]  # found by its request, then its envelope rebuilt from that record
    assert line["relaid"] == "through_seat_record" and line["envelope"] == "from_record"
    # Laid out again by the sitting's own pulls, its draft is asked with TODAY's reads (the seat's lay-out, not
    # the rehearsal's folders): the rehearsal's saved run answered another request, so it is never served
    # (it once was, as served_changed, and paired old files with today's to-do list). The replay's input
    # failure, never the job's.
    assert line["served"] == {"saved_answer_stale:draft": line["served"]["saved_answer_stale:draft"]}
    assert readiness_sweep.outcome(line, tmp_path / "replay") == {"outcome": "not_replayable",
                                                                  "code": "saved_answer_stale:draft"}  # fmt: skip


def test_a_revision_with_no_envelope_left_is_named_never_run_as_a_fresh_draft(tmp_path: Path) -> None:
    door = readiness_replay.RebuiltEnvelope(RecordSeat(), RELAID, {"job": RELAID}, "shorten it", revise=True)
    assert door("envelope", {"job": RELAID}) == {"ok": False, "error": "no_revise_block"}
    assert door.rebuilt == "no_revise_block"


def test_a_job_kept_only_as_its_job_dirs_copy_is_classed_apart() -> None:
    from workrunner_adapters import seat_calls

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "jobs": [{"tag": "0", "job": "01JQ", "from": "queue", "document_class": "memo"},
                                     {"tag": "0", "job": "01JD", "from": "job_dir", "document_class": "memo"}]}  # fmt: skip

    layout = seat_calls.layout(Path(__file__).resolve().parents[3])
    kept, how = readiness_finder.seat_kept_requests(seat, layout)
    assert how == "read" and kept is not None
    assert {(s.job_id, s.source) for s in kept} == {("01JQ", "seat_envelope"), ("01JD", "kept_without_envelope")}


def test_a_demand_inputs_refusal_is_its_fixed_code() -> None:
    """The demand reader refuses as the plan readers do (``code``), read by the one helper."""
    from workrunner_adapters.seat_demand import DemandOps

    out = '{"ok": false, "error": "refused", "why": "job 01JX is failed", "code": "not_waiting"}\n'

    class Seat(DemandOps):
        layout = {"JOBS_PYTHON": "/py"}

        def _root(self, argv: list[str]) -> subprocess.CompletedProcess[bytes]:
            return subprocess.CompletedProcess(argv, 2, out.encode(), b"")

    assert Seat().op_demand_inputs("01JX") == {"ok": False, "error": "inputs_refused:not_waiting"}
    assert sys.executable


def test_the_seats_request_record_read_names_the_envelope_fields_and_the_brokers_words(tmp_path: Path) -> None:
    """The seat-side script of ``drafting_record`` (seat_kept ``ROW_SCRIPT``), run here on an invented audit db: by
    job id, by request reference and class, else the newest of the matter's number and class; the broker's own copy
    of the request's words (``request_words``) and the job a revision revises, and no other column."""
    import json
    import sqlite3

    from workrunner_adapters.seat_calls import RealSeat
    from workrunner_adapters.seat_kept import DRAFTING_COLS, ROW_SCRIPT

    db = tmp_path / "audit.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE drafting_jobs (id TEXT, created_at TEXT, matter_id TEXT, matter_number TEXT, "
        "file_to_matter_id TEXT, document_class TEXT, requester TEXT, request_ref TEXT, state TEXT, "
        "request_text TEXT, request_words TEXT)"
    )
    conn.execute("CREATE TABLE audit_log (rowid_ INTEGER, action_type TEXT, metadata TEXT)")
    for jid, at in (("01JOLD", "2026-12-01"), ("01JNEW", "2026-12-05")):
        conn.execute("INSERT INTO drafting_jobs VALUES (?, ?, 'm-7', 'M-9', '', 'memo', 'a@firm.example', ?, "
                     "'delivered', ?, 'shorten the memo')", (jid, at, f"<{jid}@mail>", PLANTED))  # fmt: skip
    conn.execute("INSERT INTO audit_log VALUES (1, 'SUBMITTED_X', ?)",
                 (json.dumps({"job_id": "01JNEW", "mode": "revise", "revise_of": "01JOLD"}),))  # fmt: skip
    conn.commit()
    conn.close()

    def read(**q: str) -> dict[str, Any]:
        query = {"paths": [str(db)], "table": "drafting_jobs", "id": "id", "cols": list(DRAFTING_COLS),
                 "submitted": "SUBMITTED_X", **q}  # fmt: skip
        argv = [sys.executable, "-I", "-c", ROW_SCRIPT, json.dumps(query)]
        done = subprocess.run(argv, capture_output=True, check=True)  # noqa: S603 - this repo's own script
        assert PLANTED.encode() not in done.stdout  # a column not asked for is never read out
        return RealSeat._payload(done.stdout)

    old = read(job="01JOLD")
    assert old["job_id"] == "01JOLD" and old["matter_id"] == "m-7" and old["request_words"] == "shorten the memo"
    assert old["revise_of"] == ""
    assert read(job="01JNEW")["revise_of"] == "01JOLD"  # from its submitted audit row
    assert read(ref="<01JOLD@mail>", klass="memo")["job_id"] == "01JOLD"
    assert read(number="M-9", klass="memo")["job_id"] == "01JNEW"  # the newest of the matter's class
    assert read(ref="<nobody@mail>", number="M-9", klass="memo")["job_id"] == "01JNEW"  # an unknown ref: by number
    assert read(job="01JNONE") == {"ok": False, "error": "no_record"}


def test_the_seats_ledger_listing_is_ids_and_codes_of_every_lane(tmp_path: Path) -> None:
    """The seat-side script of ``ledger_jobs`` (seat_kept ``LEDGER_SCRIPT``) on an invented audit db: every row of
    each lane's table, once across the two audit files, its state and class and whether it revises; a table the
    db lacks is skipped; never a request or a matter. A db holding none of the tables answers ``no_ledger``."""
    import json
    import sqlite3

    from workrunner_adapters.seat_calls import RealSeat
    from workrunner_adapters.seat_kept import LEDGER_SCRIPT

    db, other = tmp_path / "audit.db", tmp_path / "volume.db"
    for path in (db, other):
        conn = sqlite3.connect(path)
        conn.execute("CREATE TABLE drafting_jobs (id TEXT, state TEXT, document_class TEXT, request_words TEXT)")
        conn.execute("CREATE TABLE records_jobs (job_id TEXT, state TEXT, request_text TEXT)")
        conn.execute("CREATE TABLE audit_log (action_type TEXT, metadata TEXT)")
        conn.execute("INSERT INTO drafting_jobs VALUES ('01JB', 'failed', 'mediation_brief', ?)", (PLANTED,))
        conn.execute("INSERT INTO drafting_jobs VALUES ('01JR', 'delivered', 'memo', ?)", (PLANTED,))
        conn.execute("INSERT INTO records_jobs VALUES ('01JD', 'delivered', ?)", (PLANTED,))
        conn.execute(
            "INSERT INTO audit_log VALUES ('SUBMITTED_X', ?)", (json.dumps({"job_id": "01JR", "mode": "revise"}),)
        )
        conn.commit()
        conn.close()
    specs = [["drafting", "drafting_jobs", "id", "document_class", "SUBMITTED_X"],
             ["records", "records_jobs", "job_id", "", ""], ["litigation", "litigation_jobs", "id", "", ""]]  # fmt: skip

    def listing(*paths: Path) -> dict[str, Any]:
        argv = [sys.executable, "-I", "-c", LEDGER_SCRIPT, json.dumps([str(p) for p in paths]), json.dumps(specs)]
        done = subprocess.run(argv, capture_output=True, check=True)  # noqa: S603 - this repo's own script
        assert PLANTED.encode() not in done.stdout
        return RealSeat._payload(done.stdout)

    got = listing(db, other)
    assert got["ok"] and sorted(
        (j["tag"], j["job"], j["state"], j["document_class"], j["revise"]) for j in got["jobs"]
    ) == [
        ("drafting", "01JB", "failed", "mediation_brief", False),
        ("drafting", "01JR", "delivered", "memo", True),
        ("records", "01JD", "delivered", "", False),
    ]
    empty = tmp_path / "empty.db"
    sqlite3.connect(empty).close()
    assert listing(empty) == {"ok": False, "error": "no_ledger"}


def test_the_seats_revise_parts_read_pairs_as_the_brokers_route_does(tmp_path: Path) -> None:
    """The seat-side script of ``revise_parts`` on an invented audit db, paired on the workspace by the broker's
    own ``pair_proven`` and ``one_draft_block``: the same block the route builds for one filed draft."""
    import json
    import sqlite3

    from workrunner_adapters.seat_calls import RealSeat
    from workrunner_adapters.seat_kept import REVISE_SCRIPT
    from workspace_broker.drafting_ledger import PROVEN_SQL, pair_proven
    from workspace_broker.drafting_route import one_draft_block

    db = tmp_path / "audit.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE drafting_jobs (id TEXT, state TEXT, document_class TEXT, folder_id TEXT, delivery_json TEXT)"
    )
    conn.execute("CREATE TABLE audit_log (action_type TEXT, metadata TEXT)")
    files = [{"role": "draft", "name": "Memo.docx", "size": 10}, {"role": "attorney_notes", "name": "n.md", "size": 3}]
    proven = [{"file_id": "f1", "size": 10, "sha256": "a" * 64}, {"file_id": "f2", "size": 3, "sha256": "b" * 64}]
    conn.execute("INSERT INTO drafting_jobs VALUES ('01JP', 'delivered', 'memo', 'fold-1', ?)",
                 (json.dumps({"files": files}),))  # fmt: skip
    conn.execute("INSERT INTO audit_log VALUES ('DELIVERY_PROVEN', ?)",
                 (json.dumps({"lane": "drafting", "job_id": "01JP", "files": proven}),))  # fmt: skip
    conn.commit()
    conn.close()
    q = {"paths": [str(db)], "table": "drafting_jobs", "job": "01JP", "proven_sql": PROVEN_SQL}
    argv = [sys.executable, "-I", "-c", REVISE_SCRIPT, json.dumps(q)]
    done = subprocess.run(argv, capture_output=True, check=True)  # noqa: S603 - this repo's own script
    got = RealSeat._payload(done.stdout)
    assert got["state"] == "delivered" and got["folder_id"] == "fold-1"
    paired = pair_proven(got["files"], got["proven"])
    assert paired is not None and [f["file_id"] for f in paired] == ["f1", "f2"]
    assert one_draft_block("01JP", "fold-1", paired) == {"prior_job_id": "01JP", "folder_id": "fold-1", "files": paired}


def test_a_seat_on_a_release_before_its_dry_reads_says_so_never_unreachable() -> None:
    """Until the seat runs a release with ``--dry``, the reader's argparse refuses it on stderr: named as such."""
    done = subprocess.CompletedProcess(["x"], 2, b"", b"error: unrecognized arguments: --dry\n")
    assert seat_take.dry_unknown(done) == {"ok": False, "error": "dry_read_unknown"}
    assert seat_take.dry_unknown(subprocess.CompletedProcess(["x"], 2, b"", b"")) is None


def test_a_replay_that_never_returns_is_cut_and_recorded_and_the_next_one_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The field sweep killed by an outer limit with nothing saved (2026-12-13): each replay is bounded, cut at
    its limit with the step it reached, the next runs, and the kind's counts are handed on after each one."""
    import time

    from workrunner_adapters import readiness_bound

    def replay_one(s: Any, where: Path, seat: Any, timeout_s: float, lane_data: Path) -> dict[str, Any]:
        if s.job_id == "01JHANG":
            time.sleep(3600)  # never returns
        return {"outcome": "reached_filing"}

    monkeypatch.setattr(readiness_sweep, "replay_one", replay_one)
    monkeypatch.setattr(readiness_bound, "GRACE_S", 0.0)
    picks = [readiness_finder.Saved(j, "memo", "workspace_home", False, 0.0) for j in ("01JHANG", "01JNEXT")]
    seen: list[dict[str, Any]] = []
    started = time.monotonic()
    got = readiness_sweep.sweep_kind("memo", picks, tmp_path, None, 1.0, tmp_path / "lane", None, seen.append)
    assert time.monotonic() - started < 30
    assert [r["job"] for r in got["replays"]] == ["01JHANG", "01JNEXT"]
    assert (
        got["replays"][0]["code"] == "replay_timeout:before_runner" and got["replays"][1]["outcome"] == "reached_filing"
    )
    done = [t for t in seen if not any(r.get("outcome") == "in_progress" for r in t["replays"])]
    assert len(seen) == 4 and len(done) == 2  # handed on before each replay (its row in_progress) and after
    assert done[0]["counts"] == {"replayed": 1, "stopped": 1}
    screen = capsys.readouterr().out
    assert "REPLAY memo 1/2 source=workspace_home job=01JHANG" in screen and "REPLAY memo 2/2" in screen


def test_past_the_sweeps_wall_the_rest_are_recorded_not_run(tmp_path: Path) -> None:
    import time

    picks = [readiness_finder.Saved("01JLATE", "memo", "workspace_home", False, 0.0)]
    got = readiness_sweep.sweep_kind("memo", picks, tmp_path, None, 1.0, tmp_path, time.monotonic() - 1)
    assert got["replays"][0]["code"] == "not_run:sweep_wall" and got["counts"] == {"not_run": 1}


def test_the_report_is_replaced_whole(tmp_path: Path) -> None:
    from workrunner_adapters import readiness_bound

    path = tmp_path / "readiness.json"
    readiness_bound.write_report(path, {"kinds": {}, "complete": False})
    readiness_bound.write_report(path, {"kinds": {"memo": {}}, "complete": True})
    assert __import__("json").loads(path.read_text()) == {"kinds": {"memo": {}}, "complete": True}
    assert not (tmp_path / ".readiness.json.tmp").exists()


def test_a_stopped_sweep_takes_its_replay_children_with_it() -> None:
    """Each replay child runs in its own session, so an outer kill of the sweep would orphan it: the sweep's
    own exit or signal kills every live child's group (readiness_bound ``kill_live``)."""
    from workrunner_adapters import readiness_bound

    child = subprocess.Popen(["sleep", "60"], start_new_session=True)
    readiness_bound.LIVE.add(child.pid)
    readiness_bound.kill_live()
    assert child.wait(timeout=5) != 0 and not readiness_bound.LIVE


def test_the_library_count_never_leaves_firm_files_in_the_systems_temp(tmp_path: Path) -> None:
    from workrunner_adapters import readiness_gates

    seen: list[str] = []

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        seen.append(args["base_dir"])
        return {"ok": True, "base": 1, "examples": 0}

    assert readiness_gates.library_counts(seat, "memo", tmp_path)["state"] == "read"
    assert Path(seen[0]).is_relative_to(tmp_path) and not Path(seen[0]).exists()
