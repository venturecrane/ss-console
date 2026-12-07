"""Time. ``now`` (epoch seconds) dates waits and deadlines; ``monotonic`` times a step's child."""

from __future__ import annotations

from typing import Protocol


class Clock(Protocol):
    def now(self) -> float: ...

    def monotonic(self) -> float: ...
