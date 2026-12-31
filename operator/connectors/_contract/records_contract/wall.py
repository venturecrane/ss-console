"""The privilege wall on an email's parties, decided by addresses alone: one copy for every reader.

Mail between the client and the firm, and mail between the firm's own people, is attorney-client
communication or firm work product. It is identified by ADDRESSES (the firm's authored domains, the
client's address on the matter, a consumer mailbox's domain), never by a model reading it. The demand kind
walls a saved ``.msg`` by its parties (``tasks/demand/pull.py``) and a printed email by its header lines
(``printed_email_wall``), after extraction and again after transcription; the law pack's demand kind walls a
transcribed page the same way (``packs/law_ca/chronology``). Moved here from ``tasks/demand/pull.py`` (2026-12-09)
so the pack, which may import only this contract and the standard library, applies the same rule; pull.py
imports it back unchanged.
"""

from __future__ import annotations

import re

_ADDR = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_HEADER = re.compile(r"(?im)^\s*(from|to|cc|sent|subject)\s*:")


def addresses(raw: object) -> list[str]:
    """Every email address in ``raw``, lower-cased, in order."""
    return [a.lower() for a in _ADDR.findall(str(raw or ""))]


def wall_reason(
    sender: str,
    recipients: list[str],
    firm_domains: tuple[str, ...],
    client: set[str],
    consumer_domains: tuple[str, ...] = (),
) -> str | None:
    """Why an email is held out, or None. Decided by addresses alone.

    Measured on a live 108-email matter (2026-10-06, read-only): the first,
    fail-closed version held out 97, including mail with a claims
    administrator, a medical provider and a transport vendor on it, because a
    business party copied on a client's or an Exchange-internal message was
    walled with it. A third party on the thread is not attorney-client
    communication, and carrier and provider mail is the record a demand is
    built from. So:

    * ANY business party (not the firm, not a personal mailbox) on the message:
      KEPT;
    * otherwise, the firm and a personal mailbox (the client's known address,
      or any consumer mailbox) on the same message: walled;
    * otherwise firm-only mail, counting a sender with no parseable address as
      the firm's own (Exchange writes internal senders as a name or an X.500
      path, never an SMTP address): walled as firm internal;
    * nothing parseable at all: walled (it cannot be placed)."""

    def is_firm(a: str) -> bool:
        return a.rsplit("@", 1)[-1] in firm_domains

    def is_personal(a: str) -> bool:
        return a in client or a.rsplit("@", 1)[-1] in consumer_domains

    sender = sender.lower()
    parties = [x.lower() for x in [sender, *recipients] if x]
    if any(not is_firm(x) and not is_personal(x) for x in parties):
        return None
    if not parties:
        return "sender and recipients unreadable"
    firm_side = not sender or any(is_firm(x) for x in parties)
    if firm_side and any(is_personal(x) for x in parties):
        return "between the firm and the client or a personal mailbox"
    if firm_side:
        return "firm internal"
    return None


def header_line(text: str, field: str) -> str:
    """The value of the first ``<field>:`` line in ``text``, or ""."""
    m = re.search(rf"(?im)^\s*{field}\s*:(.*)$", text)
    return m.group(1) if m else ""


def printed_email_wall(
    text: str, firm_domains: tuple[str, ...], consumer_domains: tuple[str, ...], client: set[str]
) -> str | None:
    """A printed email gets the same wall as a ``.msg``. It is recognized by
    the Outlook header shape (From, Sent, To and Subject lines, all four, in
    its first 3,000 characters) AND an email address on its From or To line.
    A fax cover sheet (TO:/FROM:/RE:) has neither, and a provider's or
    carrier's cover is a record, not correspondence (review of #3074)."""
    head = text[:3000]
    if not {"from", "sent", "to", "subject"} <= {m.group(1).lower() for m in _HEADER.finditer(head)}:
        return None
    if "@" not in header_line(head, "from") + header_line(head, "to"):
        return None
    sender = next(iter(addresses(header_line(head, "from"))), "")
    rcpt = addresses(header_line(head, "to")) + addresses(header_line(head, "cc"))
    return wall_reason(sender, rcpt, firm_domains, client, consumer_domains)


__all__ = ["addresses", "header_line", "printed_email_wall", "wall_reason"]
