"""A rule stated in a request and first kept after its reply has gone, on the seat's real broker, root intake and store:
the sentence the broker composes about it is never sent to anybody, by any later pass, and is nobody's to look into.
Every person and sentence is invented."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "workspace_broker/tests"))

from test_knowledge_kept_examples import desk as desk
from test_rule_retire_by_smd import seat as seat
from test_staff_rules import PARALEGAL, ROBIN, roster as roster

from bin.lib import work_health_owed as hourly
from bin.lib.work_health import load_config
from workspace_broker import handover_return, handover_settle, smd_owed

SAID = "Always open with the total of the widget invoices."
LATER = "<CAlater-email@mail.firm.example>"


def quiet(desk: Any, owed: str) -> dict[str, Any]:
    return handover_return.deliver(desk.db, None, owed, handover_settle.QUIET, [], [])


@pytest.fixture
def kept_late(desk: Any) -> str:
    """The row of a request already answered, whose email's rule was handed over after the reply and then kept."""
    email = desk.mail(PARALEGAL, "Please draft the letter.", SAID)
    owed = desk.hand(desk.box.thread[-1]["internetMessageId"], "demand_letter")
    assert "From now on" not in desk.deliver(owed)["text"]
    rule = desk.keep(email, SAID, SAID, how="stated", kinds=["demand_letter"], whose="everyone")
    assert rule in desk.store(), "the control: the rule is kept, whatever becomes of its sentence"
    return str(owed)


def test_no_later_pass_sends_the_sentence(desk: Any, kept_late: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: look for unsaid sentences by who said them, or by the thread, and the next reply or quiet ending
    carries it."""
    monkeypatch.setattr(handover_settle, "quiet_ok", lambda *a: None)
    before = desk.written()
    assert desk.deliver(kept_late)["code"] == "already_delivered" and "From now on" not in desk.text(kept_late)
    assert quiet(desk, kept_late) == {"ok": True, "delivered": False, "code": "already_delivered"}
    for n, who in enumerate((PARALEGAL, ROBIN)):
        desk.mail(who, "One more letter, please.")
        assert "From now on" not in desk.deliver(desk.hand(f"<{n}{LATER[1:]}", "demand_letter"))["text"]
    owed = desk.hand(LATER, "demand_letter")
    assert quiet(desk, owed) == {"ok": True, "delivered": True} and desk.text(owed) == ""
    assert desk.waiting() == {} and desk.written() == before == 0


def test_the_hourly_check_counts_nothing_for_it(desk: Any, kept_late: str) -> None:
    """The real list of what is open, read by the real check, a week on. The control: an open request is counted."""
    now = datetime.now(timezone.utc) + timedelta(days=8)

    def counted() -> list[Any]:
        return hourly.smd_owed_items("example-seat", [], load_config(), now, open_owed=smd_owed.open_items(desk.db))

    assert counted() == [] and desk.smds() == []
    desk.hand(LATER, "demand_letter")
    assert len(counted()) == 1
