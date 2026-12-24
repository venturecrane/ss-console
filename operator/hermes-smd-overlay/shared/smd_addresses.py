"""SMD's own mail addresses, and who a promise is owed to: one home, read by the seat and by the broker.

``OPS_REPLY_DOMAINS`` is the two mail domains SMD writes from (ss-console#2546; ``smdurgan.com`` because
``team@smd.services`` is an alias of that mailbox and a reply sent from the bare mailbox carries the bare address).
It mirrors ``OPS_REPLY_DOMAINS`` in ss-console ``src/lib/operator/customer-yaml/sections-scope.ts``; the two must
move together or an authored value would pass the console and be dropped here.

:func:`owed_to` is the one rule for who a reply that promises a follow-up leaves waiting: anyone but SMD. SMD
writing in to a seat is not a firm person waiting, so neither the seat's owed row (``smd_owed.owe_reply``) nor the
broker's (``workspace_broker/promise_owed.py``) is written for a reply to it.

Stdlib only: the broker image copies this file beside its other overlay readers (``operator/templates/Dockerfile``).
"""

from __future__ import annotations

OPS_REPLY_DOMAINS: frozenset[str] = frozenset({"smd.services", "smdurgan.com"})


def is_smd_address(value: object) -> bool:
    """True iff ``value`` is one address on :data:`OPS_REPLY_DOMAINS`, normalized the way
    ``CustomerConfig.ops_reply_from`` normalizes it. Read to decide, never sent."""
    if not isinstance(value, str):
        return False
    norm = value.strip().lower()
    if norm.count("@") != 1:
        return False
    local, _, domain = norm.partition("@")
    return bool(local) and domain in OPS_REPLY_DOMAINS


def owed_to(recipient: object) -> bool:
    """Whether a promising reply to ``recipient`` leaves someone waiting whom SMD owes: anyone not at SMD. An
    unknown recipient (None, "") is owed: a promise nobody can show was SMD's own is backed."""
    return not is_smd_address(recipient)


__all__ = ["OPS_REPLY_DOMAINS", "is_smd_address", "owed_to"]
