"""What a run does with what it cannot enter, and with a record read under other instructions
(``tasks.negotiation.enter_outcomes``): who hears, how often, and what is read again. Every run goes through the
real take, plan, writer and broker ledger (``negotiation_ws_kit``). Made-up matters, files and words only."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest
from negotiation_ws_kit import M1, Seat, aside, both, carrier_email, event

from tasks import arrivals
from tasks.negotiation import enter_outcomes as eo, state as state_mod

M2 = "22222222-2222-4222-8222-222222222222"
OFFER = "We are authorized to offer $15,000 to resolve all claims."
ACCEPT = "We accept your policy limits demand and will issue payment on receipt of the release."


def _seat(tmp_path, monkeypatch, *mids: str) -> Seat:
    seat = Seat(tmp_path, monkeypatch)
    for n, mid in enumerate(mids or (M1,)):
        seat.sb.matter(mid, number=f"20012{n}", title="Example v. Other")
        seat.sb.add_file(f"{mid[0]}-intake", "Intake", b"intake", "2026-09-01T00:00:00Z", mid=mid, ext=".pdf")
        arrivals.commit("negotiation", mid, seat.sb.list_files(mid), data=seat.state)
    return seat


def _offer(fid: str = "o1", **more: Any) -> dict[str, Any]:
    return event([(fid, 0)], OFFER, "offer", 15000, "2026-10-05", **more)


def _held(seat: Seat) -> list[dict[str, Any]]:
    return state_mod.load(seat.state / state_mod.HELD, [])


def _alerts(seat: Seat) -> list[str]:
    return [a["code"] for a in seat.client.alerts]


def test_one_file_saved_to_two_matters_that_would_enter_on_both_enters_on_neither(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch, M1, M2)
    for mid in (M1, M2):
        seat.sb.add_file(f"{mid[0]}-o", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z", mid=mid)
    task, _dry = seat.run({M1: both(_offer("1-o")), M2: both(_offer("2-o"))}, capsys)
    assert seat.sb.writes == [] and seat.notices(task) == []
    assert {(h["matter_id"], h["reason"]) for h in _held(seat)} == {(M1, eo.TWICE), (M2, eo.TWICE)}
    assert _alerts(seat) == ["review_held"]


def test_a_copy_the_readers_say_is_about_another_matter_does_not_stop_the_right_one(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch, M1, M2)
    for mid in (M1, M2):
        seat.sb.add_file(f"{mid[0]}-o", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z", mid=mid)
    elsewhere = both(asides=[aside([("2-o", 0)], "another_matter", 15000)])
    task, _dry = seat.run({M1: both(_offer("1-o")), M2: elsewhere}, capsys)
    assert len(seat.sb.tabs[M1][0]["rows"]) == 1 and seat.sb.tabs[M2][0]["rows"] == {}
    (notice,) = seat.notices(task)
    assert "200120" in notice["text"]
    assert [h["matter_id"] for h in _held(seat)] == [M2]
    state_mod.purge_matter(seat.state, M2)
    assert _held(seat) == []


def test_a_document_no_try_could_read_is_told_to_the_firm_and_to_smd_at_the_third(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("o1", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    told = []
    for _n in range(3):
        task, _dry = seat.run({}, capsys, failed=("o1",))
        told.append((len(seat.notices(task)), len(_alerts(seat))))
    assert told == [(0, 0), (0, 0), (1, 1)] and [h["file_id"] for h in _held(seat)] == ["o1"]
    assert "o1" in arrivals.cursor("negotiation", M1, data=seat.state)


# -- SMD hears: from the run to the line the hourly triage prints -----------------------------------


def _triage(seat: Seat, *, closed: set[tuple[str, str]] | None = None) -> list[Any]:
    """The run's alerts through the broker's own audit row, each beside a DELIVERY_PROVEN row of the same
    second, as the hourly triage reads them."""
    import types
    from datetime import timedelta

    from bin.lib import work_health, work_health_proof
    from workspace_broker import delivery_proof

    now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    rows: list[dict[str, Any]] = []
    broker: Any = types.SimpleNamespace(ledger=types.SimpleNamespace(append=lambda r: rows.append(r) or "id"))
    for req in seat.client.alerts:
        delivery_proof.alert_verb(broker, req["action"], req, 0, None)
        rows.append({"action_type": "DELIVERY_PROVEN", "metadata": rows[-1]["metadata"]})
    for r in rows:
        r["ts"] = (now - timedelta(hours=1)).isoformat()
    cfg = types.SimpleNamespace(ended_task_hours=72, work_kinds={})
    assert work_health.stamped(rows)
    return work_health_proof.delivery_proof_items("seat", rows, cfg, now, closed)  # type: ignore[arg-type]


def test_an_event_left_off_the_tab_reaches_the_triage_line_with_its_matter_and_no_client_text(
    tmp_path, monkeypatch, capsys
):
    from bin.lib import work_health_mail

    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("a1", "Acceptance", carrier_email(ACCEPT, 5), "2026-10-05T17:00:00Z")
    task, _dry = seat.run(both(asides=[aside([("a1", 0)], "conditional_acceptance")]), capsys)
    assert seat.sb.writes == [] and seat.notices(task) == []
    (line,) = _triage(seat)
    assert (line.kind, line.task) == ("job_hand_step", task)
    assert "delivered" in line.what and line.what.endswith("with 1 event left off; matter 200120.")
    assert "Example" not in line.what and "Mutual" not in line.what
    now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    _subject, text = work_health_mail.render(new=[line], still_open=[], seats=["seat"], gaps={}, now=now, state={})
    assert line.what in text
    assert _triage(seat, closed={("seat", task)}) == []


def test_a_row_the_tab_refused_reaches_smd_as_well_as_the_firm(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("o1", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    monkeypatch.setattr(seat.sb, "add_negotiation_rows", lambda *a, **k: {"status": "refused", "reason": "locked"})
    task, _dry = seat.run(both(_offer()), capsys)
    assert "check" in seat.notices(task)[0]["text"]
    assert _triage(seat)[0].what.endswith("with 1 event left off; matter 200120.")


# -- the seat and the workspace updated minutes apart ----------------------------------------------


@pytest.mark.parametrize("asks", [None, "", "v3", "v4"])
def test_a_record_read_under_other_instructions_is_read_again_and_only_smd_hears(tmp_path, monkeypatch, capsys, asks):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("o1", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    state_mod.dump(seat.state / state_mod.ATTEMPTS, {"o1": 1})
    for _slot in range(2):
        task = seat.submit()
        seat.take(task)
        rec = {**seat.record(task, seat.plan(task, capsys), both(_offer())), "asks": asks}
        code, _out = seat.enter(task, rec, capsys)
        assert code == 0 and seat.sb.writes == [] and seat.notices(task) == []
        assert _alerts(seat) == ["review_held"]  # SMD hears, once however many slots pass
    assert state_mod.load(seat.state / state_mod.ATTEMPTS, {}) == {"o1": 1} and _held(seat) == []
    assert "o1" not in arrivals.cursor("negotiation", M1, data=seat.state)
    task, dry = seat.run(both(_offer()), capsys)
    assert [o["status"] for o in dry["outcomes"]] == ["enter"] and len(seat.notices(task)) == 1


def test_a_document_left_for_the_next_sitting_stays_new_and_smd_hears_once(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("o1", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    for _slot in range(2):
        task = seat.submit()
        seat.take(task)
        rec = seat.record(task, seat.plan(task, capsys), {})
        rec |= {"documents": [{"file_id": "o1", "later": "over_cap"}], "matters": []}
        code, _out = seat.enter(task, rec, capsys)
        assert code == 0 and seat.sb.writes == [] and seat.notices(task) == [] and _alerts(seat) == ["review_held"]
    assert state_mod.load(seat.state / state_mod.ATTEMPTS, {}) == {}
    task, _dry = seat.run(both(_offer()), capsys)
    assert len(seat.sb.writes) == 1 and len(seat.notices(task)) == 1
