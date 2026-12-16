"""The seat's side of a lead's endings, in one place: the shapes the Operator takes them in (plan step 1, built
on the seat beside this; change them here only).

* ``MESSAGE``: the key, in a result and in the ``handover_deliver`` record, of the reply the lead wrote. With none
  the seat sends its own sentence.
* ``QUIET``: the row closed with no reply because the thread is already answered (the lead's ``ALREADY
  ANSWERED``). The seat accepts it only when the Operator's last message in the thread is later than the firm's.

    python -m workrunner_adapters.lead_seat quiet <row> --seat-app A --repo R [--home ~/workrunner]

prints ``QUIET <row> ok`` or ``QUIET <row> <the seat's refusal>``. Run by bin/ops-monitor only; the lead's
settings refuse it.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from workrunner_adapters.seat_calls import SeatCall

MESSAGE = "message"
QUIET_VERB, QUIET_CODE = "handover_end", "already_answered"


def quiet(seat: SeatCall, rid: str) -> str:
    got: dict[str, Any] = seat(QUIET_VERB, {"owed_id": rid, "code": QUIET_CODE})
    return "ok" if got.get("ok") else str(got.get("error") or "refused")


def main(argv: list[str] | None = None) -> int:
    from workrunner_adapters.seat_calls import RealSeat

    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.lead_seat")
    ap.add_argument("verb", choices=("quiet",))
    ap.add_argument("row")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--home", default=str(Path.home() / "workrunner"))
    a = ap.parse_args(argv)
    scratch = Path(a.home) / a.row / "readback"
    seat = RealSeat(a.seat_app, Path(a.repo), log=lambda line: print(line, file=sys.stderr), scratch=scratch)
    end = quiet(seat, a.row)
    print(f"QUIET {a.row} {end}")
    return 0 if end == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["MESSAGE", "QUIET_CODE", "QUIET_VERB", "quiet"]
