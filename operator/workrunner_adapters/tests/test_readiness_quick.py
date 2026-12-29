"""The readiness sweep's quick pass (readiness_quick.py) on invented requests: one replay per kind, the newest
replayable one; several kinds at once, each in its own process, the report rewritten as each kind ends; and a
kind whose child crashes recorded as crashed while the others finish."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import readiness_quick as quick
from workrunner_adapters import readiness_sweep, seat_job
from workrunner_adapters.readiness_finder import Saved
from workrunner_adapters.seat_kept import REQUEST_WORD_READS
from workrunner_adapters.tests.test_readiness_sweep import CHRON, FIRM, KEPT, UPDATE, WorkspaceSeat, _where, stand_in  # noqa: F401 - the fixture this file's tests ask for by name


def test_the_quick_pass_orders_seat_ledger_rows_first_then_the_newest() -> None:
    requests = [
        Saved("01JA", "memo", "workspace_home", False, 100.0),
        Saved("01JB", "memo", "workspace_home", True, 200.0),  # the newest saved one
        Saved("01JC", "memo", "seat_ledger", False, 0.0, lane="drafting"),
        Saved("01JD", "chronology", "seat_ledger", False, 0.0, lane="medchron"),  # its envelope is never rebuilt
        Saved("01JE", "depo_outline", "seat_ledger", False, 0.0, lane="drafting"),
        Saved("01JF", "depo_outline", "seat_ledger", False, 0.0, lane="drafting"),
    ]
    # the seat's own row first, laid out again through the seat; then the newest (hand work never outranks it)
    assert [s.job_id for s in quick.quick_pick(requests, "memo")] == ["01JC", "01JB", "01JA"]
    assert quick.quick_pick(requests, "chronology") == []
    assert [s.job_id for s in quick.quick_pick(requests, "depo_outline")] == ["01JF", "01JE"]


LIST, WATCH = seat_job.LITIGATION, seat_job.NEGOTIATION
KINDS = [LIST, UPDATE, CHRON, WATCH]


def test_kinds_run_n_at_once_the_report_is_rewritten_as_each_ends_and_a_crash_stops_none(
    tmp_path: Path, monkeypatch: Any
) -> None:
    times = tmp_path / "times"
    times.mkdir()
    out = tmp_path / "out"

    def fake_kind(kind: str, head: dict[str, Any], picks: list[Saved], *_rest: Any) -> dict[str, Any]:
        began = time.monotonic()
        seen = json.loads((out / "readiness.json").read_text(encoding="utf-8"))["kinds"]
        done = sorted(k for k, v in seen.items() if v["verdict"] not in ("in_progress",))
        time.sleep(0.6)
        (times / kind).write_text(json.dumps({"began": began, "ended": time.monotonic(), "saw_done": done}))
        if kind == UPDATE:
            raise KeyError("a defect in one kind")
        return {**head, **quick.EMPTY, "verdict": "reached_filing", "picked": [s.job_id for s in picks]}

    monkeypatch.setattr(quick, "quick_kind", fake_kind)
    report = quick.run_quick(_where(tmp_path), WorkspaceSeat(), out, kinds=KINDS, parallel=2, timeout_s=60.0)

    kinds = report["kinds"]
    assert kinds[UPDATE]["verdict"] == "crashed"
    assert [k.split(" at ")[0] for k in kinds[UPDATE]["crashed_by"]] == ["KeyError"]  # class, no words
    assert [kinds[k]["verdict"] for k in (LIST, CHRON, WATCH)] == ["reached_filing"] * 3
    assert report["mode"] == "quick" and report["complete"] is True

    spans = {k: json.loads((times / k).read_text()) for k in KINDS}
    # The most running at any one instant (at each start, those begun and not yet ended): a pairwise count
    # would call A-B and B-C three at once though A had ended before C began.
    most = max(sum(1 for o in spans.values() if o["began"] <= s["began"] < o["ended"]) for s in spans.values())
    assert most == 2, spans  # two at once, never more
    later = sorted(spans, key=lambda k: spans[k]["began"])[2:]
    assert all(spans[k]["saw_done"] for k in later), spans  # a slot opens only after a kind's result is written

    written = json.loads((out / "readiness.json").read_text(encoding="utf-8"))
    assert written["kinds"].keys() == set(KINDS) and written["complete"] is True
    assert kinds[CHRON]["picked"][0] == KEPT  # the job the seat still queues, first


@pytest.mark.usefixtures("stand_in")
def test_a_quick_pass_replays_through_the_real_replay_from_a_snapshot(tmp_path: Path) -> None:
    from workrunner_adapters.readiness_snapshot import SnapConfig

    class OnlyKept(WorkspaceSeat):
        """The seat keeps one queued chronology and its ledgers hold no other."""

        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            got = super().__call__(op, args)
            return {**got, "jobs": [j for j in got["jobs"] if j["job"] == KEPT]} if op.endswith("_jobs") else got

    snaps = SnapConfig(tmp_path / "snapshots", 300.0)
    report = quick.run_quick(_where(tmp_path), OnlyKept(), tmp_path / "out", kinds=[CHRON, LIST],
                             timeout_s=300.0, snaps=snaps)  # fmt: skip
    chron = report["kinds"][CHRON]
    assert chron["counts"]["replayed"] == 1 and chron["replays"][0]["snapshot"]["state"] == "built", chron
    # every seat read came from the snapshot but the fresh reads of the request's words (seat_kept REQUEST_WORD_READS)
    assert chron["replays"][0]["seat_ops"].keys() <= REQUEST_WORD_READS
    assert report["kinds"][LIST]["verdict"] == "never_requested"
    assert "gates" in chron and len([p for p in snaps.root.iterdir() if p.name != "pulls"]) == 1


#: Two litigation lists only the seat's ledger holds: the newer has no ledger record (nothing kept), the older one does.
NEWER, OLDER = "01JZNEWERNEWERNEWERNEWERNE", "01JAOLDEROLDEROLDEROLDEROL"


class LedgerOnlySeat(WorkspaceSeat):
    """A seat that keeps no envelope of either list: each is rebuilt from its ledger row, or not."""

    def __init__(self, recorded: tuple[str, ...], repo: Path | None = None) -> None:
        super().__init__()
        self.recorded, self.repo, self.slug = recorded, repo, FIRM

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "kept_jobs":
            return {"ok": True, "jobs": []}
        if op == "ledger_jobs":
            return {"ok": True, "jobs": [{"tag": "litigation_tasks", "job": j, "state": "delivered",
                                          "document_class": "", "revise": False} for j in (NEWER, OLDER)]}  # fmt: skip
        if op == "ledger_row":
            if args.get("job") not in self.recorded:
                return {"ok": False, "error": "no_row"}
            return {"ok": True, "job_id": args["job"], "trigger": "scheduled", "requester": "a@firm.example",
                    "request_ref": "scheduled:2026-12-01", "scope_json": '{"all": true}', "report": None,
                    "file_to_matter_id": "11111111-2222-3333-4444-555555555555", "folder_name": "Status Lists",
                    "reassign_json": None, "asked_json": "{}", "state": "delivered"}  # fmt: skip
        if op == "litigation_inputs":
            return {"ok": False, "error": "the seat's read refused (invented)"}
        return super().__call__(op, args)


def test_an_unrecoverable_first_candidate_is_skipped_and_the_next_is_tested(tmp_path: Path) -> None:
    where = _where(tmp_path)
    (where.repo / "operator" / "customers" / FIRM / "customer.yaml").write_text(
        "self_initiation:\n  document_library:\n    operator_matter:\n      number: LIB-0001\n"
    )
    report = quick.run_quick(where, LedgerOnlySeat((OLDER,), where.repo), tmp_path / "out", kinds=[LIST],
                             timeout_s=300.0)  # fmt: skip
    listed = report["kinds"][LIST]
    sel = listed["selection"]
    assert sel["candidates"] == 2 and sel["picked"] == OLDER, sel
    assert sel["skipped"] == {"envelope_no_record": 1}  # the newer one, by the replay's own rebuild code, unlaid
    assert [t["job"] for t in sel["tried"]] == [OLDER] and listed["counts"]["replayed"] == 1
    assert listed["verdict"] != "untested" and not str(sel["tried"][0]["code"] or "").startswith("envelope_")


def test_with_every_candidate_unrecoverable_the_kind_is_untested_with_its_counts(tmp_path: Path) -> None:
    report = quick.run_quick(_where(tmp_path), LedgerOnlySeat(()), tmp_path / "out", kinds=[LIST], timeout_s=60.0)
    listed = report["kinds"][LIST]
    assert listed["verdict"] == "untested" and listed["counts"] == {}
    assert listed["selection"] == {"picked": None, "candidates": 2, "tried": [], "skipped": {"envelope_no_record": 2}}
    assert "gates" in listed


def test_a_replay_that_ends_on_its_inputs_goes_on_to_the_next_candidate(tmp_path: Path, monkeypatch: Any) -> None:
    """A candidate the cheap check passes whose replay still ends on its inputs: the next is replayed."""
    from workrunner_adapters import readiness_pick

    monkeypatch.setattr(readiness_pick, "rebuildable", lambda s, seat: "")
    ends = {NEWER: {"outcome": "not_replayable", "code": "snapshot_seat_unreachable"},
            OLDER: {"outcome": "stopped", "code": "help_draft_failed"}}  # fmt: skip

    def fake_try(kind: str, n: int, s: Saved, *_rest: Any) -> dict[str, Any]:
        row = {"job": s.job_id, "source": s.source, **ends[s.job_id]}
        return {**quick.EMPTY, "counts": {"replayed": 1, row["outcome"]: 1}, "replays": [row],
                "by_source": {s.source: {"replayed": 1, row["outcome"]: 1}}}  # fmt: skip

    monkeypatch.setattr(quick, "_try", fake_try)
    report = quick.run_quick(_where(tmp_path), LedgerOnlySeat(()), tmp_path / "out", kinds=[LIST], timeout_s=60.0)
    sel = report["kinds"][LIST]["selection"]
    assert sel["picked"] == OLDER and sel["skipped"] == {"snapshot_seat_unreachable": 1}
    assert [t["job"] for t in sel["tried"]] == [NEWER, OLDER]
    assert report["kinds"][LIST]["verdict"] == "stopped"


def test_a_kind_whose_only_replay_is_a_rehearsal_reads_rehearsal_only_never_passed_never_never_requested(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """The quick run read never_requested for kinds that each had a replay (one reached filing) and seat-ledger
    requests: the replay's source was outside the tiers the verdict read. A rehearsal-only kind now reads its own
    verdict, counted apart from the firm's requests: never reached_filing, never a pass, never never_requested."""
    from workrunner_adapters import readiness_pick

    monkeypatch.setattr(readiness_pick, "rebuildable", lambda s, seat: "")

    def fake_try(kind: str, n: int, s: Saved, *_rest: Any) -> dict[str, Any]:
        row = {"job": s.job_id, "source": "rehearsal", "outcome": "reached_filing"}
        return {**quick.EMPTY, "counts": {"replayed": 1, "reached_filing": 1}, "replays": [row],
                "by_source": {"rehearsal": {"replayed": 1, "reached_filing": 1}}}  # fmt: skip

    monkeypatch.setattr(quick, "_try", fake_try)
    report = quick.run_quick(_where(tmp_path), LedgerOnlySeat(()), tmp_path / "out", kinds=[LIST], timeout_s=60.0)
    listed = report["kinds"][LIST]
    assert listed["requests_found"] == {"seat_ledger": 2} and listed["verdict"] == "rehearsal_only:reached_filing"
    assert not readiness_sweep.passed(report)  # an SMD rehearsal never passes a kind


def test_a_kind_with_requests_and_no_replay_is_untested_never_never_requested() -> None:
    from workrunner_adapters import readiness_sweep as sweep

    loaded = {"state": "loaded"}
    assert sweep.verdict(loaded, {}, seat_read=True, found=30) == "untested"
    assert sweep.verdict(loaded, {}, seat_read=True, found=0) == "never_requested"
    assert sweep.verdict(loaded, {"seat_ledger": {"replayed": 1, "reached_filing": 1}}, True, 30) == "reached_filing"


def test_a_rehearsal_only_kind_reads_its_own_verdict_and_a_firm_replay_beside_it_wins() -> None:
    from workrunner_adapters import readiness_sweep as sweep

    loaded = {"state": "loaded"}
    only = {"rehearsal": {"replayed": 1, "reached_filing": 1}}
    assert sweep.verdict(loaded, only, True, 3) == "rehearsal_only:reached_filing"
    both = {**only, "seat_ledger": {"replayed": 1, "stopped": 1}}
    assert sweep.verdict(loaded, both, True, 3) == "stopped"  # the firm's replay decides


class ChronologyLedgerSeat(LedgerOnlySeat):
    """A seat whose ledgers hold only chronologies: rows no builder rebuilds (their clients are kept nowhere)."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "ledger_jobs":
            return {"ok": True, "jobs": [{"tag": "medchron_tasks", "job": "01JCHRONOLOGYCHRONOLOGYCHR", "state": "delivered",
                                          "document_class": "", "revise": False}]}  # fmt: skip
        return super().__call__(op, args)


def test_a_kind_with_no_candidate_says_why_never_a_bare_untested(tmp_path: Path) -> None:
    report = quick.run_quick(_where(tmp_path), ChronologyLedgerSeat(()), tmp_path / "out",
                             kinds=[CHRON, WATCH], timeout_s=60.0)  # fmt: skip
    for kind, entry in report["kinds"].items():
        sel = entry.get("selection") or {}
        if entry.get("requests_found"):
            assert sel["why"] == "rows_not_rebuildable", (kind, sel)
            assert sel["skipped"] == {"envelope_not_rebuilt:medchron": 1}
    chron = report["kinds"]["medical_chronology"]
    assert chron["requests_found"] == {"seat_ledger": 1} and chron["selection"]["why"] == "rows_not_rebuildable"
    watch = report["kinds"][WATCH]
    assert watch["verdict"] == "never_requested" and watch["selection"]["why"] == "no_requests_found"
