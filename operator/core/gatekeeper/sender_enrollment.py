"""A person with an invite code joins the people a guide or demo seat answers: the agent's side.

It reads who is enrolled, asks the Broker to redeem or issue a code, and holds the fixed wording. The codes and the
decision are the Broker's (``core/gatekeeper/enrollment_store.py``), and the agent cannot write its list. The rules both
sides go by are in ``core/gatekeeper/enrollment_rules.py``, and callers here find them under this name too.

No code is ever logged, recorded or returned. One that arrives goes to the Broker and its email starts no turn; one
that is asked for is emailed by the Broker, and the agent hears only its id."""

from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
from pathlib import Path
from typing import Any

from core.gatekeeper.enrollment_rules import (
    BLOCK,
    CHAMPION_LABEL,
    CODE_PATTERN,
    FAILURE_OUTCOMES,
    KIND,
    KIND_CHAMPION,
    KIND_REPRESENTATIVE,
    NAME_MAX,
    NAME_PATTERN,
    ROLE,
    enabled_in,
    find_code,
    is_demo,
    kind_for,
    seat_allows,
    valid_name,
)

from shared import workspace_broker

__all__ = [
    "BLOCK",
    "CODE_PATTERN",
    "FAILURE_OUTCOMES",
    "KIND",
    "KIND_CHAMPION",
    "KIND_REPRESENTATIVE",
    "NAME_MAX",
    "NAME_PATTERN",
    "ROLE",
    "enabled_in",
    "enrolled",
    "find_code",
    "is_demo",
    "issue",
    "kind_for",
    "redeem",
    "seat_allows",
    "valid_name",
    "welcome_text",
]

logger = logging.getLogger(__name__)

ENROLLED_ENV = "SMD_SENDER_ENROLLMENT_ENROLLED"
DEFAULT_ENROLLED = "/opt/data/sender-enrollment/enrolled.json"
NAME_REFUSAL = (
    "Please give the person's name as plain text: letters, spaces, apostrophes, "
    "hyphens and periods only, on one line, no links or addresses, at most 60 characters."
)

#: A champion's emails a day, whatever the seat allows others.
CHAMPION_DAILY_LIMIT = 20

_WELCOME_BODY = (
    "{greeting}\n\n"
    "This address is now connected to the SMD Services product guide. Reply here, or "
    "write a new email to this address, with any question about the Operator. Each "
    "answer comes from the guide's product library and names the document and section "
    "it came from. You can also ask to practice a pitch.\n\n"
    "If you did not expect this message, tell SMD Services and we will disconnect this "
    "address.\n"
)

#: The demo seat's says the firm is fictional, so nobody takes its answers for a client's.
_DEMO_WELCOME_BODY = (
    "{greeting}\n\n"
    "This address is now connected to the SMD Services demo Operator. It works for a "
    "fictional law firm on fictional matters, and every reply comes from the product "
    "itself. Email it here the way a member of the firm would.\n\n"
    "If you did not expect this message, tell SMD Services and we will disconnect this "
    "address.\n"
)

#: Where the seat authors training. The Captain's approved words.
_TRAINING_WELCOME_BODY = (
    "{greeting}\n\n"
    "I'm the SMD Services guide. I'm here to help you understand how the Operator works, "
    "and to be useful to you while you're out talking to people about it.\n\n"
    "There's nothing to learn about using me. Just talk to me the way you'd talk to a "
    "colleague who knows the product well.\n\n"
    "A few things you can try:\n\n"
    "- Ask me anything about the Operator. What it does, how it fits into a business, how "
    "to explain it to someone.\n"
    '- Let me walk you through it. Say "start training" and I\'ll take you through it a '
    "piece at a time, with a little practice along the way.\n"
    "- Practice a conversation. I'll play a business owner with questions and doubts, then "
    "tell you how it went.\n"
    "- Keep your notes and leads with me. Tell me who you met and what they said, and ask "
    "for it back whenever you need it.\n"
    '- Have me remind you. "Remind me Thursday at 4 to call them back" is all it takes.\n'
    "- Get ready for a meeting, or follow up after one. I'll pull together what you've told "
    "me, or draft a follow-up for you to send.\n\n"
    "Start wherever you like. If you're not sure, just say hello and tell me what you're "
    "working on.\n"
)


#: A champion's says nothing of practice, training or notes, which they do not get.
_CHAMPION_WELCOME_BODY = (
    "{greeting}\n\n"
    "This address is now connected to the SMD Services product guide. Ask it what an "
    "Operator can take on for your kind of business, for its staff and for its customers, "
    "and for help making the case inside your business. Each answer names the library "
    "document and section it came from.\n\n"
    "What SMD would set up for your own business is a conversation with SMD Services, "
    "at team@smd.services.\n\n"
    "The email that carried your code is not answered as a question. Ask your first "
    "question in a reply to this email.\n\n"
    "If you did not expect this message, tell SMD Services and we will disconnect this "
    "address.\n"
)


def first_name(name: str | None) -> str | None:
    """The first word of the name an invite was issued for, when it is valid."""
    return name.split()[0] if valid_name(name) else None


NOTICE_SUBJECT = "Guide seat: a new person connected with an invite code"
DEMO_NOTICE_SUBJECT = "Demo seat: a new person connected with an invite code"
_NOTICE_BODY = (
    "{address} connected to the {what} seat {slug} with invite code {code_id}"
    "{named}.{labelled}\n\n"
    "They are now answered like a listed person on this seat. To disconnect them, run "
    "sender_enrollment_cli remove {address} on the seat.\n"
)


def _norm(value: Any) -> str:
    return unicodedata.normalize("NFC", value).strip().lower() if isinstance(value, str) else ""


def _path() -> Path:
    return Path(os.environ.get(ENROLLED_ENV) or DEFAULT_ENROLLED)


def enrolled() -> list[dict[str, str]]:
    """Every enrolled entry. Missing or unreadable is nobody (the closed
    direction: fewer people answered, never more)."""
    try:
        raw = json.loads(_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except Exception:  # noqa: BLE001 - unreadable lists nobody, and says so
        logger.warning("sender_enrollment: enrolled list unreadable; nobody enrolled is answered")
        return []
    entries = raw.get("enrolled") if isinstance(raw, dict) else None
    if not isinstance(entries, list):
        return []
    return [e for e in entries if isinstance(e, dict) and _norm(e.get("address"))]


def enrolled_addresses() -> list[str]:
    return sorted({_norm(e["address"]) for e in enrolled()})


def enrolled_label(address: Any) -> str | None:
    """The label of the code this enrolled person redeemed, or None."""
    wanted = _norm(address)
    for entry in enrolled():
        if _norm(entry.get("address")) == wanted:
            label = entry.get("label")
            return label if isinstance(label, str) else None
    return None


def is_champion(address: Any) -> bool:
    """Whether this address enrolled with a champion code, read live."""
    return bool(_norm(address)) and enrolled_label(address) == CHAMPION_LABEL


def daily_limit_for(address: Any, authored: int | None) -> int | None:
    """The day's limit for one sender: a champion's is at most
    :data:`CHAMPION_DAILY_LIMIT`; everyone else's is the authored one."""
    if not is_champion(address):
        return authored
    return CHAMPION_DAILY_LIMIT if authored is None else min(authored, CHAMPION_DAILY_LIMIT)


def enrolled_name(address: Any) -> str | None:
    """The name SMD issued this enrolled person's code for, re-validated, or None."""
    wanted = _norm(address)
    for entry in enrolled():
        if _norm(entry.get("address")) == wanted:
            name = entry.get("name")
            return name if valid_name(name) else None
    return None


def welcome_text(name: str | None, *, demo: bool = False, training: bool = False, champion: bool = False) -> str:
    """The fixed welcome for this seat and person."""
    if champion and not demo:
        return _CHAMPION_WELCOME_BODY.format(greeting=f"Hello {name}," if valid_name(name) else "Hello,")
    if demo:
        return _DEMO_WELCOME_BODY.format(greeting=f"Hello {name}," if valid_name(name) else "Hello,")
    if training:
        first = first_name(name)
        return _TRAINING_WELCOME_BODY.format(greeting=f"Hi {first}," if first else "Hi,")
    return _WELCOME_BODY.format(greeting=f"Hello {name}," if valid_name(name) else "Hello,")


def notice_subject(*, demo: bool = False) -> str:
    return DEMO_NOTICE_SUBJECT if demo else NOTICE_SUBJECT


_LABEL_SHAPE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}$")


def notice_text(
    *,
    address: str,
    slug: str,
    code_id: str,
    name: str | None,
    demo: bool = False,
    label: str | None = None,
) -> str:
    named = f", issued for {name}" if valid_name(name) else ""
    labelled = ""
    if isinstance(label, str) and _LABEL_SHAPE.match(label):
        labelled = f" The code's label is {label}."
        if label == CHAMPION_LABEL:
            labelled += " They are a client champion: the guide gives them product answers only."
    return _NOTICE_BODY.format(
        address=address,
        what="demo" if demo else "guide",
        slug=slug,
        code_id=code_id,
        named=named,
        labelled=labelled,
    )


def redeem(*, message_id: str, sender: str, code: str, authenticated: bool, auth_reason: str) -> dict:
    """Ask the broker to redeem one code. Raises on a transport fault."""
    return workspace_broker.request(
        {
            "action": "sender_enrollment_redeem",
            "payload": {
                "message_id": message_id,
                "sender": sender,
                "code": code,
                "authenticated": bool(authenticated),
                "auth_reason": auth_reason,
            },
        },
        timeout=25.0,
    )


def issue(
    *,
    message_id: str,
    admin: str,
    name: str,
    days: int,
    max_uses: int,
    kind: str = KIND_REPRESENTATIVE,
) -> dict:
    """Ask the broker to issue a code of ``kind`` for ``name`` and send it to
    ``admin``, in the thread of ``message_id``. Returns ``{code_id, sent}``;
    never the code."""
    return workspace_broker.request(
        {
            "action": "sender_enrollment_issue",
            "payload": {
                "message_id": message_id,
                "admin": admin,
                "name": name,
                "days": int(days),
                "max_uses": int(max_uses),
                "kind": KIND_CHAMPION if kind == KIND_CHAMPION else KIND_REPRESENTATIVE,
            },
        },
        timeout=25.0,
    )
