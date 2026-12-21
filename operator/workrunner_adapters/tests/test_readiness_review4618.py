"""Review of #4618, on invented jobs: snapshots never stale, a set rebuild at its submit's state, no leaked folders.

* A snapshot's key carries the version of the code that answers its reads and lays out its pulls, and one older
  than its maximum age is rebuilt; a library a replay was served from a snapshot says ``snapshot``, not ``today``.
* A set revision's rebuild sees each prior job as it stood when the revision was submitted: a job created before
  it but delivered after it is not delivered there. What has no history (the lane files, the request index's
  threads) is marked as read now on the row.
* A rebuild made with no scratch (the quick pass's cheap check) leaves no temporary folder behind.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import readiness_finder, readiness_rebuild, readiness_replay
from workrunner_adapters import readiness_snapshot as snapshot
from workrunner_adapters.tests.test_readiness_revise_set import LocalSeat, _index
from workrunner_adapters.tests.test_readiness_snapshot import MEMO_REQUEST, CountingSeat, _replay
from workrunner_adapters.tests import voice_fake

BROKER_TESTS = Path(__file__).resolve().parents[2] / "workspace_broker" / "tests"
sys.path.insert(0, str(BROKER_TESTS))

from test_drafting_route_propounded import ASKED, OTHER, REPLIES, THREADS, _delivered, _record  # noqa: E402 - imported after the broker tests folder is on the path
from test_drafting_route_workspace import _seat, _sets  # noqa: E402 - imported after the broker tests folder is on the path
from test_drafting_verbs import call  # noqa: E402 - imported after the broker tests folder is on the path


# -- 1. snapshots never stale -----------------------------------------------------------------------------


def test_a_change_to_the_code_that_answers_reads_is_a_new_key(monkeypatch: pytest.MonkeyPatch) -> None:
    before = snapshot.key_of(MEMO_REQUEST)
    monkeypatch.setattr(snapshot, "code_version", lambda *_a: "another-version")
    assert snapshot.key_of(MEMO_REQUEST) != before


def test_the_code_version_moves_with_any_file_it_names(tmp_path: Path) -> None:
    (tmp_path / "seat_calls.py").write_text("x = 1\n")
    (tmp_path / "unrelated.py").write_text("y = 1\n")
    one = snapshot.code_version(tmp_path)
    (tmp_path / "unrelated.py").write_text("y = 2\n")
    assert snapshot.code_version(tmp_path) == one  # a file it does not name
    (tmp_path / "seat_calls.py").write_text("x = 2\n")
    assert snapshot.code_version(tmp_path) != one


def test_a_snapshot_older_than_its_maximum_age_is_rebuilt(tmp_path: Path) -> None:
    cfg = snapshot.SnapConfig(tmp_path / "snapshots", 300.0)
    log = tmp_path / "seat-calls.log"
    first = _replay(MEMO_REQUEST, tmp_path / "out" / "01", CountingSeat(log), cfg)
    assert first["snapshot"]["state"] == "built"
    manifest = cfg.root / snapshot.key_of(MEMO_REQUEST) / "manifest.json"
    kept = json.loads(manifest.read_text())
    assert _replay(MEMO_REQUEST, tmp_path / "out" / "02", CountingSeat(log), cfg)["snapshot"]["state"] == "kept"
    manifest.write_text(json.dumps({**kept, "built_at": int(time.time() - 25 * 3600)}))  # older than a day
    again = _replay(MEMO_REQUEST, tmp_path / "out" / "03", CountingSeat(log), cfg)
    assert again["snapshot"]["state"] == "built"
    short = replace(cfg, max_age_s=1.0)
    manifest = cfg.root / snapshot.key_of(MEMO_REQUEST) / "manifest.json"
    manifest.write_text(json.dumps({**json.loads(manifest.read_text()), "built_at": int(time.time() - 5)}))
    assert not snapshot.ready(manifest.parent, short.max_age_s) and snapshot.ready(manifest.parent, 60.0)


def test_a_library_served_from_a_snapshot_says_so(tmp_path: Path) -> None:
    from workrunner_adapters.tests.test_readiness_field import FAKE, _rehearse

    (tmp_path / "fake.py").write_text(FAKE)
    home = tmp_path / "work" / "fake-firm" / "set-rerun"
    _rehearse(tmp_path, home)
    (tmp_path / "fake.py").unlink()
    for folder in ("base", "no-examples"):
        shutil.rmtree(home / folder, ignore_errors=True)  # a home that kept no base

    class Served:
        mode = "serve"

        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "library":
                (Path(args["base_dir"]) / "base.docx").write_bytes(b"PK base")
                return {"ok": True, "base": 1, "examples": 0}
            if op == "rules":
                Path(args["dest"]).write_text("", encoding="utf-8")
                return {"ok": True}
            if op == "voice":  # a snapshot made by today's code holds its voice read too
                return voice_fake.answer(args)
            return {"ok": False, "error": "snapshot_miss"}

    (row,) = readiness_finder.rows_of(home / "state" / "state.db")
    line = readiness_replay.replay_runner(home / "state" / "state.db", row.id, tmp_path / "replay", timeout_s=60,
                                          seat=Served(), lane_data=tmp_path / "none")  # fmt: skip
    assert line["library"] == "snapshot"  # the snapshot's copy of the library, never called today's


# -- 2. a set revision rebuilt at its submit's state -------------------------------------------------------


def test_a_job_created_before_the_revision_but_delivered_after_it_is_not_delivered_there(tmp_path: Path) -> None:
    broker, db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    prior = _delivered(broker, writer, ASKED)
    other = call(broker, "drafting_job_submit", envelope=_sets(OTHER))["job_id"]  # created before the revision
    call(broker, "drafting_job_record", pid=1, uid=0, job_id=other, state="running", fields={})
    out = call(broker, "drafting_job_submit", envelope=_sets(*REPLIES[0]))
    assert out["revise_of"] == prior
    queued = json.loads((queue / f"{out['job_id']}.json").read_text())
    (queue / f"{out['job_id']}.json").unlink()
    _record(broker, writer, other)  # delivered only after the revision was asked
    seat = LocalSeat(db, _index(tmp_path), tmp_path / "no-lane-files")
    snap = seat.op_revise_snapshot(out["job_id"], REPLIES[0][0])
    rows = {r["id"]: r for r in snap["rows"]}
    assert rows[prior]["state"] == "delivered" and rows[other]["state"] != "delivered"
    assert rows[other]["delivery_json"] is None  # its later delivery is not what stood at the revision
    door = readiness_rebuild.RebuiltEnvelope(seat, out["job_id"], {"job": out["job_id"]}, "", revise=False,
                                             scratch=tmp_path / "scratch")  # fmt: skip
    got = door("envelope", {"job": out["job_id"]})
    assert got["job"]["revise"] == queued["revise"]  # the broker's block, from the state at its submit
    assert door.as_of == {"lanes_as_of": "now", "threads_as_of": "now"}  # what has no history is marked


# -- 3. no leaked temporary folders -------------------------------------------------------------------------


def test_a_rebuild_with_no_scratch_leaves_no_temporary_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    temp = tmp_path / "tmp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    broker, db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _delivered(broker, writer, ASKED)
    out = call(broker, "drafting_job_submit", envelope=_sets(*REPLIES[1]))
    (queue / f"{out['job_id']}.json").unlink()
    seat = LocalSeat(db, _index(tmp_path), tmp_path / "no-lane-files")
    door = readiness_rebuild.RebuiltEnvelope(seat, out["job_id"], {"job": out["job_id"]}, "", revise=False)
    assert door("envelope", {"job": out["job_id"]})["ok"] and door.rebuilt == "from_record"
    assert list(temp.iterdir()) == []  # made and removed around the one call
