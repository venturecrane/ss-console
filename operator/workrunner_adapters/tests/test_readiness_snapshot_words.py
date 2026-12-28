"""A snapshot build keeps no request's words on disk (readiness_snapshot ``Door``), on invented requests.

WHY (2026-12-14, review of #4637): a sweep with snapshots records every seat read the replay makes. The rebuilt
envelope reads the request's words from the seat's request index (``request_text``) or, once the index has let
them go after 7 days, from the request email itself (``request_mail``). Recorded, those words were kept on the
workspace in the snapshot's calls file, past the index's own 7 days. The rule since: the readiness check keeps
no request words on disk at all, whatever the seat keeps. Every read whose answer carries them (seat_kept
``REQUEST_WORD_READS``: those two, every envelope and the job dir's kept copy, the drafting ledger's own copy, a
set revision's ledger rows) is read fresh by each replay and never recorded or served. Each test plants a
sentinel in the words and greps the whole snapshots folder for it.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import readiness_rebuild, readiness_sweep, seat_job
from workrunner_adapters import readiness_snapshot as snapshot
from workrunner_adapters.dry_sitting import ENVELOPE_OPS
from workrunner_adapters.readiness_finder import Saved
from workrunner_adapters.seat_kept import REQUEST_WORD_READS
from workrunner_adapters.tests.test_readiness_sweep import CHRON, FIRM, KEPT, WorkspaceSeat, stand_in  # noqa: F401 - the fixture this file's tests ask for by name

SENTINEL = "ZQXJ-SENTINEL-INVENTED-WORDS-7731"
LIST = "01JLISTSNAPSHOTINVENTED000"
BRIEF = "01JBRIEFSNAPSHOTINVENTED00"
MATTER = "11111111-2222-3333-4444-555555555555"


class WordsSeat(WorkspaceSeat):
    """A seat whose ledger keeps a delivered litigation list and mediation brief. A list's words are in the request index (``source`` "index") or only in the request email ("mail"); a
    drafting row keeps its own copy (``request_words``)."""

    def __init__(self, source: str, log: Path) -> None:
        super().__init__()
        self.source, self.log = source, log
        self.repo, self.slug = log.parent / "repo", FIRM
        firm = self.repo / "operator" / "customers" / FIRM
        firm.mkdir(parents=True)
        (firm / "customer.yaml").write_text(
            "self_initiation:\n  document_library:\n    operator_matter:\n      number: LIB-0001\n"
        )

    def reads(self) -> list[str]:
        """Each op the seat answered, the build's forked child's included."""
        return self.log.read_text(encoding="utf-8").split() if self.log.is_file() else []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        with self.log.open("a", encoding="utf-8") as f:
            f.write(op + "\n")
        if op.endswith("envelope") and args.get("job") != KEPT:  # a delivered job's queue and kept copy are gone
            return {"ok": False, "error": "not_queued"}
        if op == "ledger_row":
            return {"ok": True, "job_id": LIST, "trigger": "request", "requester": "a@firm.example",
                    "request_ref": "<req@firm.example>", "scope_json": '{"all": true}', "report": None,
                    "file_to_matter_id": MATTER, "folder_name": "Status Lists", "reassign_json": None, "asked_json": "{}",
                    "state": "delivered"}  # fmt: skip
        if op == "drafting_record" and args.get("job") == BRIEF:
            return {"ok": True, "job_id": BRIEF, "matter_id": "m-7", "matter_number": "M-7",
                    "document_class": "mediation_brief", "requester": "a@firm.example", "request_ref": "<b@mail>",
                    "file_to_matter_id": None, "state": "delivered", "request_words": f"draft it {SENTINEL}",
                    "revise_of": ""}  # fmt: skip
        words = {"ok": True, "text": f"please send it {SENTINEL}", "subject": f"Request {SENTINEL}"}
        if op == "request_text":
            return words if self.source == "index" else {"ok": False, "error": "no_request"}
        if op == "request_mail":
            return words if self.source == "mail" else {"ok": False, "error": "request_not_found"}
        return super().__call__(op, args)


def _on_disk(root: Path, needle: str = SENTINEL) -> list[str]:
    """Every file under ``root`` that holds ``needle``, by its path."""
    return sorted(str(p) for p in root.rglob("*") if p.is_file() and needle.encode() in p.read_bytes())


def _replayed(tmp_path: Path, seat: Any, s: Saved) -> tuple[dict[str, Any], snapshot.SnapConfig]:
    cfg = snapshot.SnapConfig(tmp_path / "snapshots", 300.0)
    got = snapshot.replayed(readiness_sweep.replay_one, s, tmp_path / "out" / "01", seat, 300.0,
                            tmp_path / "no-lane-data", cfg)  # fmt: skip
    assert got["snapshot"]["state"] == "built", got
    return got, cfg


@pytest.mark.parametrize("source", ["index", "mail"])
def test_a_snapshot_build_that_rebuilds_an_envelope_keeps_no_request_words(tmp_path: Path, source: str) -> None:
    seat = WordsSeat(source, tmp_path / "seat-calls.log")
    got, cfg = _replayed(tmp_path, seat, Saved(LIST, seat_job.LITIGATION, "seat_ledger", False, 0.0, lane="litigation"))
    assert got.get("envelope") == "from_record", got
    assert _on_disk(cfg.root) == []  # neither the calls file nor any kept file holds the words
    # The build read the words, and the replay served from the snapshot read them again from the seat.
    assert seat.reads().count("request_mail" if source == "mail" else "request_text") == 2
    assert got["seat_ops"].keys() <= REQUEST_WORD_READS  # every other read was served


def test_a_drafting_rows_own_copy_of_the_words_is_never_kept(tmp_path: Path) -> None:
    seat = WordsSeat("index", tmp_path / "seat-calls.log")
    got, cfg = _replayed(tmp_path, seat, Saved(BRIEF, "mediation_brief", "seat_ledger", False, 0.0, lane="drafting"))
    assert got.get("envelope") == "from_record", got
    assert _on_disk(cfg.root) == []
    assert seat.reads().count("drafting_record") == 2  # read by the build and again by the served replay


@pytest.mark.usefixtures("stand_in")
def test_a_queued_envelopes_words_are_never_kept(tmp_path: Path) -> None:
    """A job the seat still queues: its envelope (``request_text``) is read fresh, never recorded."""
    seat = WordsSeat("index", tmp_path / "seat-calls.log")
    got, cfg = _replayed(tmp_path, seat, Saved(KEPT, CHRON, "seat_envelope", False, 0.0))
    assert _on_disk(cfg.root, "please prepare it for our client") == [], got
    assert seat.reads().count("chron_envelope") == 2


@pytest.mark.parametrize("planted", ["revision", "prior"])
def test_a_set_revisions_ledger_rows_and_record_are_never_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, planted: str
) -> None:
    """A set revision submitted through the real broker, its queue file wiped as the seat does, its envelope
    rebuilt through a recording doorway. The revision's own words are on its drafting record (``planted``
    "revision"); the job it revises is among the revise snapshot's whole ledger rows ("prior"), its words with
    it. Neither reaches the snapshot."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "workspace_broker" / "tests"))
    import test_drafting_route_propounded as propounded
    from test_drafting_route_propounded import ASKED, REPLIES, THREADS, _delivered
    from test_drafting_route_workspace import _seat, _sets
    from test_drafting_verbs import call

    from workrunner_adapters.tests.test_readiness_revise_set import LocalSeat, _index

    if planted == "prior":
        monkeypatch.setattr(propounded, "_sets", lambda ref: _sets(ref, f"Draft special interrogatories {SENTINEL}"))
    broker, db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _delivered(broker, writer, ASKED)
    ref, text = REPLIES[0]
    out = call(
        broker, "drafting_job_submit", envelope=_sets(ref, f"{text} {SENTINEL}" if planted == "revision" else text)
    )
    assert out["accepted"] and out["mode"] == "revise", out
    (queue / f"{out['job_id']}.json").unlink()
    local = LocalSeat(db, _index(tmp_path), tmp_path / "no-lane-files")
    snap, root = tmp_path / "snap", tmp_path / "root"
    snap.mkdir()
    door = snapshot.Door(local, root, snap, "record")
    rebuilt = readiness_rebuild.RebuiltEnvelope(door, out["job_id"], {"job": out["job_id"]}, "", revise=False,
                                                scratch=root)  # fmt: skip
    got = rebuilt("envelope", {"job": out["job_id"]})
    assert rebuilt.rebuilt == "from_record" and got["job"]["revise"], rebuilt.rebuilt
    assert _on_disk(snap) == []
    calls = snap / snapshot.CALLS
    kept = [json.loads(line)["op"] for line in calls.read_text().splitlines()] if calls.is_file() else []
    assert not set(kept) & REQUEST_WORD_READS, kept  # the reads that carry words were passed, never recorded


def test_every_lanes_envelope_read_is_read_fresh() -> None:
    """A lane added later has its envelope read in the set too, or this fails."""
    assert ENVELOPE_OPS | {"kept_envelope", "drafting_record", "revise_snapshot"} <= REQUEST_WORD_READS
