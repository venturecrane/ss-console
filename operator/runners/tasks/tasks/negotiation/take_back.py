"""SMD takes back one offer or demand the Operator entered on the wrong matter, or rebuilds a tab's summary.

    python -m tasks.negotiation.take_back row --matter <matter id> [--plaintiff N] --row <1-10> --by <you> --dry-run
    python -m tasks.negotiation.take_back summary --matter <matter id> [--plaintiff N] --by <you> --dry-run

then the same command with ``--confirm <digest>`` in place of ``--dry-run``. The dry run prints the values the row
holds and the summary before and after; the digest covers them all, so a tab that changed since needs a new dry run.
Rows are numbered as the firm sees them, from 1. Root only, on the seat, with the tasks venv's python. Exit 0 done,
2 refused (nothing written), 3 a write may have landed and the tab needs a look (the message says what to run).

WHY (2026-12-29). Two offers were entered on one matter that belong to another. The watch only fills empty fields,
so nothing could take them off, and a row added by hand left the Operator's own summary at the top saying what was
no longer so.

WHOSE ROW. Only a row whose note has the form the Operator writes is taken back (``rows.own_entry``): the note is the
one evidence that is there for old rows too. The run's kept record goes with its task dir after about three days, and
the outcome ledger holds no figures and is pruned.

WHOSE WORDS. A person can add words to a note, or to the Operator's summary, that keep that form, or change a figure
under it. Code cannot tell and does not try: whoever reads the dry run judges it. So the dry run prints the note and
the summary now and after and asks, and the confirm holds only for exactly what was read.

NOT WHILE A RUN IS ENTERING. A run cut short while entering is finished from its saved plan, which would put the row
back, so both commands are refused while one is open in that state.

WHAT IS KEPT. The row's values and the summary are saved in the watch's state (``state.TAKEN_BACK``) before the
write, so they can be put back. No row moves up: the watch, the readers and the connector all go by a row's own number, and the next entry
goes after the last filled row.

NOT ENTERED AGAIN. The paper is past its matter's cursor, and an event resting only on papers saved earlier is
entered by no run (``enter_outcomes``). A NEW paper that states the same amount and date for the same plaintiff is not
entered either: the entry kept here stops it, and SMD is told once (``enter_outcomes``).
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from typing import Any

from smokeball_connector import layout_take_back
from smokeball_connector.layout_sections import ROWS
from smokeball_connector.write_record import SeatPaused

from .. import hand_delivery, workspace_take, workspace_write
from document_deliverables.seat.wire import seat_bound
from ..hand_delivery import Refused
from . import enter_apply, plan_by_workspace, rows as rows_mod, seat_view, state as state_mod, summary as summary_mod
from . import view as view_mod
from .workspace_task import BINDING, build


class LookAgain(Exception):
    """A write may have landed: what the tab holds now is not what was meant."""


#: What the dry run asks whoever reads it.
ASK = "READ THIS FIRST: is any of the note, or of the summary now, a person's own words? If so, do not confirm."
#: Asked as well of a row that holds both sides' figures: its note names only ours.
BOTH = (
    "THIS ROW HOLDS OUR FIGURE AND AN OFFER, AND THE NOTE NAMES ONLY OURS. The Operator entered a pair this way until "
    "2026-12-29, both from papers saved by the same run. Find the offer in the letter the note names, or in one saved "
    "with it. If it is in neither, a person typed it: do not confirm."
)
SUMMARY = "run the summary command"


def _tab(work_kind: Any, mid: str, pidx: int | None) -> tuple[Any, dict[str, Any]]:
    """The connector's layout tools bound to the seat, and the one plaintiff's tab as it stands."""
    try:
        entering = [
            j
            for j in work_kind.broker.recent()
            if j.get("state") == "running" and str(j.get("reason") or "").startswith(enter_apply.ENTERING)
        ]
        seat = plan_by_workspace.open_seat(work_kind)
        design = view_mod.env_of_seat(work_kind).get("negotiation_design")
        layout = seat_view.bind_layout(seat, str(design or "") or None)
        tabs = seat_view.tabs(layout, seat, mid, lambda msg: print(msg, file=sys.stderr))
    except Exception as exc:  # "could not look" refuses; it never reads as an empty tab
        raise Refused(
            f"the matter's tabs could not be read ({type(exc).__name__}: {exc}); nothing was written"
        ) from exc
    if entering:
        raise Refused(
            f"negotiation run {entering[0].get('task_id')} is running ({entering[0]['reason']}) and could put the row "
            "back; nothing was written. Try again once it has ended"
        )
    found = [t for t in tabs if pidx is None or t["plaintiff_index"] == pidx]
    if len(found) != 1:
        have = "; ".join(f"--plaintiff {t['plaintiff_index']} ({t['name'] or 'no name'})" for t in tabs) or "none"
        raise Refused(f"say which plaintiff's Negotiation Details tab; this matter has: {have}")
    return layout, found[0]


def _base(mid: str, tab: dict[str, Any], left: list[dict[str, Any]]) -> dict[str, Any]:
    """The plan's part both acts share: whose tab, and its summary now and once it follows ``left``."""
    new = summary_mod.refreshed(tab["details"], left)
    return {
        "matter_id": mid,
        "plaintiff_index": tab["plaintiff_index"],
        "plaintiff": tab["name"],
        "summary_now": tab["details"],
        "summary_after": tab["details"] if new is None else new,
    }


def plan_row(work_kind: Any, mid: str, pidx: int | None, row: int) -> dict[str, Any]:
    """What taking back row ``row`` (from 1) would clear, or ``Refused``."""
    _layout, tab = _tab(work_kind, mid, pidx)
    values = next((r for r in tab["rows"] if int(r["row"]) == row - 1), None)
    if values is None:
        raise Refused(f"row {row} of this tab is empty; nothing was written. If it was just taken back, {SUMMARY}")
    if not rows_mod.own_entry(values):
        raise Refused(f"row {row} does not have the form of an entry the Operator made: {values}; nothing was written")
    left = [r for r in tab["rows"] if r is not values]
    figure = f" {rows_mod.answers_phrase(values)};" if values.get("demand_amount") or values.get("demand_date") else ""
    return {
        **_base(mid, tab, left),
        "row": row,
        "clears": {k: v for k, v in values.items() if k != "row"},
        #: Rows whose notes still say they answer the figure that goes: for a person, never changed here.
        "rows_that_answer_it": [int(r["row"]) + 1 for r in left if figure and figure in str(r.get("note") or "")],
    }


def plan_summary(work_kind: Any, mid: str, pidx: int | None) -> dict[str, Any]:
    """What rebuilding the summary would write, or ``Refused`` when there is nothing of ours to correct."""
    _layout, tab = _tab(work_kind, mid, pidx)
    p = _base(mid, tab, tab["rows"])
    if p["summary_after"] == p["summary_now"]:
        raise Refused("the summary is not the Operator's own, or already says what the tab holds; nothing was written")
    return p


def _keep(work_kind: Any, p: dict[str, Any], at: str, status: str) -> None:
    """What the act replaces and how it stands, saved before the write and again after it."""
    path = state_mod.state_dir(getattr(work_kind, "state_dir", None)) / state_mod.TAKEN_BACK
    was = {k: p[k] for k in ("plaintiff_index", "row", "clears", "summary_now", "summary_after") if k in p}
    entry = {"at": at, "by": os.environ.get(seat_bound.ACTOR_ENV, ""), **was, "status": status}
    got = state_mod.load(path, {})
    kept = [e for e in got.get(p["matter_id"], []) if e["at"] != at]
    state_mod.dump(path, {**got, p["matter_id"]: [*kept, entry]})


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _summary(layout: Any, p: dict[str, Any], rows: list[dict[str, Any]], said: str) -> None:
    """The confirmed summary written over the one the confirm read, and over no other. ``rows``: the tab's rows
    now, which the confirmed summary must still be true of. ``said``: what already landed."""
    now, after = p["summary_now"], p["summary_after"]
    if (summary_mod.refreshed(now, rows) or now) != after:
        raise LookAgain(f"{said}the tab's rows changed meanwhile and the summary was not rewritten; {SUMMARY}")
    if after == now:
        return
    try:
        got = layout.refresh_operator_details(p["matter_id"], after, now, plaintiff_index=p["plaintiff_index"])
    except SeatPaused as exc:
        raise LookAgain(f"{said}the seat is paused and the summary was not rewritten ({exc}); {SUMMARY}") from exc
    if got["status"] not in ("written", "nothing_to_write"):
        why = got.get("reason") or f"it reads {got.get('reads')!r}"
        raise LookAgain(f"{said}the summary was not confirmed as rewritten ({why}); read the tab, then {SUMMARY}")


def apply_row(work_kind: Any, p: dict[str, Any]) -> None:
    layout, _tab_now = _tab(work_kind, p["matter_id"], p["plaintiff_index"])
    at = _now()
    _keep(work_kind, p, at, "started")
    try:
        got = layout_take_back.clear_negotiation_row(
            p["matter_id"], p["row"] - 1, p["clears"], rows_mod.own_entry, plaintiff_index=p["plaintiff_index"]
        )
    except SeatPaused as exc:
        _keep(work_kind, p, at, "refused")
        raise Refused(f"the seat is paused; nothing was written ({exc})") from exc
    _keep(work_kind, p, at, got["status"])
    if got["status"] == "refused":
        raise Refused(str(got["reason"]))
    if got["status"] != "cleared":
        raise LookAgain(
            f"the row was not confirmed as cleared; it last read {got.get('reads')}; nothing was retried. "
            f"If the row now reads empty, {SUMMARY}"
        )
    _summary(layout, p, got["negotiation"]["rows"], "the row is cleared; ")


def apply_summary(work_kind: Any, p: dict[str, Any]) -> None:
    layout, tab = _tab(work_kind, p["matter_id"], p["plaintiff_index"])
    at = _now()
    _keep(work_kind, p, at, "started")
    _summary(layout, p, tab["rows"], "")
    _keep(work_kind, p, at, "written")


def run(work_kind: Any, a: argparse.Namespace) -> int:
    """One command: the dry run, or the write its digest confirms."""
    read: dict[str, Any] = {}

    def make(d: Any) -> dict[str, Any]:
        p = plan_row(d, a.matter, a.plaintiff, a.row) if a.verb == "row" else plan_summary(d, a.matter, a.plaintiff)
        read.update(p)
        return p

    try:
        code = hand_delivery.run_cli(
            work_kind,
            make,
            dry_run=a.dry_run,
            done="Done: read back as written.",
            confirm=a.confirm,
            use_digest=True,
            partial=(LookAgain,),
            applier=apply_row if a.verb == "row" else apply_summary,
        )
    except Refused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return workspace_write.REFUSED
    if a.dry_run and code == workspace_write.DONE:
        if "clears" in read:
            print(f"NOTE: {read['clears'].get('note')}")
            if all(any(k.startswith(side) for k in read["clears"]) for side in ("demand_", "offer_")):
                print(BOTH)
        print(f"SUMMARY NOW: {read['summary_now']}\nSUMMARY AFTER: {read['summary_after']}\n{ASK}")
    return code


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="tasks.negotiation.take_back", description=(__doc__ or "").split("\n\n")[0])
    sub = ap.add_subparsers(dest="verb", required=True)
    for verb, text in (("row", "clear one row the Operator entered"), ("summary", "rebuild the Operator's summary")):
        p = sub.add_parser(verb, help=text)
        p.add_argument("--matter", required=True, help="the matter's id, never its number")
        p.add_argument("--plaintiff", type=int, default=None, help="which plaintiff's tab, when there are several")
        p.add_argument("--by", required=True, help="who runs it; the seat's record of the write names them")
        if verb == "row":
            p.add_argument("--row", type=int, required=True, choices=range(1, ROWS + 1), metavar="1-10")
        how = p.add_mutually_exclusive_group(required=True)
        how.add_argument("--dry-run", action="store_true")
        how.add_argument("--confirm", metavar="DIGEST")
    a = ap.parse_args(argv)
    if not a.by.strip():
        ap.error("--by names who runs it")
    return a


def main(argv: list[str] | None = None) -> int:
    a = parse(argv)
    workspace_take.daemon_env(BINDING)
    # The connector refuses a writer who names nobody, and holds a named one while the seat is paused.
    os.environ[seat_bound.ACTOR_ENV] = a.by.strip()
    return run(build(), a)


__all__ = ["ASK", "LookAgain", "apply_row", "apply_summary", "main", "parse", "plan_row", "plan_summary", "run"]


if __name__ == "__main__":
    raise SystemExit(main())
