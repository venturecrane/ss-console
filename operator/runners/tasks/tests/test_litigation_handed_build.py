"""A litigation list a request asked for, built whole at $0: the workspace's ready-made run (document_deliverables/support/
litigation_sitting.py ``build``) and the task runner's own task, over the REAL broker, ledger and seat commands. The task
runs from a past run's saved reads behind the dry sitting's two doors (litigation_dry.py): no model is called, nothing
is written to the firm's system, and no network is opened. Every name, id and value here is invented."""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from test_litigation_dry_sitting import _child, _past_run, _quick_readback, _tenant, no_network  # noqa: F401 - pytest finds these fixtures by name
from test_litigation_workspace import _handed, seat  # noqa: F401 - pytest finds these fixtures by name

import test_litigation_deadlines as deadlines
import test_litigation_discovery12 as discovery12
from litigation_testkit import LIBRARY, M1, LitSeat
from workspace_broker import handed, handed_return, task_intake, work_kind_takers
from workspace_broker.tests import test_litigation_handed as lists, test_litigation_verbs as lv

from document_deliverables.seat.wire import seat as seat_mod
from tasks.dry_seat import FILINGS
from document_deliverables.matter_file.paid import session as paid_session
from tasks.litigation import workspace_task as wj
from tasks.litigation.discovery12 import carry
from document_deliverables.support import litigation_accept, litigation_dry
from document_deliverables.support import litigation_sitting as ls
from document_deliverables.seat.calls.seat_litigation import inputs_known


class _Seat:
    """The seat's own commands in-process, for a request that was handed: any other op is a failure."""

    probe = "/nonexistent/seat-probe.sh"

    def __init__(self, work_kind: Any, out: Path, past: Path | None) -> None:
        self.work_kind, self.out, self.past = work_kind, out, past

    def child_doors(self) -> dict[str, str]:
        return litigation_dry.child_doors(self.out, "stub")

    def prepare_litigation(self, home: Path) -> None:
        litigation_dry.lay_scratch(home, self.out, None, self.past)
        laid = home / ls.TASK  # a dry sitting's one task; each list of a request has a folder of its own in it
        if laid.is_dir():
            laid.rename(home / "laid")
            laid.mkdir()
            (home / "laid").rename(laid / home.name)

    def __call__(self, op: str, a: dict[str, Any]) -> dict[str, Any]:
        task, by = a.get("task", ""), "workrunner"
        try:
            if op == "litigation_progress":
                return wj.progress(
                    self.work_kind, task, by=by, marker=a["marker"], cents=a.get("cents"), counts=a.get("counts")
                )
            if op == "litigation_inputs":
                return inputs_known(
                    wj.inputs(
                        self.work_kind, task, by=by, with_state=a["with_state"], dry=a["dry"], envelope=a["envelope"]
                    )
                )
            if op == "litigation_textcache":
                with open(a["dest"], "wb") as out:
                    return {"ok": True, "files": wj.textcache(self.work_kind, task, by=by, out=out)}
            if op == "measures":
                return {"ok": True}
        except wj.Refused as exc:
            return {"ok": False, "error": "refused", "why": str(exc)}
        raise AssertionError(f"a handed request's build never asks the seat for {op}")


def _blocks(owed: str, block: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"id": owed, "envelope": block}]


def _row(blocks: list[dict[str, Any]]) -> dict[str, Any]:
    return {"matter_id": blocks[0]["envelope"]["file_to_matter_id"], "envelope": {"submitted": blocks}}


def _build(seat, tmp_path, monkeypatch, pricing_path, past: Path | None) -> tuple[Any, str, dict, Path, int, str]:
    broker, work_kind, _db = seat
    owed, block = _handed(seat, monkeypatch)
    out = tmp_path / "out"
    home = out / "home" / owed
    run = _child(_tenant(), pricing_path, out, monkeypatch, {})

    def child(argv: list[str], **kw: Any) -> Any:
        monkeypatch.setenv("TASKS_PROOF_RUN", kw["env"].get("TASKS_PROOF_RUN", ""))
        return run(argv, **kw)

    code, line = ls.build(_blocks(owed, block), home=home, seat=_Seat(work_kind, out, past), run=child)
    return broker, owed, block, home, code, line


def test_the_tasks_own_list_is_built_judged_and_marked_only_once_it_is_saved(
    seat,
    tmp_path,
    monkeypatch,
    pricing_path,
    no_network,
) -> None:
    past = _past_run(tmp_path, pricing_path)
    broker, owed, block, home, code, line = _build(seat, tmp_path, monkeypatch, pricing_path, past)
    assert code == 0, line
    built = json.loads((home / ls.BUILT).read_text())[owed]
    assert len(built["files"]) == 3 and all(owed[-6:] in f["name"] for f in built["files"])
    assert {f["folder_name"] for f in built["files"]} == {block["folder_name"]}
    assert not (tmp_path / "out" / FILINGS).exists()  # its filing step was never reached
    row = broker.litigation._db.read(owed)
    assert (row["state"], row["matters_total"], row["cents"]) == ("running", 1, 0)

    asked = _row(_blocks(owed, block))
    handed = [{"path": f["path"], "folder_name": f["folder_name"]} for f in built["files"]]
    assert litigation_accept.judge(home, asked, {"files": handed}) == (0, "{}")
    assert litigation_accept.judge(home, asked, {"files": handed[:2]})[0] == 1

    def kept() -> dict[str, bytes]:
        sd = ls.state_dir(home)
        return {p.relative_to(sd).as_posix(): p.read_bytes() for p in sorted(sd.rglob("*")) if p.is_file()}

    before = kept()
    ls.commit(home.parent)
    assert kept() == before  # built, and nobody has it: the next list is not compared with it
    (home / ls.DELIVERED).write_text("{}")
    ls.commit(home.parent)
    after = kept()
    assert after != before and json.loads((home / ls.BUILT).read_text())[owed]["marked"] is True
    ls.commit(home.parent)
    assert kept() == after and no_network == []


def test_a_list_its_own_checks_hold_is_never_handed_back(seat, tmp_path, monkeypatch, pricing_path, no_network) -> None:
    broker, owed, block, home, code, line = _build(seat, tmp_path, monkeypatch, pricing_path, None)
    assert code == 1 and json.loads((home / ls.BUILT).read_text())[owed]["files"] == []
    said = litigation_accept.judge(home, _row(_blocks(owed, block)), {"files": []})
    assert said == (3, f"The list was not made. {line}")
    row = broker.litigation._db.read(owed)
    assert (row["state"], row["stage"]) == ("running", "stopped") and no_network == []  # it ends with the request


def _due() -> Any:
    """A case with one court date a week from now."""
    row = {"id": M1, "number": "100001", "title": "Gamma v. Delta", "personResponsibleStaffId": deadlines.STAFF_A}
    soon = (dt.date.today() + dt.timedelta(days=7)).isoformat()
    return deadlines.Seat({M1: (row, {}, [deadlines.ev(soon, "CMC")], [], ["Complaint for damages.pdf"])})


def _both_firms() -> list[Any]:
    return [_due(), LitSeat({M1: discovery12._docs()})]


def _firms_child(firm: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pricing_path: Path) -> Any:
    """The build's child process, run here over this firm and a scripted model."""
    real = firm.list_files
    firm.list_files = lambda mid: real(LIBRARY if mid == lv.LIBRARY else mid)
    model = discovery12.Scripted12()
    inner = _child(firm, pricing_path, tmp_path / "out", monkeypatch, {})

    def child(argv: list[str], **kw: Any) -> Any:
        monkeypatch.setenv("TASKS_PROOF_RUN", kw["env"].get("TASKS_PROOF_RUN", ""))
        monkeypatch.setattr(seat_mod, "open_seat", lambda _slug: firm)
        monkeypatch.setattr(paid_session, "env_client", lambda: model)
        return inner(argv, **kw)

    return child


@pytest.mark.parametrize("report", ["deadlines", "discovery12"])
def test_the_other_reports_are_built_the_same_way(
    seat, tmp_path, monkeypatch, pricing_path, no_network, report
) -> None:
    """Their own files, folder and counts; and of the two only the breakdown keeps anything for the next one."""
    (tmp_path / "customer.yaml").write_text(lists._yaml())
    ask = lv.submit
    monkeypatch.setattr(lv, "submit", lambda b, **kw: ask(b, **lists._of(report), **kw))
    firm = dict(zip(("deadlines", "discovery12"), _both_firms(), strict=True))[report]
    child = _firms_child(firm, tmp_path, monkeypatch, pricing_path)
    broker, work_kind, _db = seat
    owed, block = _handed(seat, monkeypatch)
    home = tmp_path / "out" / "home" / owed
    code, line = ls.build(_blocks(owed, block), home=home, seat=_Seat(work_kind, tmp_path / "out", None), run=child)
    assert code == 0, line
    assert block["report"] == report
    built = json.loads((home / ls.BUILT).read_text())[owed]
    files = [{"path": f["path"], "folder_name": block["folder_name"]} for f in built["files"]]
    assert len(files) == 2 and litigation_accept.judge(home, _row(_blocks(owed, block)), {"files": files})[0] == 0
    for short in ([files[0]], [files[1]], [], [*files, files[0]]):  # its whole set, once, or it is not saved
        assert litigation_accept.judge(home, _row(_blocks(owed, block)), {"files": short})[0] == 1
    row = broker.litigation._db.read(owed)
    assert row["report"] == report and json.loads(row["counts_json"]) and firm.sent == []

    (home / ls.DELIVERED).write_text("{}")
    ls.commit(home.parent)
    assert json.loads((home / ls.BUILT).read_text())[owed]["marked"] is True
    assert (carry.load(ls.state_dir(home), M1) is not None) is (report == "discovery12")
    assert no_network == []


def test_two_lists_one_email_asks_for_are_each_built_and_recorded_and_saved_together(
    seat, tmp_path, monkeypatch, pricing_path, no_network
) -> None:
    (tmp_path / "customer.yaml").write_text(lists._yaml())
    broker, work_kind, db = seat
    broker.audit_db_path = db
    reports = ["deadlines", "discovery12"]
    with monkeypatch.context() as m:
        m.setattr(handed, "switched_on", lambda: frozenset({handed.REQUEST}))
        for report in reports:
            out = lv.submit(broker, message_ref="<both@mail.firm.example>", **lists._of(report))
            assert out.get("handed_to_workspace") is True, out
    (row,) = [r for r in lists._rows(db) if r["request_ref"] == "<both@mail.firm.example>"]
    blocks = json.loads(row["envelope_json"])["submitted"]
    # Each report's own invented firm, for one invented firm holds what one report reads.
    firms = iter([_firms_child(f, tmp_path, monkeypatch, pricing_path) for f in _both_firms()])
    home = tmp_path / "out" / "home" / row["id"]
    code, line = ls.build(
        blocks, home=home, seat=_Seat(work_kind, tmp_path / "out", None), run=lambda *a, **k: next(firms)(*a, **k)
    )
    assert code == 0, line
    built = json.loads((home / ls.BUILT).read_text())
    keys = ("path", "folder_name", "task")
    files = [{k: f[k] for k in keys} for b in blocks for f in built[b["id"]]["files"]]
    asked = handed_return.read_row(db, row["id"])  # as the seat gives it, on the matter it opened it on
    assert litigation_accept.judge(home, asked, {"files": files}) == (0, "{}")
    assert litigation_accept.judge(home, asked, {"files": files[:2]})[0] == 1  # one list of the two
    kept = [broker.litigation._db.read(b["id"]) for b in blocks]
    assert [(k["report"], k["state"], k["stage"]) for k in kept] == [(r, "running", "built") for r in reports]
    assert no_network == []


@pytest.mark.parametrize("joins", ["before", "while", "after"])
def test_a_list_is_accepted_whenever_a_memo_joins_its_request_and_takes_the_requests_matter(
    seat, tmp_path, monkeypatch, pricing_path, no_network, joins
) -> None:
    """The seat's own row, the real run and the real judgment: the request opens as the list's, and is the memo's once
    it joins, before the list is begun, while it is being made, or when it is done."""
    (tmp_path / "customer.yaml").write_text(lists._yaml())
    broker, work_kind, db = seat
    broker.audit_db_path = db
    monkeypatch.setattr(work_kind_takers, "authored_list", lambda _key: [handed.TASKS])
    monkeypatch.setattr(handed, "switched_on", lambda: frozenset({handed.REQUEST}))
    ref, far = "<both@mail.firm.example>", "0a1b2c3d-1111-4222-8333-444455556666"
    assert lv.submit(broker, message_ref=ref, **lists._of("deadlines"))["handed_to_workspace"] is True
    (owed,) = [r["id"] for r in lists._rows(db) if r["request_ref"] == ref]
    listed = handed_return.read_row(db, owed)

    def memo() -> None:
        sent = {"request_ref": ref, "requested_by": lv.ADMIN, "request_text": "And a memo."}
        sent["matter"] = {"id": far, "number": "24-0117"}
        assert task_intake.hand(broker, "drafting_task_submit", {"envelope": sent})["handed_to_workspace"] is True

    if joins == "before":
        memo()
    child = _firms_child(_due(), tmp_path, monkeypatch, pricing_path)

    def run(argv: list[str], **kw: Any) -> Any:
        if joins == "while":
            memo()
        return child(argv, **kw)

    home = tmp_path / "out" / "home" / owed
    blocks = ls.lists_of(handed_return.read_row(db, owed))
    code, line = ls.build(blocks, home=home, seat=_Seat(work_kind, tmp_path / "out", None), run=run)
    assert code == 0, line
    if joins == "after":
        memo()
    row = handed_return.read_row(db, owed)
    first, second = row["tasks"]
    assert (row["matter_id"], first["matter_id"], second["id"]) == (far, far, blocks[0]["id"])
    assert listed["matter_id"] == second["matter_id"] != far
    draft = tmp_path / "memo.docx"
    draft.write_bytes(b"a memo")
    files = [
        {k: f[k] for k in ("path", "folder_name", "task")}
        for f in json.loads((home / ls.BUILT).read_text())[second["id"]]["files"]
    ]
    result = {"files": [{"path": str(draft), "folder_name": "Memos", "task": first["id"]}, *files]}
    assert litigation_accept.judge(home, row, result) == (0, json.dumps({"built": [second["id"]]}))
    assert no_network == []


@pytest.mark.parametrize("report", ["deadlines", "discovery12"])
def test_a_list_whose_run_stopped_beside_a_delivered_memo_is_one_line_of_the_reply(
    seat, tmp_path, monkeypatch, report
) -> None:
    """The real judgment passes the memo alone, and the real seat says the list was not made, once."""
    (tmp_path / "customer.yaml").write_text(lists._yaml())
    broker, _work_kind, db = seat
    broker.audit_db_path = db
    monkeypatch.setattr(work_kind_takers, "authored_list", lambda _key: [handed.TASKS])
    monkeypatch.setattr(handed, "switched_on", lambda: frozenset({handed.REQUEST}))
    ref = "<both@mail.firm.example>"
    assert lv.submit(broker, message_ref=ref, **lists._of(report))["handed_to_workspace"] is True
    sent = {"request_ref": ref, "requested_by": lv.ADMIN, "request_text": "And a memo."}
    sent["matter"] = {"id": "0a1b2c3d-1111-4222-8333-444455556666", "number": "24-0117"}
    assert task_intake.hand(broker, "drafting_task_submit", {"envelope": sent})["handed_to_workspace"] is True
    (owed,) = [r["id"] for r in lists._rows(db) if r["request_ref"] == ref]
    row = handed_return.read_row(db, owed)
    memo = next(t["id"] for t in row["tasks"] if t["work_kind"] == "drafting")
    draft = tmp_path / "memo.docx"
    draft.write_bytes(b"a memo")
    result = {"files": [{"path": str(draft), "folder_name": "Memos", "task": memo}]}
    home, (listed,) = tmp_path / "home", ls.lists_of(row)
    home.mkdir()
    assert litigation_accept.judge(home, row, result)[0] == 1  # its run was never started
    stopped = {"ended": "stopped", "say": "It stopped.", "files": []}
    (home / ls.BUILT).write_text(json.dumps({listed["id"]: stopped}))
    assert litigation_accept.judge(home, row, result) == (0, json.dumps({"built": []}))
    filed = {"file_id": "F-1", "name": "memo.docx", "bytes": 6, "sha256": "e" * 64, "task": memo}
    out = handed_return.deliver(db, None, owed, "new_document", [filed], [], None, "The memo is saved.")
    assert out["delivered"] is True
    said = lists._reply(db, owed)
    assert said.startswith("The memo is saved.") and said.count("Not made") == 1
