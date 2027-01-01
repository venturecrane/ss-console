"""Whether a turn's final text is Hermes' "say nothing" answer.

One rule for every seat-side consumer of a turn's final response: the couples
routine email (``shared.space_delivery``) and the reply channel's end-of-turn
text delivery (``hermes-smd-reply`` ``text_delivery``). A response a skill
authored as silence must never become an email, whichever path would send it.
"""

from __future__ import annotations

#: What the model is told when an email, or any part of it, is not the turn's to finish (2026-12-30). Until then it
#: was told to send a holding sentence, and the seat read that sentence as handing the email: 7 people in two days got
#: "Let me look into that" as their answer. Handing it is a tool call (hermes-smd-reply ``turn_over.hand_over``):
#: it owes the email to the firm's workspace, or to SMD where a seat has none, with the note beside it. One reply
#: answers the whole email, so a part done here goes in the note, not to the sender.
HAND_OVER = (
    "send the sender no reply to this email, not even about its other parts. Do every other act and submit it asks "
    "for, then call hand_over_email with a short note of what you did, what you found and what is left, and end the "
    "turn. Whoever finishes the email reads the note and sends its one reply."
)
#: For a request already recorded for whoever answers it.
SAY_NOTHING = (
    "Say nothing about this request to the person: do not acknowledge it, refuse it or explain it. Answer anything "
    "else the email asked; if nothing else is left, send no reply and end the turn with [SILENT] alone."
)

_SILENT_TOKENS = frozenset({"[silent]", "silent", "no_reply", "no reply"})


def is_silent(text: str) -> bool:
    """Hermes' cron silence rule (``cron/scheduler.py`` ``_is_cron_silence_response``):
    the shared matcher when importable, else the same tokens on the whole text
    or its first or last line. Empty or whitespace-only text is silent."""
    if not isinstance(text, str) or not text.strip():
        return True
    try:
        from gateway.response_filters import (  # type: ignore[import-not-found]
            is_autonomous_silence_response,
        )

        return bool(is_autonomous_silence_response(text))
    except Exception:  # noqa: BLE001 - outside the gateway, the local rule
        lines = [ln.strip().lower() for ln in text.strip().splitlines() if ln.strip()]
        if not lines:
            return True
        return any(c in _SILENT_TOKENS for c in (text.strip().lower(), lines[0], lines[-1]))


def without_mark(text: str) -> str:
    """A turn's closing text without its silence line."""
    lines = (text if isinstance(text, str) else "").strip().splitlines()
    silent = bool(lines) and lines[-1].strip().lower() in _SILENT_TOKENS
    return "\n".join(lines[:-1] if silent else lines).strip()


__all__ = ["HAND_OVER", "SAY_NOTHING", "is_silent", "without_mark"]
