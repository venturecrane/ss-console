"""Which of a check's findings refuse and which pass as notes, decided once, before the independent read (2026-12-22).

WHY: result_check called the read (verify_gate.py) only when its list of findings was empty, then `_written`
turned a format finding the last check had already passed to the agent into a note and wrote ok. A finding about
to become a note still kept the read from being called, so the lead's second and every later check, and the check
before filing, came out ok with no read of the facts at all, on 2 of 3 real checked requests on its first day. Now
:func:`decide` owns that choice, result_check calls the read on what it decided refuses, and `_written` writes the
same decision, so the two cannot disagree. :func:`not_read` is the guard behind it, decided from what the read
returned: a check that ends ok on a switched-on workspace with an empty answer from a read that read nothing (no
units, verify_gate ``read``), or with no read at all, says so in a note, whatever path got it there.

No name, value, matter or document is typed in here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, NamedTuple

from workrunner_adapters import result_format, result_structure
from workrunner_adapters.check_questions import Ctx

FORMAT_DIFFERS = result_format.FORMAT_DIFFERS
#: The note a check that ends ok without the independent read carries, with ``verify`` skipped.
NOT_RUN = "verify_not_run"
NOT_RUN_SAY = ("The document's facts were not read against the matter file in this check: check them yourself "
               "against the pages they cite before the reply says they are right.")  # fmt: skip


class Decided(NamedTuple):
    refusing: list[dict[str, Any]]
    notes: list[dict[str, Any]]


def key(f: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(f.get(k) for k in ("code", "file", "part", "paragraph", "claim", "bill", "row"))


def _before(check_json: Path) -> tuple[dict[str, Any], set[tuple[Any, ...]]]:
    last = result_structure.last(check_json)
    before = {key(f) for f in last.get("findings") or [] if isinstance(f, dict)}
    # A format finding the last check already passed to the agent is in its notes: the lead's own check and the one
    # before filing are two runs on one document, and the second never refuses what the first one let through.
    before |= {key(n) for n in last.get("notes") or [] if isinstance(n, dict) and n.get("code") == FORMAT_DIFFERS}
    return last, before


def decide(check_json: Path, cleaned: list[dict[str, Any]]) -> Decided:
    """(the findings that refuse, the notes the rest become). The same format finding twice: the firm's own examples
    vary, so the agent judges it, not a person, whatever else is found beside it."""
    _last, before = _before(check_json)
    seen = [f for f in cleaned if f["code"] == FORMAT_DIFFERS and key(f) in before]
    return Decided(
        [f for f in cleaned if f not in seen], [{k: v for k, v in f.items() if k != "fixable"} for f in seen]
    )


def asks(refusing: list[Any]) -> bool:
    """Whether the independent read is asked: nothing that will refuse is left (:func:`decide`)."""
    return not refusing


#: Findings that wait on something code is doing, never on the lead: the same one again is no repeat.
WAITS = frozenset({"signer_emails_being_read"})  # signer_said ``READING``


def repeat(check_json: Path, cleaned: list[dict[str, Any]]) -> bool:
    """Every finding of this check, refusing or not, was the last failed check's: the lead changed nothing it named.
    A check with a finding that waits (:data:`WAITS`) is never one."""
    last, before = _before(check_json)
    if any(f.get("code") in WAITS for f in cleaned):
        return False
    return bool(cleaned) and last.get("ok") is False and {key(f) for f in cleaned} <= before


def not_read(answer: Any, units: int, refusing: list[Any], ctx: Any, replay: bool
             ) -> tuple[list[dict[str, Any]], list[str]]:  # fmt: skip
    """(notes, skipped) for a check about to end ok on a workspace where the read is switched on, decided from what
    the read RETURNED (``answer``, None when it was never asked) and its evidence (``units`` read, verify_gate
    ``read``): an answer with no finding, note or skip that read nothing, beside Word files with a sentence to ask
    (check_exits ``askable``), is noted, whatever path got there. Never a crash."""
    from workrunner_adapters import check_exits, verify_gate

    if refusing or replay or units > 0 or (answer is not None and any(answer)):
        return [], []
    try:
        if not verify_gate.switched_on() or check_exits.askable(ctx) == 0:
            return [], []
    except Exception:  # noqa: BLE001 - a count that fails is still a note: never silent for want of one
        pass
    return [{"code": NOT_RUN, "say": NOT_RUN_SAY}], ["verify"]


__all__ = ["NOT_RUN", "Ctx", "Decided", "asks", "decide", "key", "not_read", "repeat"]
