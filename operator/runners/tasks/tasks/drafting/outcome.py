"""The coded failure a drafting step raises."""

from __future__ import annotations


class DraftingFailed(RuntimeError):
    """Our machinery: failed, resumable, no client message, SMD alerted."""
