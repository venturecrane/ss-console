"""One wake per matter in each cooldown, so the Operator's own writes never wake it again.

A memo the Operator writes comes back minutes later as ``matter.updated``, and a skill that writes a memo on that
event would answer itself for ever. The vendor does not always say who made the change, so who made it cannot be the
test. Instead, once a delivery about a matter has gone through, the next ones for the same event and matter are
acknowledged, recorded and not forwarded until the cooldown ends.

Each trigger may author ``throttle: {cooldown_minutes: N}``; 0 turns it off, and the default is 30. A malformed value
gives the default, never off. A delivery that names no matter is not held back. The windows are in memory: a restart
costs one extra wake."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from core.gatekeeper import trigger_event
from core.gatekeeper.trigger_event import TriggerKey

logger = logging.getLogger(__name__)

DEFAULT_COOLDOWN_SECONDS = 30 * 60


def _cooldown_seconds(throttle: Any) -> int:
    if throttle is None:
        return DEFAULT_COOLDOWN_SECONDS
    try:
        if not isinstance(throttle, dict):
            raise TypeError(f"throttle must be a mapping; got {type(throttle).__name__}")
        minutes = throttle.get("cooldown_minutes")
        if minutes is None:
            return DEFAULT_COOLDOWN_SECONDS
        if isinstance(minutes, bool) or int(minutes) < 0:
            raise ValueError("cooldown_minutes must be a whole number, 0 or more")
        return int(minutes) * 60
    except Exception as exc:  # noqa: BLE001 - malformed is the default, never off
        logger.warning("trigger-throttle: using the default of %ss: %s", DEFAULT_COOLDOWN_SECONDS, exc)
        return DEFAULT_COOLDOWN_SECONDS


def resolve_throttles(config: Any) -> dict[TriggerKey, int]:
    """Seconds of cooldown for every authored trigger. Of two entries for one event, the longer holds."""
    found: dict[TriggerKey, int] = {}
    for key, entry in trigger_event.authored(config):
        found[key] = max(found.get(key, 0), _cooldown_seconds(entry.get("throttle")))
    return found


class TriggerThrottle:
    """The open windows of one gate process."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._windows: dict[tuple[str, str, str], float] = {}

    def check(
        self, *, route: str, body: bytes, throttles: dict[TriggerKey, int], now: float | None = None
    ) -> str | None:
        """Why this delivery is held back, or None to forward it, which opens its window: so this is asked last, when
        nothing else will hold it. Never raises."""
        if not throttles:
            return None
        try:
            event = trigger_event.read(body)
            if event is None or not event.matters:
                return None
            source, matter = trigger_event.normal(route), event.matters[0]
            cooldown = throttles.get((source, event.event_type))
            if not cooldown:
                return None
            moment = time.time() if now is None else now
            key = (source, event.event_type, matter)
            with self._lock:
                self._windows = {k: ends for k, ends in self._windows.items() if ends > moment}
                if key in self._windows:
                    return f"trigger-cooldown:{matter}"
                self._windows[key] = moment + cooldown
        except Exception:  # noqa: BLE001 - what cannot be read is forwarded
            logger.warning("trigger-throttle: check failed; forwarding", exc_info=True)
        return None


def live_throttles() -> dict[TriggerKey, int]:
    """The cooldowns as the settings stand now."""
    return resolve_throttles(trigger_event.live_config())
