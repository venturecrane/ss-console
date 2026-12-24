"""The seat's safeguards, asked before the control takes an email up and before it offers work. Each is the seat's own,
read where it is kept today and never copied: the hard stop (``shared.cost_breaker``), the day's cap on emails
(``safety.sticky_stop.inbound_daily_cap``) and who may ask for work (a Named Administrator whom the broker's reply
policy lets be answered, both from customer.yaml).

The cap counts requests, polled mail like any other, and stops a new one before its words are read, which costs money.
An email in the conversation of work already open passes it: the work would not see it otherwise.

What a firm may ask for in a cycle (its allowance) is NOT here. A seat whose authored limits go on past it is stopped
by none today, on the older path either (workspace_broker/job_measures.py ``lifted``); one that would be stopped is
refused the switch (``ready_seat``), because an allowance is counted by kind of document and no record says its kind.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from control import live
from control.coordinator import limits, schema
from control.coordinator.facts import Work
from control.ports import PortFailed

HARD_STOP, DAILY_CAP, MAY_NOT_ASK = "hard_stop", "inbound_daily_cap", "may_not_ask"
DAY_S = 86400.0

#: The requests opened by an email on the day this one was, before it. Automatic mail is no request.
_BEFORE = """
SELECT count(*) FROM requests r JOIN requests own ON own.id = ?
WHERE r.n < own.n AND r.origin = 'email' AND r.why IS NOT 'not_a_request' AND r.opened_at >= ?
"""
_LISTED = (
    "SELECT r.id, r.opened_at, r.control, e.conversation_id FROM request_emails e "
    "JOIN requests r ON r.id = e.request_id WHERE e.graph_id = ?"
)
_OPENED = "SELECT id, opened_at, control FROM requests WHERE id = ?"
#: The open request of the email's own conversation.
_MAY_JOIN = """
SELECT 1 FROM requests r JOIN request_conversations c ON c.request_id = r.id
WHERE r.id <> ? AND r.control = ? AND r.state IN (?, ?, ?, ?) AND c.conversation_id = ?
"""
#: The states, past listing, in which a request still takes an email.
_TAKES_MAIL = tuple(s for s in limits.JOINABLE if s != limits.LISTED)


@dataclass(frozen=True)
class SeatChecks:
    store: Path
    stopped: Callable[[], bool]
    cap: Callable[[], int]
    may_ask: Callable[[str], bool]

    def listing(self, message_id: str, sender: str) -> str:
        if self._stopped():
            return HARD_STOP
        with self._store() as conn:
            own = conn.execute(_LISTED, (message_id,)).fetchone()
            if own is None or not self._over(conn, own):
                return ""
            near = (own["id"], own["control"], *_TAKES_MAIL, own["conversation_id"])
            return "" if conn.execute(_MAY_JOIN, near).fetchone() else DAILY_CAP

    def offering(self, work: Work) -> str:
        if self._stopped():
            return HARD_STOP
        if work.origin == limits.CORRECTION:  # SMD's own word on delivered work: nobody at the firm asks
            return ""
        if not all(map(self._may, work.senders)):
            return MAY_NOT_ASK
        with self._store() as conn:
            return DAILY_CAP if self._over(conn, conn.execute(_OPENED, (work.request_id,)).fetchone()) else ""

    def _stopped(self) -> bool:
        try:
            return self.stopped()
        except Exception:  # noqa: BLE001 - a stop that cannot be read is asked again, never passed over
            raise PortFailed("stop_unreadable") from None

    def _may(self, sender: str) -> bool:
        try:
            return self.may_ask(sender)
        except Exception:  # noqa: BLE001 - a policy that cannot be read is asked again, never passed over
            raise PortFailed("policy_unreadable") from None

    def _over(self, conn: sqlite3.Connection, own: sqlite3.Row) -> bool:
        midnight = own["opened_at"] // DAY_S * DAY_S
        return conn.execute(_BEFORE, (own["id"], midnight)).fetchone()[0] >= self.cap()

    @contextmanager
    def _store(self) -> Iterator[sqlite3.Connection]:
        try:
            conn = schema.connect_read_only(self.store)
            try:
                yield conn
            finally:
                conn.close()
        except sqlite3.Error:
            raise PortFailed("count_unreadable") from None


def on_the_seat(store: Path, customer: Path) -> SeatChecks:
    from shared import cost_breaker, gate_inbound_cap
    from shared.customer_config import CustomerConfig
    from shared.sticky_stop import StickyStopLevel

    def stopped() -> bool:
        level = cost_breaker.read_level()
        if level == "unknown":
            raise PortFailed("stop_unreadable")
        return level == StickyStopLevel.HARD_STOP.value

    def may_ask(sender: str) -> bool:
        live.join_broker()
        from workspace_broker.recipient_policy import authored_policy

        asks = CustomerConfig.from_volume(str(customer)).sender_is_admin(sender)
        return asks and authored_policy(customer).allows_reply_to(sender)

    return SeatChecks(store, stopped, gate_inbound_cap.default_cap_resolver, may_ask)


__all__ = ["DAILY_CAP", "HARD_STOP", "MAY_NOT_ASK", "SeatChecks", "on_the_seat"]
