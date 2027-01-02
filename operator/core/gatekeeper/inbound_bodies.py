"""The last few emails' whole bodies, for the code that checks a forwarded draft's wording (``shared/material_check.py``).

Kept apart from the sender's record on purpose: that is written down and compared in many places, and a body never is.
In memory only, never logged, and only the last :data:`MAX_BODIES`."""

from __future__ import annotations

import threading
from collections import OrderedDict

#: How many recent bodies are kept, oldest dropped first.
MAX_BODIES = 64

_BODIES: OrderedDict[str, str] = OrderedDict()
_NEW: dict[str, str] = {}
_LOCK = threading.Lock()


def note(message_id: object, body_text: object, provider_new: object = "") -> None:
    """Keep one email's body, and what its provider says is new in it. Anything that is not text is ignored."""
    if not isinstance(message_id, str) or not message_id or not isinstance(body_text, str):
        return
    with _LOCK:
        _BODIES[message_id] = body_text
        _BODIES.move_to_end(message_id)
        _NEW[message_id] = provider_new if isinstance(provider_new, str) else ""
        while len(_BODIES) > MAX_BODIES:
            _NEW.pop(_BODIES.popitem(last=False)[0], None)


def body_for(message_id: object) -> str:
    """The body noted for ``message_id``, or ``""``."""
    if not isinstance(message_id, str) or not message_id:
        return ""
    with _LOCK:
        return _BODIES.get(message_id, "")


def new_text_for(message_id: str) -> str:
    """What the mail provider says is new in ``message_id``, or ``""`` where it does not say."""
    with _LOCK:
        return _NEW.get(message_id, "")


def _reset_for_tests() -> None:
    with _LOCK:
        _BODIES.clear()
        _NEW.clear()


__all__ = ["MAX_BODIES", "body_for", "new_text_for", "note"]
