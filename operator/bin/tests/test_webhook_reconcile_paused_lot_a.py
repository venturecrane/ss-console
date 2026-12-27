"""A webhook reconcile the pause, or the seat's limit for saves, refused is not remembered as done: the next boot asks again.

``bin/webhook_reconcile.py`` keeps a hash of what it set up only when the vendor's half said it was applied. These hold
that for the endings a refused write can have, so a seat that boots while paused registers its webhook once resumed.

THE VENDOR HALF IS GONE: ``smokeball_connector/webhook_reconcile.py`` was deleted on 2026-12-17, so no manifest comes
back from that connector today and nothing here can be driven through it. The refusal of its writes is held in
``connectors/smokeball/tests/test_seat_pause_writes_lot_a.py``. These pass before the build: they are a guard.

Every value is invented."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # operator/

from bin import webhook_reconcile as reconcile

CUSTOMER = {
    "customer_id": "example-seat",
    "connectors": {
        "PracticeManagement": {
            "adapter": "smokeball",
            "backend": "mcp:smokeball",
            "enabled": True,
            "webhook_url": "https://seat.example.test/webhooks/smokeball",
        }
    },
    "webhook_triggers": [{"source": "smokeball", "event_type": "matter.updated", "skill": "x", "persona": "operator"}],
}
PAUSED = "smokeball_connector.write_record.SeatPaused: @@SMD-SEAT-PAUSED@@ refused: POST /webhooks. Nothing was sent.\n"
NOT_PERMITTED = (
    "smokeball_connector.write_record.SeatNotPermitted: @@SMD-SEAT-PAUSED@@ refused (seat_not_permitted): "
    "POST /webhooks under this seat's limit for saves. Nothing was sent.\n"
)
UNREAD = NOT_PERMITTED.replace("SeatNotPermitted", "SeatLimitUnread").replace("seat_not_permitted", "seat_limit_unread")
APPLIED = (0, json.dumps({"vendor": "smokeball", "status": "applied"}), "")


class Seat:
    """The reconciler's own state in a folder, and the vendor's half answering from ``says``, its last for ever."""

    def __init__(self, tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.customer = tmp / "customer.yaml"
        self.customer.write_text(yaml.safe_dump(CUSTOMER))
        self.kept = tmp / "state" / "hash.json"
        self.asked: list[dict[str, Any]] = []
        self.says: list[tuple[int, str, str]] = [APPLIED]
        monkeypatch.setattr(reconcile, "_STATE_DIR", str(self.kept.parent))
        monkeypatch.setattr(reconcile, "_HASH_FILE", str(self.kept))
        monkeypatch.setattr(reconcile, "_STATUS_FILE", str(self.kept.parent / "status"))
        monkeypatch.setenv("WEBHOOK_SECRET_SMOKEBALL", "invented")
        monkeypatch.setattr(reconcile.os.path, "exists", lambda _p: True)
        monkeypatch.setattr(reconcile.subprocess, "run", self._run)

    def _run(self, argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        self.asked.append(json.loads(kw["input"]))
        code, out, err = self.says.pop(0) if len(self.says) > 1 else self.says[0]
        return subprocess.CompletedProcess(argv, code, out, err)

    def boot(self) -> None:
        assert reconcile.reconcile_all(str(self.customer), "boot") == 0

    def remembered(self) -> dict[str, Any]:
        return json.loads(self.kept.read_text()) if self.kept.is_file() else {}


@pytest.fixture
def seat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Seat:
    return Seat(tmp_path, monkeypatch)


@pytest.mark.parametrize(
    "said",
    [
        (1, "", PAUSED),
        (1, "", NOT_PERMITTED),
        (1, "", UNREAD),
        (0, json.dumps({"vendor": "smokeball", "status": "error:create_failed"}), ""),
        (0, json.dumps({"vendor": "smokeball", "status": "error:delete_failed"}), ""),
    ],
    ids=[
        "the refusal ended it",
        "the limit does not allow it",
        "the limit could not be read",
        "its create was refused",
        "its delete was refused",
    ],
)
def test_a_reconcile_the_seat_refused_is_asked_again_at_the_next_boot(seat: Seat, said: tuple[int, str, str]) -> None:
    seat.says = [said, APPLIED]
    seat.boot()
    assert seat.remembered() == {} and len(seat.asked) == 1
    seat.boot()
    assert len(seat.asked) == 2 and "PracticeManagement" in seat.remembered()


def test_a_reconcile_that_was_applied_is_not_asked_again(seat: Seat) -> None:
    """The control: the hash is kept for this one, so the cases above can fail."""
    seat.boot()
    seat.boot()
    assert len(seat.asked) == 1


def test_a_refused_change_leaves_what_was_remembered_before_it(seat: Seat) -> None:
    """FALSIFIER: keep the hash whatever the vendor's half said, and the changed address is never registered."""
    seat.boot()
    before = seat.remembered()
    changed = json.loads(json.dumps(CUSTOMER))
    changed["connectors"]["PracticeManagement"]["webhook_url"] = "https://seat.example.test/webhooks/new"
    seat.customer.write_text(yaml.safe_dump(changed))
    seat.says = [(1, "", PAUSED), APPLIED]
    seat.boot()
    assert seat.remembered() == before
    seat.boot()
    assert len(seat.asked) == 3 and seat.remembered() != before
