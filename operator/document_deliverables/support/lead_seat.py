"""The seat's side of a lead's endings, in one place: the shapes the Operator takes them in (plan step 1, the seat's
``workspace_broker/handed_settle.py`` and ``runners/tasks/tasks/handed_seat.py``; change them here only).

* ``SUPPORTS``: the key on every ``handover_row`` answer listing what the seat takes. A missing key means none:
  an older seat. :func:`supports` reads it; the finish files nothing until the seat takes ``message``.
* ``MESSAGE``: the key, in a result and in the ``handover_deliver`` record, of the reply the lead wrote. The seat
  sends it as given with its sign-off; a retry sends the first recorded text.
* ``QUIET``: the row closed with no reply because the thread is already answered (the lead's ``ALREADY
  ANSWERED``): ``handover_deliver`` with that form and ``answered_by``, the sent message that answered it. The seat confirms only the fact:
  that the Operator's mailbox sent that message in this row's conversation after the row's request email. Whether it answers the request is the lead's judgment. Refused here, with nothing asked, once this row's finish
  has filed anything: a filed document is never left unannounced.
* ``NOTHING_ASKED``: the row closed with no reply because its email asks for nothing (the lead's ``NOTHING ASKED``):
  the same verb with that form. Whether it asks anything is the lead's judgment; the seat refuses on the facts it can
  read (``workspace_broker/nothing_asked.py``: a file, a question mark, nothing of ours before it, a row it took as a
  request). A seat that does not know the form (``supports``) is never asked: ``NOT_TAKEN``.
* :func:`set_matter`: the matter the lead found for a row with none (``handover_matter``); the seat matches the
  number to the id itself. Called by ``row_tools matter``.

    python -m document_deliverables.support.lead_seat quiet <row> <answering message id> --seat-app A --repo R [--home ~/workrunner]

    python -m document_deliverables.support.lead_seat nothing-asked <row> --seat-app A --repo R [--home ~/workrunner]

print ``QUIET <row> ok`` or ``QUIET <row> <the seat's refusal>``. Run by bin/ops-supervisor only; the lead's
settings refuse it.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from document_deliverables.seat.calls.seat_calls import SeatCall

SUPPORTS = "supports"
MESSAGE = "message"
QUIET_VERB, QUIET_CODE = "handover_deliver", "already_answered"
#: The quiet ending's key: the id of the sent message that answered the request, as the lead names it.
ANSWERED_BY = "answered_by"
NOTHING_ASKED = "nothing_asked"
#: The seat is on a release before ``NOTHING_ASKED``: the lead ends the row one of the other ways.
NOT_TAKEN = "nothing_asked_not_taken"
MATTER_VERB = "handover_matter"
#: The finish's code while the seat does not take the lead's own reply: nothing filed, tried again next tick.
SEAT_OLDER = "finish_seat_older"
#: The quiet ending refused: this row's finish already filed something, so the lead's reply must announce it.
FILED_NEEDS_REPLY = "filed_needs_reply"


def supports(answer: dict[str, Any]) -> frozenset[str]:
    """What the seat takes, from a ``handover_row`` answer (or its ``row``); none when it does not say."""
    said = answer.get(SUPPORTS)
    return frozenset(str(s) for s in said) if isinstance(said, list) else frozenset()


def filed_any(home: Path) -> bool:
    """Whether this row's finish has filed (or begun to file) anything: its receipts (finish_from FINISH_FILED)."""
    from document_deliverables.support.finish_from import FINISH_FILED
    from document_deliverables.support.handed_staged import FINISH_HOME

    path = home / FINISH_HOME / FINISH_FILED
    try:
        return bool(json.loads(path.read_text(encoding="utf-8") or "{}"))
    except (OSError, ValueError):
        return path.exists()


def quiet(seat: SeatCall, rid: str, answered_by: str, home: Path | None = None) -> str:
    """The row closed with no reply, ``answered_by`` the sent message the lead found answering the request."""
    if home is not None and filed_any(home):
        return FILED_NEEDS_REPLY
    if not answered_by.strip():
        return "answered_by_missing"
    return _closed(seat, {"owed_id": rid, "form": QUIET_CODE, ANSWERED_BY: answered_by.strip()})


def nothing_asked(seat: SeatCall, rid: str, home: Path | None = None) -> str:
    """The row closed with no reply because, as the lead read it, its email asks for nothing."""
    if home is not None and filed_any(home):
        return FILED_NEEDS_REPLY
    row = seat("handover_row", {"owed_id": rid})
    if not row.get("ok"):
        return str(row.get("error") or "refused")
    if NOTHING_ASKED not in supports(row):
        return NOT_TAKEN
    return _closed(seat, {"owed_id": rid, "form": NOTHING_ASKED})


def _closed(seat: SeatCall, record: dict[str, Any]) -> str:
    got: dict[str, Any] = seat(QUIET_VERB, {"record": record})
    if not got.get("ok"):
        return str(got.get("error") or "refused")
    said = str(got.get("reply") or "none")  # the seat may owe one sentence about a standing rule
    return "ok" if said in ("none", "sent", "already_sent") else f"reply_{said}"


def set_matter(seat: SeatCall, rid: str, number: str, matter_id: str) -> dict[str, Any]:
    """The row's matter set to ``number``/``matter_id`` on the seat: its answer as it is, ``{"ok", "set",
    "matter_id"}`` or ``{"ok": False, "error"}`` (``matter_mismatch``, ``operator_matter``, ``staged``...)."""
    return seat(MATTER_VERB, {"owed_id": rid, "number": number, "id": matter_id})  # the seat's own keys (#4722)


def main(argv: list[str] | None = None) -> int:
    from document_deliverables.seat.calls.seat_calls import RealSeat

    ap = argparse.ArgumentParser(prog="python -m document_deliverables.support.lead_seat")
    ap.add_argument("verb", choices=("quiet", "nothing-asked"))
    ap.add_argument("row")
    ap.add_argument("answered_by", nargs="?", default="", help="the sent message that answered the request")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--home", default=str(Path.home() / "workrunner"))
    a = ap.parse_args(argv)
    home = Path(a.home) / a.row
    seat = RealSeat(a.seat_app, Path(a.repo), log=lambda line: print(line, file=sys.stderr), scratch=home / "readback")
    end = quiet(seat, a.row, a.answered_by, home) if a.verb == "quiet" else nothing_asked(seat, a.row, home)
    print(f"QUIET {a.row} {end}")
    return 0 if end == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["ANSWERED_BY", "FILED_NEEDS_REPLY", "MESSAGE", "NOTHING_ASKED", "NOT_TAKEN", "QUIET_CODE", "QUIET_VERB", "SEAT_OLDER", "SUPPORTS", "nothing_asked",
           "quiet", "set_matter", "supports"]  # fmt: skip
