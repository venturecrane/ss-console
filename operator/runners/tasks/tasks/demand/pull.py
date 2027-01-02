"""`pull`: the matter's documents onto the task's disk, email bodies included, with
the privilege wall applied by sender and recipient before anything is read. $0.

Three things the chronology pull does not do, each from the 2026-09-24 incident:

* **Email bodies.** Carrier letters often sit only in the body of an email
  (``.msg``); the stock pull took attachments and skipped bodies. Every kept
  email becomes a document of its own (``Email: <subject>``), and its
  attachments are documents too, deduplicated by content against the pull.
* **The privilege wall is structural.** Mail between the client and the firm,
  and mail between the firm's own people, is attorney-client communication or
  firm work product. It is identified by ADDRESSES (the firm's authored
  domains, the client's address on the matter), never by a model reading it,
  and none of it reaches a prompt. It is kept on disk as HELD-OUT text so the
  drafting gate can prove the draft does not quote it. The digest prompt's own
  privilege rule stays as a second layer.
* **Everything the firm filed is a candidate.** Correspondence folders are
  pulled (that is where the carrier writes); only the authored folder and
  name exclusions (vendor chronologies, the Operator's own prior output) and
  the wall subtract.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from records_contract import wall as contract_wall


ATTACH_MIN_BYTES = 20_000  # signature images and logos


# ---- the wall ------------------------------------------------------------------
# The wall itself (addresses, ``wall_reason``, the printed email's header lines)
# lives in the records contract, so the law pack's demand kind applies the same
# rule (``records_contract/wall.py``); the names below are what this kind's
# callers and tests reach it by.
addresses = contract_wall.addresses


# ``party_text`` (a From/To/Cc value as a reader sees it, an X500 address named
# as internal) lives with the one email reader, ``smokeball_connector.msg_read``.


def head_parties(msg: dict[str, Any]) -> tuple[str, str]:
    """(From, To) for an email's text head: the displayed parties, or the bare
    addresses for a message read without them."""
    sender = str(msg.get("from_display") or msg.get("sender") or "")
    to = str(msg.get("to_display") or ", ".join(msg.get("recipients") or []))
    return sender, to


# ---- emails ----------------------------------------------------------------------
def _open_msg(path: Path) -> dict[str, Any] | None:
    """The email's fields, or None when it cannot be read. The connector's
    reader (``smokeball_connector.msg_read``, the one reader of a saved email)
    retries a body stored in a legacy code page in cp1252 (cp1252 curly quotes,
    read live 2026-10-06 on a trial matter)."""
    from smokeball_connector.msg_read import open_msg, party_text

    try:
        m = open_msg(str(path))
    except Exception:  # noqa: BLE001 - an unreadable container is reported by name, never guessed at
        return None
    return {
        "subject": m.subject[:200],
        "sender": (addresses(m.sender) or [""])[0],
        "recipients": addresses(m.to) + addresses(m.cc) + addresses(m.bcc),
        "from_display": party_text(m.sender),
        "to_display": "; ".join(p for p in map(party_text, (m.to, m.cc, m.bcc)) if p),
        "date": m.date,
        "body": m.body,
        "attachments": [(a.name, a.data) for a in m.attachments if isinstance(a.data, bytes)],
        "unread": [a.name for a in m.attachments if not isinstance(a.data, bytes)],
    }
