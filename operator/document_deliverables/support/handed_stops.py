"""Row g of the handed request (docs/plans/document-deliverables/map.md), as one rule (12-14): a task the
firm's workspace ran that ended on a content failure of its kind, and filed nothing, is handed to the workspace's
general kind (``as_asked``) instead of mailing SMD.

    python -m document_deliverables.support.handed_stops <task> <kind> <ending> --seat-app <app> --repo <checkout> --home <dir>

Run by bin/ops-coordinator-run on every ending it would end ``held`` with a code of the driver's own (the catch-all
branch), before the claim is ended. Prints one line, ``HANDOVER <task> opened <code>`` when the seat opened (or
already had open) the request's handed request row, else ``HANDOVER <task> kept <class>``. ``opened`` ends the claim
done ``handed_over:<code>``, never mailed; anything else ends held and is mailed to SMD as before, so a handed request
that cannot open still alarms.

FAIL CLOSED, BY STRUCTURE. The ending is parsed before it is judged (:func:`classify`): ``<prefix>:<code>``
(``cost_limit:``, ``could_not_end:``, ``needs_firm:`` ...), ``help_<stop>``, and ``<state>_<reason>`` for every
state the runner declares (``document_deliverables/runs/core/states.py`` ``STATES``). Its code is then read against the tables
the runner itself declares: every ``REASON_CODES`` and ``RUNNER_STOP_CODES`` code has its class here
(:data:`RUNNER_CLASSES`, held to those tables by a test, so a new runner code cannot go unclassified), and each
class is SMD's: a cost or allowance ending, an approval ending, a person's stop, a firm question, a row-state
repair, machinery. A ``help_<stop>`` is then judged by the ONE RULE both sides call
(``workspace_broker/stop_owners.py`` ``hands_over``): it hands only when a kind declares that stop
``owner = "workspace"`` (a content or work failure of the kind), with nothing filed. A stop declared ``smd`` (a
safeguard, an ask only SMD decides) and a code this module cannot place are SMD's. The seat judges the stop once
more with the same function before it opens a row.

The seat task is left as it is: the claim is done, so it is never run again here, and the handed request's own ending
(delivered, or could-not paged with a hand-work task) answers the request.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import states
from document_deliverables.support.seat_calls import SeatCall
from workspace_broker import stop_owners
from workspace_broker.handed import filing_stage

GENERAL = "as_asked"
#: The one class that hands: a stop a kind declares ``owner = "workspace"``.
KIND_STOP = "kind_stop"
#: A stop a kind declares ``owner = "smd"``: a safeguard or an ask only SMD decides.
SMD_STOP = "smd_stop"
#: Every code the runner's own tables declare, by class. All SMD's.
RUNNER_CLASSES: dict[str, str] = {
    # states.REASON_CODES
    "cost_declined": "cost",
    "not_approved": "approval",
    "approval_expired": "approval",
    "question_unanswered": "firm_question",
    "step_in_unanswered": "machinery",
    "stop_requested": "person_stop",
    # states.RUNNER_STOP_CODES
    "check_failed": "machinery",
    "attempts_exhausted": "machinery",
    "kind_defect": "machinery",
    "kind_missing": "machinery",
    "kind_version_incompatible": "machinery",
    "effect_unknown": "filing",
    "readback_mismatch": "filing",
    "presumed_spend_at_cap": "cost",
    "runner_defect": "machinery",
    "usage_limit": "machinery",
}
#: The ``<prefix>:<code>`` endings the driver and the sittings write, by class. All SMD's (``could_not:`` is a
#: handed request's own ending and a recipe task's hand work, which leave their own task).
PREFIX_CLASSES: dict[str, str] = {
    "cost_limit": "cost",
    "waiting_allowance": "cost",
    "could_not_end": "row_state",
    "could_not_release": "row_state",
    "kind_not_built": "machinery",
    "lane_not_built": "machinery",
    "kind_refused_inputs": "machinery",
    "waiting_usage": "machinery",
    "seat_unreachable": "machinery",
    "needs_smd": "smd_wait",
    "needs_firm": "firm_question",
    "asked_firm": "firm_question",
    "awaiting_firm": "firm_question",
    "continue": "rerun",
    "next_slot": "rerun",
    "could_not": "hand_work",
}
#: The driver's and the sittings' bare endings that name machinery (a full volume, a task read as another).
BARE_CLASSES: dict[str, str] = {"no_space": "machinery", "envelope_mismatch": "machinery"}
#: The runner's states, longest first, so ``waiting_client_x`` is never read as ``waiting``.
_STATES = tuple(sorted(states.STATES, key=len, reverse=True))


def classify(ending: str) -> tuple[str, str]:
    """(class, code) of an ending, read by its structure. Only :data:`KIND_STOP` hands."""
    text = str(ending or "").strip().removeprefix("workrunner_")
    if not text:
        return "unknown", ""
    if filing_stage(text):
        return "filing", text.split(":", 1)[0]
    if ":" in text:
        prefix, code = text.split(":", 1)
        return PREFIX_CLASSES.get(prefix, "unknown"), code
    if text.startswith("help_"):
        stop = text.removeprefix("help_")
        if stop in RUNNER_CLASSES:
            return RUNNER_CLASSES[stop], stop
        if stop_owners.hands_over(stop):
            return KIND_STOP, stop
        return (SMD_STOP if stop in stop_owners.SMD_STOPS else "unknown"), stop
    for state in _STATES:
        if text.startswith(f"{state}_"):
            reason = text[len(state) + 1 :]
            return RUNNER_CLASSES.get(reason, "unknown"), reason
    return {**RUNNER_CLASSES, **BARE_CLASSES}.get(text, "unknown"), text


def filed(home: Path) -> bool:
    """Whether this task's home records a filing or a delivery: an unreadable receipt file counts as filed."""
    if (home / "delivered.json").exists():
        return True
    receipts = home / "filed.json"
    if not receipts.exists():
        return False
    try:
        return bool(json.loads(receipts.read_text() or "{}"))
    except (OSError, ValueError):
        return True


def route(seat: SeatCall, home: Path, kind: str, task_id: str, ending: str) -> str:
    """``opened <code>`` when the seat has the request's handed request row open for the workspace, else
    ``kept <why>``."""
    if kind == GENERAL:
        return "kept general_kind"
    klass, code = classify(ending)
    if klass != KIND_STOP:
        return f"kept {klass}"
    if filed(home):
        return "kept filed"
    record: dict[str, Any] = {"task_id": task_id, "kind": kind, "stop_code": code}
    try:
        got = seat("handover_stop_open", {"record": record})
    except Exception as exc:  # noqa: BLE001 - a seat out of reach is "not opened": the held mail goes, never lost
        return f"kept seat_{type(exc).__name__}"
    if not got.get("ok"):
        return f"kept seat_{got.get('error') or 'refused'}"
    return f"opened {code}" if got.get("opened") else "kept not_admitted"


def main(argv: list[str] | None = None) -> int:
    from document_deliverables.support.seat_calls import RealSeat

    ap = argparse.ArgumentParser(prog="python -m document_deliverables.support.handed_stops")
    ap.add_argument("task_id")
    ap.add_argument("kind")
    ap.add_argument("ending")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--home", required=True)
    args = ap.parse_args(argv)
    home = Path(args.home) / args.task_id
    seat = RealSeat(
        args.seat_app, Path(args.repo), log=lambda line: print(line, file=sys.stderr), scratch=home / "readback"
    )
    print(f"HANDOVER {args.task_id} {route(seat, home, args.kind, args.task_id, args.ending)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "BARE_CLASSES",
    "KIND_STOP",
    "SMD_STOP",
    "PREFIX_CLASSES",
    "RUNNER_CLASSES",
    "classify",
    "filed",
    "main",
    "route",
]
