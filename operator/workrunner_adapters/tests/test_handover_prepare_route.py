"""A firm job request's route on the workspace (handover_job ``to_monitor``): the matter is PREPARED once before the
monitor's task is left, a prepare not done in its sitting ends ``continue:prepare.<pages>.<summaries>``, a failed
one ends with its own code; and a chronology's delivery carries its page debit (``chronology_record``). The
prepare here is a stand-in with the fixed interface (design.md, prepare_matter API); the real one is exercised by
test_four_steps.py. Every value is invented."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import handover_job, handover_route, handover_staged
from workspace_broker import handover

OWED = "01JREQUEST0000000000000000"
MATTER = "m-0417"


class Seat:
    def __init__(self, *, pulled: bool = True) -> None:
        self.ops: list[str] = []
        self.pulled = pulled

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(op)
        if op == "handover_mail":
            return {"ok": True, "request": {"text": "Please draft the mediation brief."}, "thread": []}
        if op == "pull_matter":
            (Path(args["dest"]) / "f-1 Report.pdf").write_bytes(b"%PDF-1.4 invented")
            return {"ok": self.pulled}
        if op == "rules":
            Path(args["dest"]).write_text("1. The firm's caption.\n")
        return {"ok": True}


def _row(**kw: Any) -> dict[str, Any]:
    return {"id": OWED, "reason": "request", "matter_id": MATTER, "matter_number": "2026-0417",
            "document_class": "mediation_brief", "envelope": {"lane": "drafting"}, **kw}  # fmt: skip


@pytest.fixture
def prepare(monkeypatch):
    """The stand-in prepare_matter: each call answers the next scripted outcome and records its arguments."""
    calls: list[dict[str, Any]] = []
    script: list[dict[str, Any]] = []

    def run(row_home: Path, matter_dir: Path, seat: Any, row: dict[str, Any], cap_usd: float) -> dict[str, Any]:
        calls.append({"home": row_home, "matter": matter_dir, "cap": cap_usd})
        got = script.pop(0)
        if got["state"] == "ready":
            (row_home / "prepared").mkdir(parents=True, exist_ok=True)
            (row_home / "prepared" / "READY").write_text("")
        return got

    module = types.ModuleType("workrunner_adapters.prepare_matter")
    module.prepare = run  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "workrunner_adapters.prepare_matter", module)
    import workrunner_adapters

    monkeypatch.setattr(workrunner_adapters, "prepare_matter", module, raising=False)
    return calls, script


def test_the_task_is_left_only_once_the_matter_is_prepared(tmp_path, prepare) -> None:
    """FALSIFIER: return to_monitor before prepare and the worker is handed the raw matter."""
    calls, script = prepare
    script += [
        {"state": "continue", "marker": "prepare.40.0", "spent_usd": 1.0, "code": None},
        {"state": "continue", "marker": "prepare.80.2", "spent_usd": 1.0, "code": None},
        {"state": "ready", "marker": "", "spent_usd": 0.5, "code": None},
    ]
    home = tmp_path / OWED
    home.mkdir()
    seat = Seat()
    assert handover_job.to_monitor(seat, home, _row()) == "continue:prepare.40.0"
    assert handover_job.to_monitor(seat, home, _row()) == "continue:prepare.80.2"
    assert handover_job.to_monitor(seat, home, _row()) == "to_monitor"
    assert seat.ops.count("pull_matter") == 1  # laid out once; each sitting resumes the prepare
    assert [c["matter"] for c in calls] == [home / "inputs" / "matter"] * 3
    assert calls[0]["cap"] == 20.0  # the row's kind's cap; prepare keeps to half of it
    assert handover_job.to_monitor(seat, home, _row()) == "to_monitor" and len(calls) == 3  # READY: never again


def test_a_failed_prepare_ends_with_its_code(tmp_path, prepare) -> None:
    _calls, script = prepare
    script += [
        {"state": "failed", "marker": "", "spent_usd": 0, "code": "needs_smd:workrunner_no_client_key"},
        {"state": "failed", "marker": "", "spent_usd": 0, "code": "Not A Code!"},
        {"state": "continue", "marker": "pages 3", "spent_usd": 0, "code": None},
        {"state": "ready", "marker": "", "spent_usd": 0, "code": None},
    ]
    homes = [tmp_path / str(i) for i in range(4)]
    for h in homes:
        h.mkdir()
    ends = [handover_job.to_monitor(Seat(), h, _row()) for h in homes]
    assert ends == ["needs_smd:workrunner_no_client_key", "needs_smd:prepare_failed", "continue:prepare.0.0",
                    "to_monitor"]  # fmt: skip


def test_a_prepare_that_waited_keeps_its_wait_marker_so_the_claim_never_counts_it(tmp_path, prepare) -> None:
    """FALSIFIER: fold the wait markers into prepare.0.0 and a row a person holds reads to bin/ops-finisher-claim
    as a prepare that stopped moving, and is held workrunner_no_progress."""
    _calls, script = prepare
    marks = ["prepare.held", "prepare.unreachable.still_ours", "prepare.unreachable.Not A Code!"]
    script += [{"state": "continue", "marker": m, "spent_usd": 0, "code": None} for m in marks]
    homes = [tmp_path / str(i) for i in range(3)]
    for h in homes:
        h.mkdir()
    ends = [handover_job.to_monitor(Seat(), h, _row()) for h in homes]
    assert ends == ["continue:prepare.held", "continue:prepare.unreachable.still_ours", "continue:prepare.0.0"]


def test_a_row_with_no_matter_lays_out_its_request_and_is_prepared(tmp_path, prepare) -> None:
    """FALSIFIER: return before lay_out and prepare and the row has no request on disk and no READY: the run
    never leaves its task and the row loops."""
    calls, script = prepare
    script.append({"state": "ready", "marker": "", "spent_usd": 0.0, "code": None})
    home = tmp_path / OWED
    home.mkdir()
    seat = Seat()
    assert handover_job.to_monitor(seat, home, _row(matter_id="")) == "to_monitor"
    assert len(calls) == 1 and (home / "prepared" / "READY").exists()
    asked = home / "inputs" / "request" / handover_job.flow.REQUEST_FILES[0]
    assert "mediation brief" in asked.read_text() and "pull_matter" not in seat.ops
    assert (home / handover_job.NO_MATTER).exists()


def test_a_matter_not_laid_out_is_read_again_and_never_prepared_raw(tmp_path, prepare) -> None:
    calls, _script = prepare
    home = tmp_path / OWED
    home.mkdir()
    assert handover_job.to_monitor(Seat(pulled=False), home, _row()) == "continue:prepare.inputs"
    assert calls == []


def _prepared(home: Path, files: list[dict[str, Any]], manifest: list[dict[str, Any]]) -> None:
    (home / "prepared").mkdir(parents=True)
    handover_job.matter_records(home).mkdir(parents=True)
    index = {"matter": MATTER, "files": files, "pages_read": {}}
    (home / "prepared" / "index.json").write_text(json.dumps(index))
    (handover_job.matter_records(home) / "manifest.json").write_text(json.dumps({"files": manifest}))


def test_a_chronologys_record_is_its_covered_set_and_pages_read(tmp_path) -> None:
    """A file with every page read is covered; one still waiting on pages is not; an email is covered when its
    attachments are, its pages counted after each attachment's offset (chron_delivery.matter_rows)."""
    home = tmp_path / OWED
    files = [
        {"name": "f-1 Report.pdf", "file_id": "f-1", "read": [1, 2], "no_text": []},
        {"name": "f-2 Scan.pdf", "file_id": "f-2", "read": [1], "no_text": [2]},
        {"name": "a.pdf", "file_id": "e-3#1", "read": [1], "no_text": []},
        {"name": "b.pdf", "file_id": "e-3#2", "read": [1, 2], "no_text": []},
    ]
    manifest = [
        {"file": "f-1 Report.pdf", "file_id": "f-1", "page_count": 2},
        {"file": "f-2 Scan.pdf", "file_id": "f-2", "page_count": 2},
        {"file": "a.pdf", "file_id": "e-3#1", "page_count": 1, "parent_file_id": "e-3", "page_offset": 0},
        {"file": "b.pdf", "file_id": "e-3#2", "page_count": 2, "parent_file_id": "e-3", "page_offset": 1},
    ]
    _prepared(home, files, manifest)
    got = handover_job.chronology_record(home, _row(envelope={"lane": "medchron"}))
    assert got == {
        "chronology": {
            "covered": {"covered": ["e-3", "f-1"], "uncovered": ["f-2"], "pulled": 3},
            "read": [{"file_id": "e-3", "pages": [1, 2, 3]}, {"file_id": "f-1", "pages": [1, 2]}],
        }
    }
    assert handover_job.chronology_record(home, _row()) == {}  # not a chronology: no debit
    assert handover_job.chronology_record(tmp_path / "none", _row(envelope={"lane": "medchron"})) == (
        "chronology_unread"
    )


class LibrarySeat(Seat):
    def __init__(self) -> None:
        super().__init__()
        self.kinds: list[str] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "library":
            self.kinds.append(args["kind"])
            (Path(args["examples_dir"]) / f"example of {args['kind']}.docx").write_bytes(b"invented")
        return super().__call__(op, args)


@pytest.mark.parametrize(
    ("lane", "kinds"),
    [("medchron", ["medical_chronology"]), ("demand", ["demand_letter.pre_suit", "demand_letter.litigation"])],
)
def test_a_new_chronology_or_demand_lays_out_its_lanes_own_examples(tmp_path: Path, lane: str, kinds: list) -> None:
    """FALSIFIER: call the library only for a row's document class and a new demand or chronology (no class) lays
    out no example, so the format check has nothing of the firm's to compare against."""
    seat = LibrarySeat()
    home = tmp_path / OWED
    got = handover_job.lay_out(seat, _row(document_class="", envelope={"lane": lane}), home / "inputs")
    assert got["ok"] and seat.kinds == kinds
    examples = sorted(p.name for p in (home / "inputs" / "examples").rglob("*.docx"))
    assert examples == sorted(f"example of {k}.docx" for k in kinds)


def test_a_drafting_rows_class_is_its_one_library_slot() -> None:
    assert handover_job.library_slots(_row()) == [("mediation_brief", "")]
    assert handover_job.library_slots(_row(document_class="", envelope={"lane": "drafting"})) == []


class LiveSeat:
    """The matter's live copies by id: ``live`` file id -> sha256 now; a pull writes the new bytes."""

    def __init__(self, live: dict[str, str]) -> None:
        self.live, self.ops = live, []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(op)
        if op == "read_sha":
            fid = args["file_id"]
            return {"ok": fid in self.live, "sha256": self.live.get(fid)}
        if op == "pull_files":
            ((fid, name),) = args["files"].items()
            (Path(args["dest"]) / name).write_bytes(b"the firm's edit")
            return {"ok": True, "sha256": {fid: self.live[fid]}}
        return {"ok": True}


def test_a_worker_sent_back_starts_from_the_firms_live_version(tmp_path: Path) -> None:
    """FALSIFIER: keep the first lay-out's copies and a worker sent back after the firm edited the document
    revises the old bytes; the finish then refuses (the base changed) on every try."""
    from workrunner_adapters.seat_revise import KEPT

    home = tmp_path / OWED
    folder = home / "inputs" / "delivered"
    folder.mkdir(parents=True)
    (folder / "Brief.docx").write_bytes(b"as delivered")
    (folder / "Notes.docx").write_bytes(b"as delivered")
    kept = {"folder_id": "fo-1", "files": {
        "fi-1": {"name": "Brief.docx", "base_sha256": "1" * 64, "bytes": 12},
        "fi-2": {"name": "Notes.docx", "base_sha256": "2" * 64, "bytes": 12},
    }}  # fmt: skip
    (home / "inputs" / KEPT).write_text(json.dumps(kept))
    seat = LiveSeat({"fi-1": "9" * 64, "fi-2": "2" * 64})
    assert handover_job.refresh_delivered(seat, home, MATTER) == ["fi-1"]
    now = json.loads((home / "inputs" / KEPT).read_text())["files"]
    assert now["fi-1"]["base_sha256"] == "9" * 64 and now["fi-2"]["base_sha256"] == "2" * 64
    assert (folder / "Brief.docx").read_bytes() == b"the firm's edit"
    assert (folder / "Notes.docx").read_bytes() == b"as delivered"
    # A file that cannot be read now is left as it was.
    assert handover_job.refresh_delivered(LiveSeat({}), home, MATTER) == []


def test_a_later_email_on_the_row_is_laid_out_beside_the_request(tmp_path: Path) -> None:
    home = tmp_path / OWED
    also = [{"request_ref": "<later-1@firm.example>", "request_text": "Invented: also add the exhibit list."}]
    handover_job.write_also(_row(envelope={"lane": "drafting", "also": also}), home / "inputs" / "request")
    text = (home / "inputs" / "request" / handover_job.ALSO_FILE).read_text()
    assert "<later-1@firm.example>" in text and "also add the exhibit list" in text


class RowSeat(Seat):
    """A seat whose hand-over row has ``reason`` and ``matter`` (none by default)."""

    def __init__(self, reason: str, matter: str = "") -> None:
        super().__init__()
        self.reason, self.matter = reason, matter

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "handover_row":
            self.ops.append(op)
            return {"ok": True, "row": _row(reason=self.reason, matter_id=self.matter, envelope={})}
        if op == "handover_end":
            self.ops.append(op)
            return {"ok": True}
        return super().__call__(op, args)


@pytest.mark.parametrize("reason", sorted(handover.REASONS))
def test_every_hand_over_reason_takes_the_four_step_route(tmp_path, monkeypatch, reason) -> None:
    """FALSIFIER (origin/main): route only ``request`` rows to the monitor and a could_not_reply row (a "Let me look
    into that" reply) runs the walled runner, its filings held for a person at SMD."""
    taken: list[dict[str, Any]] = []
    monkeypatch.setattr(handover_job, "to_monitor", lambda _s, _h, row: taken.append(row) or "to_monitor")

    def no_worker() -> Any:
        raise AssertionError("the walled runner ran")

    end = handover_job.run_job(OWED, home_root=tmp_path, seat=RowSeat(reason), make_worker=no_worker,
                               pack="law_ca", cap_usd=5.0)  # fmt: skip
    assert end == "to_monitor" and len(taken) == 1
    assert (tmp_path / OWED / handover_route.ROUTE).read_text().strip() == handover_route.FOUR_STEP
    # A second claim of the same row (prepare not done in one sitting) keeps its route, pin or no pin.
    assert handover_job.run_job(OWED, home_root=tmp_path, seat=RowSeat(reason), make_worker=no_worker,
                                pack="law_ca", cap_usd=5.0) == "to_monitor"  # fmt: skip


def test_a_row_pinned_staged_before_the_change_keeps_its_staged_walled_route(tmp_path, monkeypatch) -> None:
    """A row already under way (its home holds the file-mode pin, staged) when every reason took four steps keeps
    the walled route it started on, still staged; a request row pinned the same way stays on four steps, as before.
    FALSIFIER: decide the route from the reason alone and the old row's filings skip the staged hold."""
    monkeypatch.setattr(handover_job, "to_monitor", lambda *_a: "to_monitor")
    monkeypatch.setattr(handover_job, "lay_out", lambda *_a: {"ok": False, "error": "invented"})
    home = tmp_path / OWED
    home.mkdir()
    (home / handover_staged.PIN).write_text(handover_staged.STAGED + "\n")
    end = handover_job.run_job(OWED, home_root=tmp_path, seat=RowSeat("could_not_reply", MATTER), make_worker=lambda: None,
                               pack="law_ca", cap_usd=5.0, file_mode="live")  # fmt: skip
    assert end != "to_monitor" and handover_staged.pinned_mode(home, "live") == handover_staged.STAGED
    assert (home / handover_route.ROUTE).read_text().strip() == handover_route.WALLED
    assert not handover_route.four_step(home, "could_not_reply")
    other = tmp_path / "01JREQUESTPINNED0000000000"
    other.mkdir()
    (other / handover_staged.PIN).write_text(handover_staged.STAGED + "\n")
    assert handover_job.run_job(other.name, home_root=tmp_path, seat=RowSeat("request"), make_worker=lambda: None,
                                pack="law_ca", cap_usd=5.0) == "to_monitor"  # fmt: skip


@pytest.mark.parametrize("pinned", [False, True], ids=["new_row", "pinned_before_the_change"])
def test_a_could_not_reply_row_with_no_matter_goes_to_the_monitor_with_its_request_laid_out(
    tmp_path, prepare, pinned
) -> None:
    """The live case: a could_not_reply row naming no matter ended ``matter_not_settled`` in seconds, nothing at the
    workspace. The route comes before any matter check, for a row pinned before the change too.
    FALSIFIER (origin/main): check the matter before choosing the route and it ends ``matter_not_settled``."""
    _calls, script = prepare
    script.append({"state": "ready", "marker": "", "spent_usd": 0.0, "code": None})
    home = tmp_path / OWED
    if pinned:
        home.mkdir()
        (home / handover_staged.PIN).write_text(handover_staged.STAGED + "\n")
    seat = RowSeat("could_not_reply")

    def no_worker() -> Any:
        raise AssertionError("the walled runner ran")

    end = handover_job.run_job(OWED, home_root=tmp_path, seat=seat, make_worker=no_worker, pack="law_ca", cap_usd=5.0)
    assert end == "to_monitor"
    assert "handover_end" not in seat.ops and not (home / "could_not.seen").exists()
    assert "Please draft the mediation brief." in (home / "inputs" / "request" / "request.txt").read_text()
    assert (home / handover_job.NO_MATTER).exists() and (home / handover_job.PREPARED / handover_job.READY).exists()
