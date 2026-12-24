"""The mailbox, through the broker's socket: root on the seat holds no mail credential, and needs none.

A conversation is read once a tick (:meth:`LiveMail.fresh`). The Operator's own replies are not sent here: they go
out by its older path, are found there (``control_answered``), and are entered on the record as sent (``adopt``).
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from typing import Any

from control import live
from control.live import reply_files
from control.ports import FILES_REFUSED, OPERATOR_ANSWERED, Attachment, Message, PortFailed, Reply

SOCKET = "/run/smd-workspace-broker/broker.sock"
#: Above what the broker itself gives the mailbox to answer.
CALL_S = 120.0

#: The broker's refusals of a reply that mean something of their own (workspace_broker/control_operator.py).
_REFUSED = {"broker_FilesNotSent": FILES_REFUSED, "broker_AnsweredByOperator": OPERATOR_ANSWERED}

#: One verb and its arguments to the broker's answer; ``PortFailed`` when there is none, or it is a refusal.
Broker = Callable[..., dict[str, Any]]


def socket() -> str:
    from shared.workspace_broker import SOCKET_ENV

    return os.environ.get(SOCKET_ENV) or SOCKET


def broker(path: str, call_s: float = CALL_S) -> Broker:
    live.join_broker()
    from workspace_broker import broker_socket

    def call(verb: str, **said: Any) -> dict[str, Any]:
        try:
            got = json.loads(broker_socket.request(path, {"action": f"control_{verb}", **said}, timeout=call_s))
        except (OSError, ValueError):
            raise PortFailed("broker_unreached") from None
        if not isinstance(got, dict) or got.get("ok") is not True:
            raise PortFailed(f"broker_{(got if isinstance(got, dict) else {}).get('error') or 'refused'}")
        return got

    return call


def message(m: dict[str, Any]) -> Message:
    files = tuple(Attachment(**a) for a in m["attachments"])
    return Message(**{**m, "recipients": tuple(m["recipients"]), "attachments": files})


class LiveMail:
    def __init__(self, ask: Broker) -> None:
        self.ask = ask
        self._read: dict[str, list[Message]] = {}
        #: A request id to the sent id of the reply the Operator already sent for it.
        self.adopt: dict[str, str] = {}

    def fresh(self) -> None:
        self._read = {}

    def incoming(self, conversation_id: str | None = None) -> list[Message]:
        if not conversation_id:  # nothing on the seat reads the whole mailbox: the poller brings each new email
            raise PortFailed("one_conversation_at_a_time")
        if conversation_id not in self._read:
            got = self.ask("mail", conversation_id=conversation_id)
            self._read[conversation_id] = [message(m) for m in got["messages"]]
        return self._read[conversation_id]

    def headers(self, message_id: str) -> dict[str, str]:
        return self.ask("mail", graph_id=message_id)["headers"]

    def attachment(self, message_id: str, attachment_id: str, dest: str) -> dict[str, Any]:
        return {"ok": False, "error": "not_on_the_seat"}  # the workspace reads the files

    def send(self, reply: Reply) -> str:
        if sent_id := self.adopt.get(reply.request_id):
            return sent_id
        said: dict[str, Any] = {"request_id": reply.request_id, "graph_id": reply.in_reply_to, "text": reply.text}
        if reply.files:
            said["attachments"] = reply_files.spooled(reply.files, lambda payload: self.ask("file", payload=payload))
        (to,) = reply.to
        try:
            return self.ask("reply", **said, to=to, also=reply.also)["sent_id"]
        except PortFailed as exc:
            raise PortFailed(_REFUSED.get(exc.code, exc.code)) from None

    def sent_lookup(self, request_id: str) -> str | None:
        return self.adopt.get(request_id) or self.ask("sent", request_id=request_id)["sent_id"] or None

    def start_operator_turn(self, email: Message) -> None:
        """The poller forwards the email on its next round. One that the poller was already told the control answers
        for is past forwarding, and is woken again (driver_loop.py)."""
        was = self.ask("settle", graph_id=email.message_id, said="forward")["was"]
        if was in ("taken", "rewake"):
            self.ask("settle", graph_id=email.message_id, said="rewake")


__all__ = ["CALL_S", "SOCKET", "Broker", "LiveMail", "broker", "message", "socket"]
