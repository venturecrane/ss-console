"""Work-health items for a firm person whose reply told them the Operator could not do it.

Pure: rows and a clock in, items out.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from bin.lib.work_health import Config, Item, card_id, hhmm, item, meta, parse_ts, stamped


def _is_smd_address(value: object) -> bool:
    """The heartbeat's ``_is_smd_address``, the one test of SMD's own addresses
    (its domains live in ``shared.customer_config``), read from this repo when
    Core and the overlay are not installed in this interpreter."""
    operator = Path(__file__).resolve().parents[2]
    for home in (str(operator), str(operator / "hermes-smd-overlay")):
        if home not in sys.path:
            sys.path.append(home)  # appended: an installed copy still wins
    from core.caretaker.heartbeat import _is_smd_address as test

    return test(value)


def could_not_items(
    seat: str,
    rows: list[dict],
    cfg: Config,
    now: datetime,
    closed: Optional[set] = None,
    owed: frozenset = frozenset(),
    finished: Optional[dict[str, str]] = None,
) -> list[Item]:
    """A firm person's request whose reply told them the Operator could not do
    it (REPLY_SENT stamped ``could_not``, overlay ``shared/reply_could_not``):
    SMD owes the answer, so it stays listed until SMD closes its card in
    ``work-health-closed.yaml`` or it passes the request horizon. A LATER REPLY
    DOES NOT CLEAR IT (2026-11-19): the could-not reply is itself a reply, and
    the seat's next answer to anyone says nothing about this person. Work SMD
    owes after an our-side stop is NOT this line: the broker records it, and
    ``work_health_owed.smd_owed_items`` lists it (owner's ruling, 2026-11-19).
    Since 2026-11-25 the reply plugin records such a reply as an owed item
    (``reply_not_fulfilled``); a request in ``owed`` (the request emails of
    the seat's open owed items) is listed there, once, and not here, and one
    the firm's workspace ended after the last such reply (``finished``, by the
    seat: the email and when) is not listed at all. This line stays the fallback
    for a reply whose owed record did not land."""
    first_seen: dict[str, datetime] = {}
    declined: dict[str, tuple[datetime, str]] = {}
    last: dict[str, datetime] = {}
    for ts, row in stamped(rows):
        md = meta(row)
        vid = md.get("vendor_message_id") if row.get("action_type") == "INBOUND_RECEIVED" else None
        if isinstance(vid, str) and vid and md.get("trust_class") == "internal":
            first_seen.setdefault(vid, ts)
        to = md.get("in_reply_to")
        code = md.get("could_not")
        if row.get("action_type") == "REPLY_SENT" and isinstance(to, str) and isinstance(code, str) and code:
            # A reply to SMD's own address is SMD writing in, not a firm
            # person owed an answer (the heartbeat's own test of the address).
            if not _is_smd_address(md.get("recipient")):
                declined.setdefault(to, (ts, code))
                last[to] = ts
    horizon = now - timedelta(hours=cfg.request_horizon_hours)
    out: list[Item] = []
    for vid, (said_at, code) in declined.items():
        received = first_seen.get(vid)
        if received is None or received < horizon or vid in owed:
            continue
        ended = parse_ts((finished or {}).get(vid))
        if ended is not None and ended >= last[vid]:
            continue
        card = card_id(vid)
        if closed and (seat, card) in closed:
            continue
        out.append(
            item(
                seat,
                "could_not",
                card,
                said_at,
                f"A request received {hhmm(received)} (card {card}) was told at {hhmm(said_at)} that it could not "
                f"be done ({code}), and SMD owes the answer.",
                f"Answer the requester in that thread, then close card {card} in "
                "operator/contracts/work-health-closed.yaml.",
            )
        )
    return out
