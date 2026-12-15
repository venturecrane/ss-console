"""A records request the seat no longer keeps an envelope for is planned from the envelope a replay rebuilt
(``jobs.workspace_plan`` ``--envelope``, a dry read's only).

WHY (the 12-14 quick pass): a delivered records request's replay rebuilt its envelope from the job's own ledger
row, and the plan read still ended ``plan_refused:no_envelope``: the seat plans from its own copy of the envelope,
which it wipes once a job is delivered. Made-up matters, files and words only (``records_ws_kit``).
"""

from __future__ import annotations

import io
import json

import pytest
from records_ws_kit import CLIENT, M1, NUMBER, Seat, pdf

from jobs.records import plan_by_workspace as pbw
from jobs.workspace_plan import DONE, REFUSED

ASK = f"Matter {NUMBER}: please send the Police Report. Thanks"


def _delivered(tmp_path, monkeypatch) -> tuple[Seat, str, dict]:
    """A request submitted, its envelope read back, and then wiped as the seat wipes a delivered job's."""
    seat = Seat(tmp_path, monkeypatch)
    seat.sb.file(1, "Police Report.pdf", pdf(2))
    job = seat.submit(ASK, subject="Records please")
    queued = seat.queue / f"{job}.json"
    env = json.loads(queued.read_text())
    queued.unlink()
    return seat, job, env


def _plan(seat: Seat, job: str, capsys, **kw) -> tuple[int, dict]:
    code = pbw.workspace_plan.run(seat.lane, job, pbw.READER, by="workrunner", **kw)
    return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_a_dry_read_plans_a_wiped_request_from_the_envelope_it_is_handed(tmp_path, monkeypatch, capsys):
    seat, job, env = _delivered(tmp_path, monkeypatch)
    rebuilt = {k: v for k, v in env.items() if k != "subject"}  # a rebuild may lack what the ledger never kept
    code, plan = _plan(seat, job, capsys, dry=True, envelope=rebuilt)
    assert code == DONE, plan
    assert plan["matter"] == {"id": M1, "number": NUMBER, "client": CLIENT}
    assert [r["name"] for r in plan["index"]] == ["Police Report.pdf"]


def test_without_one_the_wiped_request_still_says_no_envelope(tmp_path, monkeypatch, capsys):
    seat, job, _env = _delivered(tmp_path, monkeypatch)
    code, out = _plan(seat, job, capsys, dry=True)
    assert code == REFUSED and out["code"] == "no_envelope"


def test_a_handed_envelope_is_never_read_outside_a_dry_read(tmp_path, monkeypatch, capsys):
    seat, job, env = _delivered(tmp_path, monkeypatch)
    code, out = _plan(seat, job, capsys, dry=False, envelope=env)
    assert code == REFUSED and out["code"] in ("not_waiting", "no_envelope")
    monkeypatch.setattr(pbw.workspace_plan.workspace_take, "daemon_env", lambda _b: None)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(env)))
    with pytest.raises(SystemExit):
        pbw.main([job, "--by", "workrunner", "--envelope-stdin"])  # without --dry: refused


def test_the_command_reads_the_envelope_from_stdin_and_writes_no_file(tmp_path, monkeypatch, capsys):
    seat, job, env = _delivered(tmp_path, monkeypatch)
    monkeypatch.setattr(pbw, "build", lambda: seat.lane)
    monkeypatch.setattr(pbw.workspace_plan.workspace_take, "daemon_env", lambda _b: None)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(env)))
    before = sorted(p for p in tmp_path.rglob("*") if p.is_file())
    assert pbw.main([job, "--by", "workrunner", "--dry", "--envelope-stdin"]) == DONE
    plan = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert plan["matter"]["number"] == NUMBER
    assert sorted(p for p in tmp_path.rglob("*") if p.is_file()) == before  # nothing written
