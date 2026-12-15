"""Row g of the hand-over, as one line (the Captain, 12-14: "If the Operator doesn't know what to do, why doesn't it
just hand it to the workspace and let the workspace and the agents there do it? We're never gonna know every kind
of request."): any job the firm's workspace ran that the Operator did not finish is handed to the workspace's
general kind (``as_asked``), whatever its ending, instead of mailing SMD.

    python -m workrunner_adapters.handover_stops <job> <kind> <ending> --seat-app <app> --repo <checkout> --home <dir>

Run by bin/ops-workrunner-run on every ending it would end ``held`` (and by ``ops-workrunner-run --handover`` from
the tick for a claim held by ops-finisher-claim itself), before the claim is ended or mailed. Prints one line,
``HANDOVER <job> opened <code>`` when the seat opened (or already had open) the request's hand-over row, else
``HANDOVER <job> kept <why>``. ``opened`` ends the claim done ``handed_over:<code>``, never mailed; anything else
ends held and is mailed to SMD as before, so a hand-over that cannot open still alarms.

THE RULE (:func:`decide`). The ending is read for its code in every form the workspace writes one (:func:`code_of`:
``help_<stop>``, ``<state>_<reason>``, ``<prefix>:<code>``, a bare code, each with or without the claim's
``workrunner_`` prefix). It hands over unless it is one of the rule's exceptions, which are not "the Operator
does not know what to do" (``workspace_broker/handover.py`` ``NOT_HANDED_OVER``): someone told it to stop,
discarded it or held it for review as configured, or the client declined the spend. Everything else goes, a
cost cap, a firm question, a filing that may be on the matter and an unknown code included: the agents on the workspace check what was already filed or
sent, ask the firm or escalate to SMD (the hand-over's brief, ``packs/general/handover/flow.py``), and run inside
the firm's caps (``handover_job.py``). A hand-over is never handed over again.

The seat job is left as it is: the claim is done, so it is never run again here, and the hand-over's own ending
(delivered, or could-not paged with a hand-work task) answers the request.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

from workrunner.core import states
from workrunner_adapters.seat_calls import SeatCall
from workspace_broker.handover import NOT_HANDED_OVER

GENERAL = "as_asked"
#: The prefix the claim's held reason carries (bin/ops-workrunner-run ``workrunner_<code>``).
RUN_PREFIX = "workrunner_"
_CODE = re.compile(r"^[a-z][a-z0-9_]{1,60}$")
#: The runner's states, longest first, so ``waiting_client_x`` is never read as ``waiting``.
_STATES = tuple(sorted(states.STATES, key=len, reverse=True))


def code_of(ending: str) -> str:
    """The code an ending names, in every form the workspace writes one."""
    text = str(ending or "").strip()
    while text.startswith(RUN_PREFIX):
        text = text[len(RUN_PREFIX) :]
    if text in NOT_HANDED_OVER:
        return text  # written whole (``stopped_by_smd``), never read as a state and a reason
    if ":" in text:
        prefix, rest = text.split(":", 1)
        return rest.strip() if prefix == "cost_limit" else prefix  # a cap names its setting after the colon
    if text.startswith("help_"):
        return text.removeprefix("help_")
    for state in _STATES:
        if text.startswith(f"{state}_"):
            return text[len(state) + 1 :]
    return text


def decide(ending: str) -> tuple[bool, str]:
    """(hands over, code): every ending hands over but the rule's two exceptions."""
    code = code_of(ending)
    return code not in NOT_HANDED_OVER, code


def route(seat: SeatCall, kind: str, job_id: str, ending: str) -> str:
    """``opened <code>`` when the seat has the request's hand-over row open for the workspace, else ``kept <why>``."""
    if kind == GENERAL:
        return "kept general_kind"
    goes, code = decide(ending)
    if not goes:
        return f"kept {code}"
    shown = code if _CODE.match(code) else "unknown"  # ids and codes only reach the seat
    record: dict[str, Any] = {"job_id": job_id, "kind": kind, "stop_code": shown}
    try:
        got = seat("handover_stop_open", {"record": record})
    except Exception as exc:  # noqa: BLE001 - a seat out of reach is "not opened": the held mail goes, never lost
        return f"kept seat_{type(exc).__name__}"
    if not got.get("ok"):
        return f"kept seat_{got.get('error') or 'refused'}"
    return f"opened {shown}" if got.get("opened") else "kept not_admitted"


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
    print(f"HANDOVER {args.job_id} {route(seat, args.kind, args.job_id, args.ending)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["code_of", "decide", "main", "route"]
