"""The door from result_check to the independent read: only where it is switched on, and never a reason a check fails
to finish. ``monitor.verify`` (check_questions ``mode``): true is the two readers (result_verify.py), unchanged;
"agent" is the checking agent (check_agent.py). A tree without the reader, or with it off, writes check.json as before; a fault inside
the reader is the note ``verify_crashed`` with ``verify`` skipped, and the filing goes on as it did before the reader
existed."""

from __future__ import annotations

from pathlib import Path
from typing import Any

Answer = tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]


def verified(home: Path, row: dict[str, Any], result: dict[str, Any], files: list[Any], saved: Any,
             good: dict[str, list[Any]], bases: Any, replay: bool) -> Answer:  # fmt: skip
    """(findings, notes, skipped) of the independent read, called only once nothing else refuses."""
    return read(home, row, result, files, saved, good, bases, replay)[0]


def read(home: Path, row: dict[str, Any], result: dict[str, Any], files: list[Any], saved: Any,
         good: dict[str, list[Any]], bases: Any, replay: bool) -> tuple[Answer, int]:  # fmt: skip
    """(the read's answer, how many units or items it read): the count is the one evidence that an empty answer
    is a read and not a way out that read nothing (check_refuse ``not_read``)."""
    from document_deliverables.support import check_questions

    asked: list[int] = []
    try:
        if check_questions.mode() == check_questions.AGENT:
            from document_deliverables.support import check_agent

            got = check_agent.check(home, row, result, files, saved, good, bases, replay=replay, asked=asked)
            return got, sum(asked)
    except Exception:  # noqa: BLE001 - a fault in the switch or the checker never blocks a filing: verify_crashed
        return ([], [{"code": "verify_crashed"}], ["verify"]), 0
    try:
        from document_deliverables.support import result_verify
    except ImportError:
        return ([], [], []), 0
    try:
        if not result_verify.enabled():
            return ([], [], []), 0
        got = result_verify.check(home, row, result, files, saved, good, bases, replay=replay, asked=asked)
        return got, sum(asked)
    except Exception:  # noqa: BLE001 - a fault in the reader never blocks a filing; recorded as verify_crashed
        return ([], [{"code": "verify_crashed"}], ["verify"]), 0


def switched_on() -> bool:
    """Whether this workspace asks the independent read at all: the checking agent or the two readers. A fault in
    the switch reads as on, so a check that skipped the read is still noted (check_refuse ``not_read``)."""
    try:
        from document_deliverables.support import check_questions

        if check_questions.mode() == check_questions.AGENT:
            return True
        from document_deliverables.support import result_verify

        return bool(result_verify.enabled())
    except ImportError:
        return False
    except Exception:  # noqa: BLE001 - an unreadable switch: treated as on, so a skipped read is noted, never silent
        return True


__all__ = ["read", "switched_on", "verified"]
