"""One shape for every provider's email, so nothing past the gate knows which provider it came from.

AgentMail's payload is read into it here. Microsoft's is put into it by the seat's own poller, and only checked here.
A payload that cannot be read is None, never a guess, and a missing field is empty. Only the code that sends a reply
reads ``provider_refs``."""

from collections.abc import Callable
from dataclasses import dataclass, field
from email.utils import parseaddr

from shared import automatic_mail


PROVIDER_AGENTMAIL = "agentmail"
PROVIDER_MSGRAPH = "msgraph"


@dataclass(frozen=True)
class InboundMessage:
    """One email. ``from_addr``, ``to`` and ``cc`` are bare lower-case addresses.

    ``reply_text`` is the sender's own words with the quoted history taken off by the provider. The fields that
    :meth:`to_dict` leaves out are for code and never reach the model."""

    provider: str
    mailbox: str
    message_id: str
    thread_ref: str | None
    from_addr: str
    to: list[str]
    cc: list[str]
    subject: str
    body_text: str
    received_at: str
    provider_refs: dict
    reply_text: str = field(default="", repr=False)
    auto_submitted: bool = False
    #: A machine sent it, by its own headers (``shared/automatic_mail.py``).
    automatic: bool = False
    #: The ids it answers, on AgentMail. Microsoft's poller has looked its own up already: ``answers_own_mail``.
    reply_to: tuple[str, ...] = field(default=(), repr=False)
    answers_own_mail: bool = False
    has_attachments: bool = False
    #: Microsoft returned no headers, and the email is in a conversation this mailbox wrote into.
    headers_unread: bool = False
    #: Read only by ``sender_auth``.
    authentication_results: dict | None = field(default=None, repr=False)

    @property
    def provider_new_text(self) -> str:
        """What the provider itself says is new. Empty for Microsoft, where the poller cut ``reply_text`` from this same body."""
        return self.reply_text if self.provider == PROVIDER_AGENTMAIL else ""

    def to_dict(self) -> dict:
        """The fields that ride on the dispatch."""
        return {
            "provider": self.provider,
            "mailbox": self.mailbox,
            "message_id": self.message_id,
            "thread_ref": self.thread_ref,
            "from_addr": self.from_addr,
            "to": list(self.to),
            "cc": list(self.cc),
            "subject": self.subject,
            "body_text": self.body_text,
            "received_at": self.received_at,
            "provider_refs": dict(self.provider_refs),
        }


def _bare_address(raw: object) -> str:
    """One address, from text or a mapping that carries it, bare and lower-case; else ``""``."""
    if isinstance(raw, str):
        return parseaddr(raw)[1].strip().lower()
    if isinstance(raw, dict):
        for key in ("address", "email", "emailAddress"):
            v = raw.get(key)
            if isinstance(v, dict):
                v = v.get("address") or v.get("email")
            if isinstance(v, str) and v.strip():
                return parseaddr(v)[1].strip().lower()
    return ""


def _address_list(raw: object) -> list[str]:
    """Every real address in a ``to`` or ``cc``, whether a list or one string."""
    if isinstance(raw, list):
        out = [_bare_address(item) for item in raw]
        return [a for a in out if a and "@" in a]
    if isinstance(raw, str):
        a = _bare_address(raw)
        return [a] if a and "@" in a else []
    return []


def _str_or_empty(raw: object) -> str:
    return raw.strip() if isinstance(raw, str) else ""


def _auto_submitted(headers: object) -> bool:
    """Whether an ``Auto-Submitted`` header says anything but ``no``: an out-of-office or the like."""
    values: list[object] = []
    if isinstance(headers, dict):
        values = [v for k, v in headers.items() if isinstance(k, str) and k.lower() == "auto-submitted"]
    elif isinstance(headers, list):
        for pair in headers:
            if isinstance(pair, dict) and str(pair.get("name", "")).lower() == "auto-submitted":
                values.append(pair.get("value"))
    for value in values:
        if isinstance(value, list):
            value = value[0] if value else ""
        if isinstance(value, str) and value.strip() and value.strip().lower() != "no":
            return True
    return False


def _authentication_results(msg: dict) -> dict | None:
    """AgentMail's verdicts. None means the payload did not say, and they may be read from the vendor; ``{}`` means there are
    none, which is a refusal. A value that is not a mapping was said and is unusable, so it is ``{}``."""
    if "authentication_results" not in msg:
        return None
    raw = msg.get("authentication_results")
    return dict(raw) if isinstance(raw, dict) else {}


def _first_present(msg: dict, *keys: str) -> str:
    for key in keys:
        v = msg.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def _agentmail_reply_to(msg: dict) -> tuple[str, ...]:
    """The ids this email says it answers, from its header and from AgentMail's own field."""
    ids = automatic_mail.reply_to(msg.get("headers"))
    ids += [i for i in automatic_mail.reply_to({"In-Reply-To": msg.get("in_reply_to")}) if i not in ids]
    return tuple(ids)


def _agentmail_message_block(payload: dict) -> dict | None:
    """The email in the payload: under ``message``, or under ``data`` as the Svix envelope puts it."""
    msg = payload.get("message")
    if isinstance(msg, dict):
        return msg
    data = payload.get("data")
    if isinstance(data, dict):
        cand = data.get("message")
        return cand if isinstance(cand, dict) else data
    return None


def _normalize_agentmail(payload: dict) -> InboundMessage | None:
    if not isinstance(payload, dict):
        return None
    msg = _agentmail_message_block(payload)
    if msg is None:
        return None

    from_addr = _bare_address(msg.get("from"))
    message_id = _str_or_empty(msg.get("message_id"))
    inbox_id = _str_or_empty(msg.get("inbox_id"))
    thread_ref = _first_present(msg, "thread_id", "conversation_id", "thread_ref") or None
    provider_refs = {"inbox_id": inbox_id, "message_id": message_id}
    if thread_ref:
        provider_refs["thread_id"] = thread_ref
    # AgentMail's message_id IS the RFC 2822 Message-ID ("<...@...>"): carry it
    # as the internet_message_id every request kind keys its task on, as Graph
    # does. Without it no emailed request could queue on an AgentMail seat.
    if "@" in message_id:
        provider_refs["internet_message_id"] = message_id

    return InboundMessage(
        provider=PROVIDER_AGENTMAIL,
        mailbox=inbox_id,
        message_id=message_id,
        thread_ref=thread_ref,
        from_addr=from_addr,
        to=_address_list(msg.get("to")),
        cc=_address_list(msg.get("cc")),
        subject=_str_or_empty(msg.get("subject")),
        body_text=_first_present(msg, "text", "body", "body_plain", "content"),
        received_at=_first_present(msg, "received_at", "timestamp", "created_at", "date"),
        provider_refs=provider_refs,
        # Never ``text`` instead: that carries the quoted email, which must not read as the sender's answer.
        reply_text=_str_or_empty(msg.get("extracted_text")),
        auto_submitted=_auto_submitted(msg.get("headers")),
        automatic=automatic_mail.is_automatic(msg.get("headers")),
        reply_to=_agentmail_reply_to(msg),
        has_attachments=bool(msg.get("attachments")),
        authentication_results=_authentication_results(msg),
    )


def _msgraph_dto_block(payload: dict) -> dict | None:
    """The poller's email, at the top or one level down."""
    for candidate in (
        payload,
        payload.get("inbound_message"),
        payload.get("message"),
        payload.get("data"),
    ):
        if isinstance(candidate, dict) and ("from_addr" in candidate or "message_id" in candidate):
            return candidate
    return None


def _normalize_msgraph(payload: dict) -> InboundMessage | None:
    """The poller's email, checked: without a provider, a message id and a sender it is malformed."""
    if not isinstance(payload, dict):
        return None
    block = _msgraph_dto_block(payload)
    if block is None:
        return None

    if block.get("provider") != PROVIDER_MSGRAPH:
        return None
    message_id = _str_or_empty(block.get("message_id"))
    from_addr = _bare_address(block.get("from_addr"))
    if not message_id or not from_addr:
        return None

    thread_ref = block.get("thread_ref")
    thread_ref = thread_ref.strip() if isinstance(thread_ref, str) and thread_ref.strip() else None
    refs = block.get("provider_refs")
    provider_refs = dict(refs) if isinstance(refs, dict) else {}

    return InboundMessage(
        provider=PROVIDER_MSGRAPH,
        mailbox=_str_or_empty(block.get("mailbox")),
        message_id=message_id,
        thread_ref=thread_ref,
        from_addr=from_addr,
        to=_address_list(block.get("to")),
        cc=_address_list(block.get("cc")),
        subject=_str_or_empty(block.get("subject")),
        body_text=_str_or_empty(block.get("body_text")),
        received_at=_str_or_empty(block.get("received_at")),
        provider_refs=provider_refs,
        reply_text=_str_or_empty(block.get("reply_text")),
        auto_submitted=block.get("auto_submitted") is True,
        automatic=block.get("automatic") is True,
        answers_own_mail=block.get("answers_own_mail") is True,
        has_attachments=block.get("has_attachments") is True,
        headers_unread=block.get("headers_unread") is True,
    )


NORMALIZERS: dict[str, Callable[[dict], InboundMessage | None]] = {
    PROVIDER_AGENTMAIL: _normalize_agentmail,
    PROVIDER_MSGRAPH: _normalize_msgraph,
}


def normalize_inbound(source: str, payload: dict) -> InboundMessage | None:
    """``payload`` as one email, or None for an unknown source or an unreadable payload. Never raises."""
    normalizer = NORMALIZERS.get(source)
    if normalizer is None:
        return None
    try:
        return normalizer(payload)
    except Exception:  # noqa: BLE001 - a message it cannot read has no sender, and is fenced
        return None


__all__ = [
    "NORMALIZERS",
    "PROVIDER_AGENTMAIL",
    "PROVIDER_MSGRAPH",
    "InboundMessage",
    "normalize_inbound",
]
