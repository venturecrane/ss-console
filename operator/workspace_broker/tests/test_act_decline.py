"""``act_decline``: a no from an administrator, or from the person who asked, ends a held act, once."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_act_event_set as acts
from workspace_broker.establishment import (
    ACT_COMMITTED_ACTION_TYPE,
    ACT_DECLINED_ACTION_TYPE,
    EstablishmentValidationError,
)

SEAT = acts.SEAT
#: The same seat naming no administrator.
NO_ADMINS = SEAT[SEAT.index("personas:") :]


def _decline(broker, proposal_id: str, by: str = acts.ADMIN) -> dict:
    return acts._call(broker, action="act_decline", proposal_id=proposal_id, declined_by=by, source_ref="AAMk-reply")


def _row(broker, proposal_id: str) -> dict:
    with sqlite3.connect(broker.db_path) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute("SELECT * FROM pending_rules WHERE proposal_id=?", (proposal_id,)).fetchone())


@pytest.mark.parametrize("by", [acts.ADMIN, "second@firm.example"])
def test_any_administrators_no_ends_the_act_and_is_recorded(tmp_path: Path, by: str) -> None:
    broker = acts._broker(tmp_path, SEAT)
    proposal_id = acts._propose(broker)["proposal_id"]
    assert _decline(broker, proposal_id, by) == {"ok": True, "proposal_id": proposal_id}
    row = _row(broker, proposal_id)
    assert row["declined_by"] == by and row["declined_at"] and row["consumed_at"] is None
    (kept,) = acts._rows(broker, ACT_DECLINED_ACTION_TYPE)
    assert proposal_id in kept["metadata"] and "Old deadline" not in kept["metadata"]
    listed = acts._call(broker, action="establish_pending", sender=acts.ADMIN, for_administrator=True)
    assert listed["pending"] == []


def test_a_declined_act_is_never_done_and_a_second_no_changes_nothing(tmp_path: Path) -> None:
    broker = acts._broker(tmp_path, SEAT)
    proposal_id = acts._propose(broker)["proposal_id"]
    _decline(broker, proposal_id)
    with pytest.raises(EstablishmentValidationError, match="declined"):
        acts._commit(broker, proposal_id)
    with pytest.raises(EstablishmentValidationError, match="declined"):
        _decline(broker, proposal_id, "second@firm.example")
    assert _row(broker, proposal_id)["declined_by"] == acts.ADMIN
    assert len(acts._rows(broker, ACT_DECLINED_ACTION_TYPE)) == 1
    assert acts._rows(broker, ACT_COMMITTED_ACTION_TYPE) == []


@pytest.mark.parametrize("seat", [NO_ADMINS, None])
def test_the_person_who_asked_ends_it_though_no_administrator(tmp_path: Path, seat: str | None) -> None:
    broker = acts._broker(tmp_path, SEAT)
    proposal_id = acts._propose(broker)["proposal_id"]
    path = tmp_path / "customer.yaml"
    path.write_text(seat) if seat else path.unlink()
    _decline(broker, proposal_id)
    assert _row(broker, proposal_id)["declined_by"] == acts.ADMIN


@pytest.mark.parametrize("seat", [SEAT, NO_ADMINS, None])
def test_nobody_else_ends_an_act(tmp_path: Path, seat: str | None) -> None:
    broker = acts._broker(tmp_path, SEAT)
    proposal_id = acts._propose(broker)["proposal_id"]
    path = tmp_path / "customer.yaml"
    path.write_text(seat) if seat else path.unlink()
    who = "paralegal@firm.example" if seat == SEAT else "second@firm.example"
    with pytest.raises(EstablishmentValidationError, match="Named Administrator"):
        _decline(broker, proposal_id, who)
    assert _row(broker, proposal_id)["declined_at"] is None


def test_an_act_already_done_is_not_declined(tmp_path: Path) -> None:
    broker = acts._broker(tmp_path, SEAT)
    proposal_id = acts._propose(broker)["proposal_id"]
    acts._commit(broker, proposal_id)
    with pytest.raises(EstablishmentValidationError, match="already committed"):
        _decline(broker, proposal_id)


def test_an_operations_request_is_smds_to_answer(tmp_path: Path) -> None:
    broker = acts._broker(tmp_path, SEAT)
    asked = acts._call(
        broker,
        action="ops_propose",
        text="Send the weekly list on Mondays",
        instructed_by=acts.ADMIN,
        source_ref="msg-2",
    )
    with pytest.raises(EstablishmentValidationError, match="operations request"):
        _decline(broker, asked["proposal_id"])
    assert _row(broker, asked["proposal_id"])["declined_at"] is None
