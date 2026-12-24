"""One seat's own settings, as the Coordinator is given them: its firm, its checks, and how its mail is read."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from control import live
from control.coordinator import schema
from control.coordinator.coordinator import Coordinator
from control.coordinator.facts import Reading
from control.intake.facts import Firm
from control.live import before_offer, switch
from control.live import mail as mailbox
from control.live.practice import Practice, start
from control.live.reasoner import MODEL_KEY
from control.ports import Answered, Ask, Mail, Message, PortFailed, Ports, PracticeSystem, Reasoner

if TYPE_CHECKING:
    from control.live.switch import Reader
    from control.workspace.wiring import Profile

#: The one test of whether a program sent an email, given its headers. The second is what stands in its place until
#: the first is in the tree; whoever brings the first in deletes the second.
_SENT_BY_A_PROGRAM = (("shared.automatic_mail", "is_automatic"), ("shared.inbound_message", "_auto_submitted"))
_FORWARD = ("fw:", "fwd:")


class SystemClock:
    def now(self) -> float:
        return time.time()

    def advance(self, seconds: float) -> None:
        time.sleep(seconds)


class ReadsNothing:
    """For a command, which sorts no mail: only the loop asks a model anything."""

    def start(self, ask: Ask) -> str:
        raise PortFailed("read_by_the_loop")

    def result(self, handle: str) -> Answered | None:
        raise PortFailed("read_by_the_loop")


def split(text: str) -> tuple[str | None, str]:
    """The sender's own words, and what they stand above."""
    from shared.reply_text import strip_quoted_reply

    whole = text.replace("\r\n", "\n")
    own = strip_quoted_reply(whole)
    return own, whole[whole.find(own) + len(own) :].strip()


def automatic(_email: Message, headers: Mapping[str, str] | None) -> bool:
    """The seat's own test, the router's too: no rule of it is kept here."""
    for module, name in _SENT_BY_A_PROGRAM:
        if importlib.util.find_spec(module) is not None:
            return bool(getattr(importlib.import_module(module), name)(dict(headers or {})))
    raise PortFailed("no_test_of_automatic_mail")


def firm(config: Any, by: Reader | None) -> Firm:
    from shared.smd_addresses import OPS_REPLY_DOMAINS, is_smd_address

    people = [*config.inbound_roster, *config.admins]
    # Where everyone the seat works for is SMD's, SMD is the client, and its people's mail is work.
    ours = all(is_smd_address(p if not p.startswith("@") else f"anyone{p}") for p in people)
    return Firm(
        roster=tuple(config.inbound_roster),
        admins=tuple(config.admins),
        smd_domains=() if ours else tuple(sorted(OPS_REPLY_DOMAINS)),
        acts=(),
        kept=(),
        read_usd=by.usd if by else 0.0,
        model_key=MODEL_KEY,
    )


def answers_operator(ask: mailbox.Broker, box: Mail) -> Any:
    """Whether the older path waits to hear on something from this person, in a thread the Operator has written in."""

    def waits(email: Message) -> bool:
        if not any(m.ours and m.received_at < email.received_at for m in box.incoming(email.conversation_id)):
            return False
        return ask("answered", graph_id=email.message_id, sender=email.sender)["waiting"]

    return waits


def matters(store: Path, near: tuple[str, ...] = ()) -> Any:
    """Where a file that this process has not met may be: on the matter it was filed to, or one of an open request."""

    def find(file_id: str) -> Iterator[str]:
        yield from near
        try:
            conn = schema.connect_read_only(store)
        except sqlite3.Error:
            return
        try:
            found = conn.execute(
                "SELECT r.id, r.matter_id, r.follows, s.manifest_json, EXISTS (SELECT 1 FROM request_filings f "
                "WHERE f.request_id IN (r.id, r.follows) AND f.file_id = ?) AS holds FROM requests r "
                "LEFT JOIN request_results s ON s.request_id = r.id "
                "WHERE r.state <> 'closed' OR holds ORDER BY holds DESC, r.n DESC",
                (file_id,),
            ).fetchall()
        finally:
            conn.close()
        for r in found:
            manifest = json.loads(r["manifest_json"] or "{}")
            yield from (str(i.get("matter_id") or "") for i in manifest.get("items") or [] if _names(i, file_id))
            yield r["matter_id"]
            yield str(manifest.get("matter_id") or "")

    return find


def _names(item: dict[str, Any], file_id: str) -> bool:
    return not item.get("revises") or item["revises"] == file_id


@dataclass
class Seat:
    """The control on this seat."""

    home: Path
    mail: mailbox.LiveMail
    practice: Practice
    reading: Reading
    reasoner: Reasoner
    #: The firm's User Profile; None until this seat keeps one.
    profile: Profile | None = None

    @property
    def store(self) -> Path:
        return live.store(self.home)

    def coordinator(self) -> Coordinator:
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        ports = Ports(cast(PracticeSystem, self.practice), self.mail, self.reasoner, SystemClock())
        return Coordinator(self.store, live.spool(self.home), ports, self.reading)


def open_seat(reasoner: Reasoner | None = None, by: Reader | None = None, near: tuple[str, ...] = ()) -> Seat:
    """Built from the seat's own files and environment; raises when one it needs is not there.
    ``near``: matters the caller names, looked on first for a file."""
    from shared import seat_layout
    from shared.customer_config import CustomerConfig
    from shared.logic_in_code import live_path

    at, customer = live.home(), live_path()
    ask = mailbox.broker(mailbox.socket())
    box = mailbox.LiveMail(ask)
    reading = Reading(
        firm=firm(CustomerConfig.from_volume(customer), by),
        checks=before_offer.on_the_seat(live.store(at), Path(customer)),
        is_automatic=automatic,
        # On this mail path the sender is the tenant's to vouch for (shared/sender_auth.py says the same of it).
        authenticated=lambda _email, _headers: True,
        split=split,
        is_forward=lambda email: email.subject.strip().casefold().startswith(_FORWARD),
        answers_operator=answers_operator(ask, box),
        request_usd=switch.read().request_usd,
    )
    practice = Practice(start(seat_layout.SMOKEBALL_PYTHON), matters(live.store(at), near))
    return Seat(at, box, practice, reading, reasoner or ReadsNothing())


__all__ = [
    "ReadsNothing",
    "Seat",
    "SystemClock",
    "answers_operator",
    "automatic",
    "firm",
    "matters",
    "open_seat",
    "split",
]
