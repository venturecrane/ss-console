"""Nothing is admitted twice: what the gate has handled, and what the router has let through.

Two memories, because the two doors need different answers about a retry. Both live in the process and are lost with
it; the signed time's tolerance still bounds what an old copy can do after a restart."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from core.gatekeeper.signatures import SMOKEBALL_TIMESTAMP_TOLERANCE_SECONDS

#: Longer than a signature stays fresh, so a copy is refused for one reason or the other.
HANDLED_TTL_SECONDS = SMOKEBALL_TIMESTAMP_TOLERANCE_SECONDS + 60


class HandledIds:
    """The delivery ids the gate has handled: forwarded and accepted, parked, or suppressed.

    An id is recorded when the delivery is HANDLED, never when it is verified. Recorded at verification, the
    vendor's retry of a delivery we could not forward was refused as a replay, and the one delivery nobody had
    handled was lost. Two copies arriving together can both pass here; Hermes holds them to one by ``webhook-id``."""

    def __init__(self, ttl_seconds: float = HANDLED_TTL_SECONDS) -> None:
        self._ttl = ttl_seconds
        self._lock = threading.Lock()
        self.expiry: dict[str, float] = {}

    def seen(self, request_id: str, now: float | None = None) -> bool:
        reference = time.time() if now is None else now
        with self._lock:
            return self.expiry.get(request_id, 0.0) > reference

    def record(self, request_id: str, now: float | None = None) -> None:
        if not request_id:
            return
        reference = time.time() if now is None else now
        with self._lock:
            for old in [key for key, until in self.expiry.items() if until <= reference]:
                del self.expiry[old]
            self.expiry[request_id] = reference + self._ttl


#: The gate's own, one per process.
HANDLED = HandledIds()


@dataclass
class ReplayCache:
    """The events the router has let through, each with the delivery it came in on.

    Hermes answers a delivery it has committed from its own ledger, before the router is asked. So the SAME delivery
    reaching the router again means nothing was committed for it, and it is let through: refusing it lost the email
    for good, because Hermes answers a skipped delivery ``accepted``. ANOTHER delivery of the same event is a replay,
    and so is one the router itself skipped (:meth:`forget_delivery`)."""

    ttl_seconds: int = 3600
    _seen: dict[str, float] = field(default_factory=dict)
    _passed: dict[str, str] = field(default_factory=dict)

    def check_and_record(self, event_id: str, *, now: float | None = None, delivery: str = "") -> bool:
        """Whether this event may pass; a fresh one is recorded."""
        current = now if now is not None else time.time()
        for old in [key for key, at in self._seen.items() if current - at > self.ttl_seconds]:
            del self._seen[old]
            self._passed.pop(old, None)
        if event_id in self._seen:
            return bool(delivery) and self._passed.get(event_id) == delivery
        self._seen[event_id] = current
        if delivery:
            self._passed[event_id] = delivery
        return True

    def forget_delivery(self, delivery: str) -> None:
        """The router handled ``delivery`` itself, so a second copy of it is a replay and not a retry."""
        for event_id in [event for event, passed in self._passed.items() if passed == delivery]:
            del self._passed[event_id]
