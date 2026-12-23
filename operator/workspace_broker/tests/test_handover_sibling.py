"""Two or more requests in one email conversation, each its own hand-over row: a delivery closes its own row and no
other. A sibling ends only by its own ending, which names the reply that answered it (the quiet ending,
``already_answered``), and until then it stays open and is the next row the workspace is offered
(finisher/candidates.py ``handovers``). The 2026-12-23 defect: the second row, never given to any lead, was closed
in the same instant as the first row's delivery, and its request was never answered. Every value is invented."""

from __future__ import annotations

import importlib.util
import sys
from datetime import timedelta
from pathlib import Path
from types import ModuleType

import pytest

from workspace_broker import handover, smd_owed
from workspace_broker.tests.test_handover_settle import _deliver, _mail, _open, _quiet, _received, _row, _set
from workspace_broker.tests.test_reply_binding import MAILBOX, FakeMailbox, _broker

ROOT = {"peer_pid": 1, "peer_uid": 0}
FIRM = "assistant@firm.example"
CANDIDATES = Path(__file__).resolve().parents[2] / "ops-machine" / "finisher" / "candidates.py"


@pytest.fixture(autouse=True)
def on(monkeypatch):
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({"could_not_reply", "no_reply", "request"}))


@pytest.fixture(scope="module")
def candidates() -> ModuleType:
    """The workspace's own offer (bin/ops-finisher-tick runs it), loaded from its file: no package holds it."""
    spec = importlib.util.spec_from_file_location("finisher_candidates_under_test", CANDIDATES)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _offered(candidates: ModuleType, path: str) -> list[str]:
    """The rows the workspace is offered now, from the seat's own open read, as the tick reads it."""
    owed = smd_owed.open_items(path)["owed"]
    reasons = frozenset(str(r["reason"]) for r in owed if r.get("reason"))
    return [found[0] for found in candidates.handovers(owed, reasons)]


def _stamp(minutes: int) -> str:
    return handover.stamp(_received() + timedelta(minutes=minutes))


def _conversation(tmp_path, siblings: int, *, after_claim: bool = False):
    """The first request (the mailbox's own request email) and ``siblings`` later emails from the firm in its
    conversation, each its own row, each opened after the one before. The first is claimed at minute 30, the
    siblings arrive at minutes 10, 20, ... (or, ``after_claim``, from minute 40 on)."""
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    path = broker.audit_db_path
    first = _open(path)
    _set(path, first, created_at=_stamp(1))
    rows = []
    for n in range(1, siblings + 1):
        at = (40 if after_claim else 0) + 10 * n
        email = _mail(box, n, FIRM, _received() + timedelta(minutes=at))
        row = _open(path, email["id"])
        _set(path, row, created_at=_stamp(at))
        rows.append(row)
    assert broker.handle({"action": "handover_row", "owed_id": first}, **ROOT)["ok"] is True
    _set(path, first, claimed_at=_stamp(30))
    return broker, box, path, first, rows


def _reply(broker, box: FakeMailbox, first: str, minutes: int = 60) -> dict:
    """The first row delivered as an answer, and the Operator's reply that delivery sent, in the thread."""
    assert _deliver(broker, first, form="answer", message="The venue memo is attached to the case.") == {
        "ok": True,
        "delivered": True,
    }
    return _mail(box, 90, MAILBOX, _received() + timedelta(minutes=minutes))


def test_a_sibling_the_delivery_does_not_name_stays_open_and_is_offered_next(tmp_path, candidates) -> None:
    """The live case: the second email opened before the first row's claim, never claimed itself.
    FALSIFIER: close every unclaimed row of the conversation opened before the claim on the first row's delivery
    (the cover this replaces) and the second request is closed unanswered, never offered."""
    broker, box, path, first, (second,) = _conversation(tmp_path, 1)
    assert _offered(candidates, path) == [first]  # one row of a conversation at a time: the second waits
    _reply(broker, box, first)
    assert _row(path, first)["closed_why"] == "handover_delivered"
    assert _row(path, second)["closed_at"] is None
    assert _offered(candidates, path) == [second]
    assert broker.handle({"action": "handover_row", "owed_id": second}, **ROOT)["row"]["id"] == second


def test_a_sibling_whose_own_ending_names_the_reply_is_closed_by_it(tmp_path, candidates) -> None:
    """The second email was answered by the first row's reply: once offered, its lead names that reply and the
    row closes as already answered. FALSIFIER: refuse a quiet ending for a reply sent before this row's claim
    and a request one reply answered is worked a second time."""
    broker, box, path, first, (second,) = _conversation(tmp_path, 1)
    reply = _reply(broker, box, first)
    broker.handle({"action": "handover_row", "owed_id": second}, **ROOT)  # offered, and its lead given it
    assert _quiet(broker, second, reply["id"]) == {"ok": True, "delivered": True}
    assert _row(path, second)["closed_why"] == "handover_already_answered"
    assert _offered(candidates, path) == []


def test_a_sibling_opened_after_the_claim_stays_open_and_is_offered_next(tmp_path, candidates) -> None:
    """FALSIFIER: close every open sibling on a delivery, whenever it opened, and the later email is lost too."""
    broker, box, path, first, (second,) = _conversation(tmp_path, 1, after_claim=True)
    _reply(broker, box, first)
    assert _row(path, second)["closed_at"] is None
    assert _offered(candidates, path) == [second]


def test_of_three_rows_only_the_one_named_closes_and_the_third_is_offered_after_it(tmp_path, candidates) -> None:
    """Three requests in one conversation: the first delivered, the second named as answered by its reply, the
    third not. FALSIFIER: close the conversation's other rows with the one named, or offer every row of a
    conversation at once, and the third request is closed unanswered or worked beside the second."""
    broker, box, path, first, (second, third) = _conversation(tmp_path, 2)
    reply = _reply(broker, box, first)
    assert _row(path, second)["closed_at"] is None and _row(path, third)["closed_at"] is None
    assert _offered(candidates, path) == [second]
    broker.handle({"action": "handover_row", "owed_id": second}, **ROOT)
    assert _quiet(broker, second, reply["id"]) == {"ok": True, "delivered": True}
    assert _row(path, third)["closed_at"] is None
    assert _offered(candidates, path) == [third]


def test_a_reply_sent_before_the_siblings_email_cannot_end_it(tmp_path, candidates) -> None:
    """The unseen variation: the sibling is named as answered by a reply its lead could not have written for it,
    one the mailbox sent before that email arrived. FALSIFIER: confirm the named reply by the thread alone, not by
    when it was sent against the row's own email, and a request is closed by an answer to another."""
    broker, box, path, first, _ = _conversation(tmp_path, 0)
    early = _reply(broker, box, first, minutes=35)
    late = _mail(box, 7, FIRM, _received() + timedelta(minutes=50))
    second = _open(path, late["id"])
    _set(path, second, created_at=_stamp(50))
    assert _offered(candidates, path) == [second]
    broker.handle({"action": "handover_row", "owed_id": second}, **ROOT)
    assert _quiet(broker, second, early["id"]) == {"ok": False, "error": "not_answered"}
    assert _row(path, second)["closed_at"] is None
    assert _offered(candidates, path) == [second]

