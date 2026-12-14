"""Row g of the hand-over (docs/plans/job-runner/workspace-handoff.md, section 1), as one rule (12-14): a job the
firm's workspace ran that ended held, and filed nothing, is handed to the workspace's general kind (``as_asked``)
instead of mailing SMD.

    python -m workrunner_adapters.handover_stops <job> <kind> <ending> --seat-app <app> --repo <checkout> --home <dir>

Run by bin/ops-workrunner-run on every ending it would end ``held`` with a code of the driver's own (the catch-all
branch: a step's help, a failed job, a revision the kind does not take, a seat refusal), before the claim is ended.
Prints one line, ``HANDOVER <job> opened <code>`` when the seat opened (or already had open) the request's hand-over
row, else ``HANDOVER <job> kept <why>``. ``opened`` ends the claim done ``handed_over:<code>``, never mailed; the
row is the workspace's next candidate (bin/ops-finisher-tick, reason ``handover``). Anything else ends held and is
mailed to SMD as before, so a hand-over that cannot open still alarms.

What stays SMD's, by class, never one code at a time:

* the general kind itself: a hand-over never hands over again;
* something already filed or sent: this job's home holds a filing receipt or a delivery mark, or its ending says a
  filing may be on the matter (:data:`FILING_ENDINGS`); a correction is SMD's, never a fresh do;
* an ending that is not a hold of the work (:data:`NOT_HELD`): a question to the firm, a wait on SMD, a rerun;
* an ask only SMD decides, judged by the seat itself (``workspace_broker.handover.hands_over``: runner and
  machinery codes, the never-list's codes and words), with ``job_stopped`` switched on for the seat.

The seat job is left as it is: the claim is done, so it is never run again here, and the hand-over's own ending
(delivered, or could-not paged with a hand-work task) answers the request.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from workrunner_adapters.seat_calls import SeatCall

GENERAL = "as_asked"
#: The endings that mean a filing may already be on the matter (bin/ops-finisher-tick mails these "do not finish
#: by hand"): SMD's, to correct.
FILING_ENDINGS = (
    "stop_",
    "deliver_",
    "finisher_partial",
    "filing_in_flight",
    "sent_unanswered",
    "finish_in_progress",
    "delivered",
    "already_delivered",
)
#: The endings that are not a hold of the work, each with its own path in bin/ops-workrunner-run.
NOT_HELD = (
    "asked_firm:",
    "awaiting_firm:",
    "needs_firm:",
    "needs_smd:",
    "waiting_",
    "seat_unreachable:",
    "continue",
    "next_slot:",
    "could_not:",
    "crash_rc",
    "cancelled_",
)
_HEAD = re.compile(r"^[a-z][a-z0-9_]{1,60}")


def stop_code(ending: str) -> str:
    """The stop an ending names: ``help_<stop>`` and ``failed_<reason>`` give the stop; ``<code>:<detail>`` its
    code; "" when it names none."""
    code = ending.removeprefix("workrunner_")
    for prefix in ("help_", "failed_"):
        if code.startswith(prefix):
            code = code[len(prefix) :]
            break
    head = _HEAD.match(code)
    return head.group(0) if head else ""


def filed(home: Path) -> bool:
    """Whether this job's home records a filing or a delivery: an unreadable receipt file counts as filed."""
    if (home / "delivered.json").exists():
        return True
    receipts = home / "filed.json"
    if not receipts.exists():
        return False
    try:
        return bool(json.loads(receipts.read_text() or "{}"))
    except (OSError, ValueError):
        return True


def kept_why(kind: str, ending: str, home: Path) -> str:
    """Why the ending stays SMD's here, before the seat is asked; "" when the seat decides."""
    if kind == GENERAL:
        return "general_kind"
    if ending.startswith(NOT_HELD) or ending.removeprefix("workrunner_").startswith(NOT_HELD):
        return "not_held"
    if ending.removeprefix("workrunner_").startswith(FILING_ENDINGS) or filed(home):
        return "filed"
    if not stop_code(ending):
        return "no_code"
    return ""


def route(seat: SeatCall, home: Path, kind: str, job_id: str, ending: str) -> str:
    """``opened <code>`` when the seat has the request's hand-over row open for the workspace, else ``kept <why>``."""
    why = kept_why(kind, ending, home)
    if why:
        return f"kept {why}"
    code = stop_code(ending)
    record: dict[str, Any] = {"job_id": job_id, "kind": kind, "stop_code": code}
    try:
        got = seat("handover_stop_open", {"record": record})
    except Exception as exc:  # noqa: BLE001 - a seat out of reach is "not opened": the held mail goes, never lost
        return f"kept seat_{type(exc).__name__}"
    if not got.get("ok"):
        return f"kept seat_{got.get('error') or 'refused'}"
    return f"opened {code}" if got.get("opened") else "kept not_admitted"


def main(argv: list[str] | None = None) -> int:
    from workrunner_adapters.seat_calls import RealSeat

    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.handover_stops")
    ap.add_argument("job_id")
    ap.add_argument("kind")
    ap.add_argument("ending")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--home", required=True)
    args = ap.parse_args(argv)
    home = Path(args.home) / args.job_id
    seat = RealSeat(
        args.seat_app, Path(args.repo), log=lambda line: print(line, file=sys.stderr), scratch=home / "readback"
    )
    print(f"HANDOVER {args.job_id} {route(seat, home, args.kind, args.job_id, args.ending)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["FILING_ENDINGS", "NOT_HELD", "filed", "kept_why", "main", "route", "stop_code"]
