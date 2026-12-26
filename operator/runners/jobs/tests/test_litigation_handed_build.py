"""A litigation list a request asked for, built whole at $0: the workspace's ready-made run (workrunner_adapters/
litigation_sitting.py ``build``) and the jobs runner's own job, over the REAL broker, ledger and seat commands. The job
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
from workspace_broker.tests import test_litigation_handed as handed, test_litigation_verbs as lv

from jobs import seat as seat_mod
from jobs.dry_seat import FILINGS
from jobs.paid import session as paid_session
from jobs.litigation import workspace_job as wj
from jobs.litigation.discovery12 import carry
from workrunner_adapters import litigation_accept, litigation_dry
from workrunner_adapters import litigation_sitting as ls


class _Seat:
    """The seat's own commands in-process, for a request that was handed: any other op is a failure."""

    probe = "/nonexistent/seat-probe.sh"

    def __init__(self, lane: Any, out: Path, past: Path | None) -> None:
        self.lane, self.out, self.past = lane, out, past

    def child_doors(self) -> dict[str, str]:
        return litigation_dry.child_doors(self.out, "stub")

    def prepare_litigation(self, home: Path) -> None:
        litigation_dry.lay_scratch(home, self.out, None, self.past)

    def __call__(self, op: str, a: dict[str, Any]) -> dict[str, Any]:
        job, by = a.get("job", ""), "workrunner"
        try:
            if op == "litigation_progress":
                return wj.progress(
                    self.lane, job, by=by, marker=a["marker"], cents=a.get("cents"), counts=a.get("counts")
                )
            if op == "litigation_inputs":
                return wj.inputs(
                    self.lane, job, by=by, with_state=a["with_state"], dry=a["dry"], envelope=a["envelope"]
                )
            if op == "litigation_textcache":
                with open(a["dest"], "wb") as out:
                    return {"ok": True, "files": wj.textcache(self.lane, job, by=by, out=out)}
            if op == "measures":
                return {"ok": True}
        except wj.Refused as exc:
            return {"ok": False, "error": "refused", "why": str(exc)}
        raise AssertionError(f"a handed request's build never asks the seat for {op}")


def _build(seat, tmp_path, monkeypatch, pricing_path, past: Path | None) -> tuple[Any, str, dict, Path, int, str]:
    broker, lane, _db = seat
    owed, block = _handed(seat, monkeypatch)
    out = tmp_path / "out"
    home = out / "home" / owed
    run = _child(_tenant(), pricing_path, out, monkeypatch, {})

    def child(argv: list[str], **kw: Any) -> Any:
        monkeypatch.setenv("JOBS_PROOF_RUN", kw["env"].get("JOBS_PROOF_RUN", ""))
        return run(argv, **kw)

    code, line = ls.build(owed, block, home=home, seat=_Seat(lane, out, past), run=child)
    return broker, owed, block, home, code, line


def test_the_jobs_own_list_is_built_judged_and_marked_only_once_it_is_saved(
    seat,
    tmp_path,
    monkeypatch,
    pricing_path,
    no_network,
) -> None:
    past = _past_run(tmp_path, pricing_path)
    broker, owed, block, home, code, line = _build(seat, tmp_path, monkeypatch, pricing_path, past)
    assert code == 0, line
    built = json.loads((home / ls.BUILT).read_text())
    assert len(built["files"]) == 3 and all(owed[-6:] in f["name"] for f in built["files"])
    assert {f["folder_name"] for f in built["files"]} == {block["folder_name"]}
    assert not (tmp_path / "out" / FILINGS).exists()  # its filing step was never reached
    row = broker.litigation._db.read(owed)
    assert (row["state"], row["matters_total"], row["cents"]) == ("running", 1, 0)

    asked = {"envelope": {"submitted": block}}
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
    assert after != before and json.loads((home / ls.BUILT).read_text())["marked"] is True
    ls.commit(home.parent)
    assert kept() == after and no_network == []


def test_a_list_its_own_checks_hold_is_never_handed_back(seat, tmp_path, monkeypatch, pricing_path, no_network) -> None:
    broker, owed, block, home, code, line = _build(seat, tmp_path, monkeypatch, pricing_path, None)
    assert code == 1 and json.loads((home / ls.BUILT).read_text())["files"] == []
    said = litigation_accept.judge(home, {"envelope": {"submitted": block}}, {"files": []})
    assert said == (3, f"The list was not made. {line}")
    row = broker.litigation._db.read(owed)
    assert (row["state"], row["stage"]) == ("running", "stopped") and no_network == []  # it ends with the request


def _due() -> Any:
    """A case with one court date a week from now."""
    row = {"id": M1, "number": "100001", "title": "Gamma v. Delta", "personResponsibleStaffId": deadlines.STAFF_A}
    soon = (dt.date.today() + dt.timedelta(days=7)).isoformat()
    return deadlines.Seat({M1: (row, {}, [deadlines.ev(soon, "CMC")], [], ["Complaint for damages.pdf"])})


@pytest.mark.parametrize("report", ["deadlines", "discovery12"])
def test_the_other_reports_are_built_the_same_way(
    seat, tmp_path, monkeypatch, pricing_path, no_network, report
) -> None:
    """Their own files, folder and counts; and of the two only the breakdown keeps anything for the next one."""
    (tmp_path / "customer.yaml").write_text(handed._yaml())
    ask = lv.submit
    monkeypatch.setattr(lv, "submit", lambda b, **kw: ask(b, request_text=handed.ASKS[report], **kw))
    firm = _due() if report == "deadlines" else LitSeat({M1: discovery12._docs()})
    real = firm.list_files
    firm.list_files = lambda mid: real(LIBRARY if mid == lv.LIBRARY else mid)
    model = discovery12.Scripted12()
    inner = _child(firm, pricing_path, tmp_path / "out", monkeypatch, {})

    def child(argv: list[str], **kw: Any) -> Any:
        monkeypatch.setenv("JOBS_PROOF_RUN", kw["env"].get("JOBS_PROOF_RUN", ""))
        monkeypatch.setattr(seat_mod, "open_seat", lambda _slug: firm)
        monkeypatch.setattr(paid_session, "env_client", lambda: model)
        return inner(argv, **kw)

    broker, lane, _db = seat
    owed, block = _handed(seat, monkeypatch)
    home = tmp_path / "out" / "home" / owed
    code, line = ls.build(owed, block, home=home, seat=_Seat(lane, tmp_path / "out", None), run=child)
    assert code == 0, line
    assert block["report"] == report
    built = json.loads((home / ls.BUILT).read_text())
    files = [{"path": f["path"], "folder_name": block["folder_name"]} for f in built["files"]]
    assert (
        len(files) == 2 and litigation_accept.judge(home, {"envelope": {"submitted": block}}, {"files": files})[0] == 0
    )
    for short in ([files[0]], [files[1]], [], [*files, files[0]]):  # its whole set, once, or it is not saved
        assert litigation_accept.judge(home, {"envelope": {"submitted": block}}, {"files": short})[0] == 1
    row = broker.litigation._db.read(owed)
    assert row["report"] == report and json.loads(row["counts_json"]) and firm.sent == []

    (home / ls.DELIVERED).write_text("{}")
    ls.commit(home.parent)
    assert json.loads((home / ls.BUILT).read_text())["marked"] is True
    assert (carry.load(ls.state_dir(home), M1) is not None) is (report == "discovery12")
    assert no_network == []
