"""A set revision's envelope rebuilt by the broker's own route, equal to the block the broker queued (2026-12-13).

The quick pass ended ``revise_discovery_response`` at ``envelope_revise_set_not_rebuilt``. A set revision's block
(every document the thread's deliveries filed, by file id) is now rebuilt by calling the broker's ``route`` on
what it read when the revision was submitted (readiness_revise_set.py). Each test submits the revision through
the real broker on an invented seat, wipes the queue file as the seat does, and rebuilds it from the seat-side
scripts' reads alone. Names, threads and ids are invented.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

BROKER_TESTS = Path(__file__).resolve().parents[2] / "workspace_broker" / "tests"
sys.path.insert(0, str(BROKER_TESTS))

from test_drafting_route_propounded import ASKED, OTHER, REPLIES, THREADS, _delivered  # noqa: E402 - imported after the broker tests folder is on the path
from test_drafting_route_workspace import _seat, _sets, _taken, _with_exhibits  # noqa: E402 - imported after the broker tests folder is on the path
from test_drafting_verbs import call  # noqa: E402 - imported after the broker tests folder is on the path

from workrunner_adapters import readiness_rebuild  # noqa: E402 - imported after the broker tests folder is on the path
from workrunner_adapters.seat_calls import RealSeat  # noqa: E402 - imported after the broker tests folder is on the path
from workrunner_adapters.seat_kept import KeptOps  # noqa: E402 - imported after the broker tests folder is on the path


class LocalSeat(KeptOps):
    """The seat's read-only scripts run here, on the invented seat's own files; the queue file already wiped."""

    _payload = staticmethod(RealSeat._payload)

    def __init__(self, audit: str, requests: Path, lane_dir: Path) -> None:
        self.layout = {"AUDIT_DB": audit, "REQUESTS_DB": str(requests), "TASKS_RUN": str(lane_dir)}

    def _root(self, argv: list[str]) -> subprocess.CompletedProcess[bytes]:
        argv = [sys.executable if a == "python3" else a for a in argv]
        return subprocess.run(argv, capture_output=True, check=False)  # noqa: S603 - this repo's own scripts

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "envelope":
            return {"ok": False, "error": "not_queued"}
        handler = getattr(self, f"op_{op}", None)
        return handler(**args) if handler is not None else {"ok": False, "error": "no_such_op"}


def _index(tmp: Path) -> Path:
    return _index_of(tmp, THREADS)


def _index_of(tmp: Path, threads: dict[str, str]) -> Path:
    """The seat's request index: each request's conversation id, as the gateway records it."""
    tmp.mkdir(parents=True, exist_ok=True)
    path = tmp / "requests.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE requests (vendor_message_id TEXT, internet_message_id TEXT, received_at REAL, "
                 "thread_ref TEXT, request_text TEXT)")  # fmt: skip
    for n, (ref, thread) in enumerate(threads.items()):
        conn.execute("INSERT INTO requests VALUES (?, ?, ?, ?, '')", (f"v{n}", ref, float(n), thread))
    conn.commit()
    conn.close()
    return path


def _rebuilt(tmp: Path, db: str, job: str, lane_dir: Path) -> tuple[dict[str, Any], str]:
    seat = LocalSeat(db, _index(tmp), lane_dir)
    door = readiness_rebuild.RebuiltEnvelope(seat, job, {"job": job}, "", revise=False, scratch=tmp / "scratch")
    return door("envelope", {"job": job}), door.rebuilt


@pytest.mark.parametrize("ref,text", REPLIES)
def test_a_set_revision_is_rebuilt_equal_to_the_block_the_broker_queued(tmp_path: Path, ref: str, text: str) -> None:
    broker, db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    prior = _delivered(broker, writer, ASKED)
    out = call(broker, "drafting_job_submit", envelope=_sets(ref, text))
    assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == prior
    queued = json.loads((queue / f"{out['job_id']}.json").read_text())
    (queue / f"{out['job_id']}.json").unlink()  # the seat wipes it
    got, how = _rebuilt(tmp_path, db, out["job_id"], tmp_path / "no-lane-files")
    assert how == "from_record", how
    assert got["job"]["revise"] == queued["revise"]  # every unit, by file id, as the broker routed it
    assert got["job"]["request_text"] == text and got["job"]["document_class"] == queued["document_class"]


def test_a_discovery_response_set_revision_is_rebuilt_equal_to_the_brokers_block(tmp_path: Path) -> None:
    """The kind the quick pass named: a three-document response delivery, revised in every document."""
    from test_drafting_revise_route import FIRST, REPLY, RESPONSE, _deliver_set
    from test_drafting_revise_route import THREADS as RESPONSE_THREADS
    from test_drafting_revise_route import _seat as response_seat
    from test_drafting_verbs import _envelope

    broker, db, queue, writer = response_seat(tmp_path, RESPONSE_THREADS.__getitem__)
    prior = _deliver_set(broker, writer, FIRST, [0, 1, 2])
    reply = _envelope(request_ref=REPLY, document_class=RESPONSE, request_text="Apply all new rules to them.")
    out = call(broker, "drafting_job_submit", envelope=reply)
    assert out["mode"] == "revise" and out["revise_of"] == prior
    queued = json.loads((queue / f"{out['job_id']}.json").read_text())
    (queue / f"{out['job_id']}.json").unlink()
    seat = LocalSeat(db, _index_of(tmp_path, RESPONSE_THREADS), tmp_path / "no-lane-files")
    door = readiness_rebuild.RebuiltEnvelope(seat, out["job_id"], {"job": out["job_id"]}, "", revise=False,
                                             scratch=tmp_path / "scratch")  # fmt: skip
    got = door("envelope", {"job": out["job_id"]})
    assert door.rebuilt == "from_record" and got["job"]["revise"] == queued["revise"]
    assert len(got["job"]["revise"]["units"]) == 3


def test_the_exhibits_ride_with_the_sets_where_the_workspace_takes_them_and_are_refused_where_it_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _taken(tmp_path, monkeypatch)  # the seat's lane files: the workspace takes the set's revisions
    broker, db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    prior = _with_exhibits(broker, writer)
    out = call(broker, "drafting_job_submit", envelope=_sets(*REPLIES[0]))
    assert out["accepted"] and out["revise_of"] == prior
    queued = json.loads((queue / f"{out['job_id']}.json").read_text())
    (queue / f"{out['job_id']}.json").unlink()
    monkeypatch.delenv("SMD_LANE_PROOFS_DIR")  # the replay reads the seat's files, never this process's switch
    got, how = _rebuilt(tmp_path / "a", db, out["job_id"], tmp_path / "lane-proofs")
    assert how == "from_record" and got["job"]["revise"] == queued["revise"]
    assert [f["role"] for f in got["job"]["revise"]["files"]] == ["exhibit", "exhibit_index"]
    # the same request on a seat whose lane files do not give the class to the workspace: the broker's refusal
    refused, code = _rebuilt(tmp_path / "b", db, out["job_id"], tmp_path / "no-lane-files")
    assert refused == {"ok": False, "error": "revise_refused:prior_exhibits_by_smd"} and code == refused["error"]


def test_a_request_the_index_holds_no_thread_for_is_the_routes_could_not_tell(tmp_path: Path) -> None:
    broker, db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _delivered(broker, writer, ASKED)
    out = call(broker, "drafting_job_submit", envelope=_sets(*REPLIES[1]))
    (queue / f"{out['job_id']}.json").unlink()
    seat = LocalSeat(db, tmp_path / "no-index.db", tmp_path / "no-lane-files")
    door = readiness_rebuild.RebuiltEnvelope(seat, out["job_id"], {"job": out["job_id"]}, "", revise=False,
                                             scratch=tmp_path / "scratch")  # fmt: skip
    got = door("envelope", {"job": out["job_id"]})
    assert got["ok"] is False and str(got["error"]).startswith("revise_refused:")  # never routed as no thread


def test_the_snapshot_holds_only_what_stood_when_the_revision_was_submitted(tmp_path: Path) -> None:
    broker, db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    prior = _delivered(broker, writer, ASKED)
    out = call(broker, "drafting_job_submit", envelope=_sets(*REPLIES[0]))
    later = _delivered(broker, writer, OTHER)  # a delivery after the revision was asked: never in its route
    snap = LocalSeat(db, _index(tmp_path), tmp_path / "x").op_revise_snapshot(out["job_id"], REPLIES[0][0])
    assert {r["id"] for r in snap["rows"]} == {prior} and later not in json.dumps(snap["proofs"])
    assert snap["threads"][REPLIES[0][0]] == THREADS[REPLIES[0][0]]


@pytest.mark.parametrize("kept_old", [0, 1, 99])
def test_a_record_that_changed_names_part_way_gives_the_same_snapshot(tmp_path: Path, kept_old: int) -> None:
    """The Record's entries under today's names, but for the first ``kept_old``, put back under the older: the revision,
    the delivery it revises and their order are read the same. FALSIFIER: read today's name only, and the delivered
    set is not in the revision's route."""
    from workspace_broker.work_kinds import both_actions

    broker, db, _queue, writer = _seat(tmp_path, THREADS.__getitem__)
    prior = _delivered(broker, writer, ASKED)
    out = call(broker, "drafting_job_submit", envelope=_sets(*REPLIES[0]))
    _delivered(broker, writer, OTHER)
    seat, ask = LocalSeat(db, _index(tmp_path), tmp_path / "x"), (out["job_id"], REPLIES[0][0])
    before, copy = seat.op_revise_snapshot(*ask), tmp_path / "renamed.db"
    with sqlite3.connect(db) as conn, sqlite3.connect(copy) as new:
        conn.backup(new)
        for (name,) in new.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall():
            new.execute(f'DROP TRIGGER "{name}"')
        rows = new.execute("SELECT rowid, action_type FROM audit_log ORDER BY rowid").fetchall()
        renamed = [(both_actions(a)[0], r) for r, a in rows[:kept_old] if both_actions(a)[0] != a]
        new.executemany("UPDATE audit_log SET action_type = ? WHERE rowid = ?", renamed)
    assert bool(renamed) == bool(kept_old)
    after = LocalSeat(str(copy), tmp_path / "requests.db", tmp_path / "x")
    after.layout["REQUESTS_DB"] = seat.layout["REQUESTS_DB"]
    got = after.op_revise_snapshot(*ask)
    assert got == before and [(r["id"], r["state"]) for r in got["rows"]] == [(prior, "delivered")]
    assert after.op_drafting_record(job=out["job_id"]) == seat.op_drafting_record(job=out["job_id"])


def test_only_the_in_memory_snapshot_is_ever_written(tmp_path: Path) -> None:
    """The rebuild's one write (its in-memory ledger) refuses any file-backed db, and any table not its own."""
    from workrunner_adapters import readiness_revise_set as rs

    on_disk = sqlite3.connect(tmp_path / "audit.db")
    with pytest.raises(RuntimeError, match="in-memory"):
        rs._insert(on_disk, "audit_log", [{"id": "x"}])
    with pytest.raises(KeyError):
        rs._insert(sqlite3.connect(rs.MEMORY), "smd_owed", [{"id": "x"}])
    db = rs.ledger_of({"rows": [], "proofs": []})
    assert db._connect().execute("PRAGMA database_list").fetchone()[2] == ""
