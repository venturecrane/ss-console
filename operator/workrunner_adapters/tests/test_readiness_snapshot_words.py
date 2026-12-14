"""A snapshot build keeps no request's words (readiness_snapshot ``Door``), on invented requests.

WHY (2026-12-14, review of #4637): a sweep with snapshots records every seat read the replay makes. The rebuilt
envelope reads the request's words from the seat's request index (``request_text``) or, once the index has let
them go after 7 days, from the request email itself (``request_mail``). Recorded, those words were kept on the
workspace in the snapshot's calls file, past the index's own 7 days. Now neither read is ever recorded: each
replay reads the words fresh, and they stay in its memory.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import readiness_snapshot as snapshot
from workrunner_adapters import readiness_sweep, seat_job
from workrunner_adapters.readiness_finder import Saved
from workrunner_adapters.tests.test_readiness_sweep import WorkspaceSeat

SENTINEL = "ZQXJ-SENTINEL-INVENTED-WORDS-7731"
DEMAND = "01JDEMANDSNAPSHOTINVENTED0"
RECORDS = "01JRECORDSSNAPSHOTINVENTED"
MATTER = "11111111-2222-3333-4444-555555555555"


class WordsSeat(WorkspaceSeat):
    """A seat whose ledger keeps a delivered demand and records request, and whose words are in the request index
    (``source`` "index") or only in the request email (``source`` "mail")."""

    def __init__(self, source: str, log: Path) -> None:
        super().__init__()
        self.source, self.log = source, log

    def reads(self) -> list[str]:
        """Each op the seat answered, the build's forked child's included."""
        return self.log.read_text(encoding="utf-8").split() if self.log.is_file() else []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        with self.log.open("a", encoding="utf-8") as f:
            f.write(op + "\n")
        if op.endswith("envelope"):  # every lane's queue and the job dir's copy: a delivered job's are gone
            return {"ok": False, "error": "not_queued"}
        if op == "ledger_row":
            job = DEMAND if args.get("table") == "demand_jobs" else RECORDS
            return {"ok": True, "job_id": job, "matter_id": MATTER, "matter_number": "24-0001",
                    "file_to_matter_id": None, "requester": "a@firm.example", "request_ref": "<req@firm.example>",
                    "message_ref": "AAMkAGI2invented", "trigger": "request", "ack": "turn", "state": "delivered"}  # fmt: skip
        words = {"ok": True, "text": f"please send it {SENTINEL}", "subject": f"Request {SENTINEL}"}
        if op == "request_text":
            return words if self.source == "index" else {"ok": False, "error": "no_request"}
        if op == "request_mail":
            return words if self.source == "mail" else {"ok": False, "error": "request_not_found"}
        return super().__call__(op, args)


def _on_disk(root: Path) -> list[str]:
    """Every file under ``root`` that holds the sentinel, by its path."""
    return sorted(str(p) for p in root.rglob("*") if p.is_file() and SENTINEL.encode() in p.read_bytes())


@pytest.mark.parametrize("source", ["index", "mail"])
@pytest.mark.parametrize(("job", "kind", "lane"), [(DEMAND, seat_job.DEMAND, "demand"),
                                                    (RECORDS, seat_job.RECORDS, "records")])  # fmt: skip
def test_a_snapshot_build_that_rebuilds_an_envelope_keeps_no_request_words(
    tmp_path: Path, source: str, job: str, kind: str, lane: str
) -> None:
    cfg = snapshot.SnapConfig(tmp_path / "snapshots", 300.0)
    seat = WordsSeat(source, tmp_path / "seat-calls.log")
    s = Saved(job, kind, "seat_ledger", False, 0.0, lane=lane)
    got = snapshot.replayed(readiness_sweep.replay_one, s, tmp_path / "out" / "01", seat, 300.0,
                            tmp_path / "no-lane-data", cfg)  # fmt: skip
    assert got.get("envelope") == "from_record", got
    assert got["snapshot"]["state"] == "built", got
    assert _on_disk(cfg.root) == []  # neither the calls file nor any kept file holds the words
    # The build read the words, and the replay served from the snapshot read them again from the seat.
    assert seat.reads().count("request_mail" if source == "mail" else "request_text") == 2
    assert got["seat_ops"].keys() <= {"request_text", "request_mail"}  # every other read was served
