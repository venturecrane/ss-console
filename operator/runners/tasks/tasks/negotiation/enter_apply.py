"""The seat writes one negotiation watch run's confirmed plan (``enter_by_workspace``'s ``apply``): the rows,
then each matter's state and cursor, then the notices and the delivered record. A crash anywhere is
finished by the same confirm, which runs this again over the SAME saved plan (never a re-plan):

* EACH EVENT'S ROW is written in one connector call, the tab read again first (a row the run already
  wrote counts as written; one someone else filled in between, or whose amount and date another row now
  holds, is not entered, and the firm is told). Its outcome is kept in the task's daemon state (``WRITES``)
  the moment it lands, so a repeat never writes a row twice and still knows what it became;
* EACH MATTER'S STATE is set to the values the plan computed (a repeat sets the same values), and its
  cursor moves only after its rows, and only past what was handled;
* THE NOTICES are composed from the plan and the kept outcomes, so a crash after a row write still sends
  its email: the confirmed plan, not a re-plan, drives them. The delivered record goes through the kind's
  own report (``negotiation_work_kind.report``): the broker answers a repeat with the same notice ids, and
  each notice's wake is written once, so the firm gets one email per notice.
"""

from __future__ import annotations

import sys
from typing import Any

from smokeball_connector.layout_sections import norm
from smokeball_connector.write_record import SeatPaused

from .. import arrivals, run_record, smd_stop, workspace_take
from ..hand_delivery import Refused
from ..workspace_write import Transient
from . import notice as notice_mod, offer_check, seat_view, state as state_mod, summary as summary_mod
from . import plan_by_workspace

#: The daemon state key: {group key: {"entries": [{status, row, reason?}], "summary_stale": bool}}.
WRITES = "negotiation_writes"
TAB_CHANGED = "the tab changed while this was being entered"
SIDES = (frozenset({"demand_amount", "demand_date"}), frozenset({"offer_amount", "offer_date"}))
FIGURES = SIDES[0] | SIDES[1]
#: The row's reasons (workspace_broker/negotiation_ledger.py, the same names; test_negotiation_give_way.py
#: keeps them in step): a run that gave way to a later slot, and one that began entering, which never does.
GAVE_WAY = "gave_way"
ENTERING = "workrunner: entering the offers"
#: That run once a later slot was refused for it: the seat's kind finishes it (``negotiation_work_kind`` ``_finish``).
FINISH = f"{ENTERING}; a later slot waits for it"
#: The delivery's run block (``run_record``): the Operator's own, by code.
EVENT = "workrunner_delivery"


def _log(msg: str) -> None:
    print(msg, file=sys.stderr)


def _against(e: dict[str, Any], rows: dict[int, dict[str, Any]]) -> str:
    """``written``: every figure we write is already on its row (an earlier attempt's write landed); ``free``:
    none of them is filled yet; ``changed``: someone else's figure is there, or the same ones on another row."""
    figs = {k: v for k, v in e["fields"].items() if k in FIGURES}

    def on(row: dict[str, Any]) -> bool:
        sides = {k for side in SIDES if side & set(figs) for k in side}
        return all(norm(k, row.get(k)) == norm(k, figs.get(k)) for k in sides)

    mine = rows.get(int(e["row"])) or {}
    if on(mine):
        return "written"
    if any(on(r) for n, r in rows.items() if n != int(e["row"])):
        return "changed"
    if all(norm(k, mine.get(k)) in (None, "") for k in figs):
        return "free"
    return "changed"


def _mapped(status: str, entry: dict[str, Any]) -> dict[str, Any]:
    """One entry's outcome from the connector's answer (the old kind's ``_write`` mapping)."""
    if status in ("written", "nothing_to_write"):
        got = entry.get("status") or "written"
        if got in ("written", "to_write"):
            return {"status": "written"}
        if got == "possible_duplicate":
            return {"status": "not_entered", "reason": "the same amount is already on that row with a different date"}
        return {"status": str(got)}
    if status == "readback_mismatch":
        return {
            "status": "not_entered",
            "reason": "Smokeball did not show it as entered when checked",
            "mismatch": True,
        }
    return {"status": "not_entered", "reason": "the tab could not be updated"}


def write_group(layout: Any, seat: Any, mid: str, g: dict[str, Any]) -> dict[str, Any]:
    """One event's row (a run saved by an earlier release: one file's rows): the tab read again, then one connector call for what is still to write, then the summary.
    A try cut short between the rows and the summary finds its rows in, and still has the summary to write."""
    tab = next((t for t in seat_view.tabs(layout, seat, mid, _log) if t["plaintiff_index"] == g["pidx"]), None)
    if tab is None:
        return {
            "entries": [{"status": "not_entered", "reason": TAB_CHANGED}] * len(g["entries"]),
            "summary_stale": False,
        }
    rows = {int(r["row"]): r for r in tab["rows"]}
    out: list[dict[str, Any] | None] = []
    args, where = [], []
    for i, e in enumerate(g["entries"]):
        seen = _against(e, rows)
        if seen == "written":
            out.append({"status": "written", "row": e["row"], "read_back": True})
        elif seen == "changed":
            out.append({"status": "not_entered", "reason": TAB_CHANGED, "row": e["row"]})
        else:
            out.append(None)
            args.append({"row": e["row"], **e["fields"]})
            where.append(i)
    view: dict[str, Any] | None = tab
    if args:
        details = g["details"] if not tab["rows"] and not tab.get("details") else ""
        res = layout.add_negotiation_rows(mid, args, plaintiff_index=g["pidx"], details=details)
        status = res.get("status") if isinstance(res, dict) else "refused"
        entries = (res.get("entries") or []) if isinstance(res, dict) else []
        for k, i in enumerate(where):
            got = _mapped(str(status), entries[k] if k < len(entries) else {})
            out[i] = {**got, "row": g["entries"][i]["row"], "read_back": got["status"] == "written"}
        if status != "nothing_to_write":  # nothing written: the tab is as it was read
            view = res.get("negotiation") or {} if status == "written" else None
    entered = any(e is not None and e["status"] == "written" for e in out)
    stale = entered and view is not None and not _refresh_summary(layout, mid, g["pidx"], view)
    return {"entries": out, "summary_stale": stale}


def _refresh_summary(layout: Any, mid: str, pidx: int, view: dict[str, Any]) -> bool:
    """An Operator-written summary brought in line with the tab (``summary``); False only when such a
    summary was left stale. A firm-written summary is never touched. A pause is raised, so the file is not kept
    as done and the same confirm writes the summary after resume."""
    new = summary_mod.refreshed(view.get("details"), view.get("rows") or [])
    if new is None:
        return True
    try:
        got = layout.refresh_operator_details(mid, new, view.get("details"), plaintiff_index=pidx)
    except SeatPaused:
        raise
    except Exception as exc:  # noqa: BLE001 - the rows are in; a stale summary is reported, never a crash
        got = {"status": "refused", "reason": type(exc).__name__}
    return isinstance(got, dict) and got.get("status") in ("written", "nothing_to_write")


def _heard(mp: dict[str, Any], done: dict[str, Any]) -> dict[str, Any]:
    """The plan's earlier emails (``state.asked``), each with the figures of this run's rows that cite it: of a row that
    is written, or that the firm is told was not. One that is neither, nobody heard of."""
    asked = {fid: {**r, "heard": [*r["heard"]]} for fid, r in mp["asked_back"].items()}
    for g in mp["groups"]:
        mine = {**mp, "notices": [n for n in mp["notices"] if n.get("group") == g["key"]]}
        if done[g["key"]]["entries"][0]["status"] == "written" or notices(mine, done):
            shown = {k: v for k, v in g["shows"].items() if k != "files"}
            for row in (asked[f] for f in g["shows"]["files"]):
                row["heard"] += [shown] if shown not in row["heard"] else []
    return asked


def _state(state: Any, mp: dict[str, Any], done: dict[str, Any]) -> None:
    """The matter's state set to the plan's values, its rows ``done`` (a repeat sets the same), then its cursor."""
    mid = mp["matter"]["id"]
    attempts = state_mod.load(state / state_mod.ATTEMPTS, {})
    for k, v in mp["attempts"].items():
        if v is None:
            attempts.pop(k, None)
        else:
            attempts[k] = v
    state_mod.dump(state / state_mod.ATTEMPTS, attempts)
    for name, value in ((state_mod.QUIET, mp["quiet"] or None), (state_mod.RETRYING, mp["retrying"])):
        got = state_mod.load(state / name, {})
        if value is None:
            got.pop(mid, None)
        else:
            got[mid] = value
        state_mod.dump(state / name, got)
    if mp["not_read"]:
        got = state_mod.load(state / state_mod.NOT_READ, {})
        got[mid] = sorted({*got.get(mid, []), *mp["not_read"]})
        state_mod.dump(state / state_mod.NOT_READ, got)
    if mp.get("moves"):
        got = state_mod.moves(state)
        yes = sorted({*got.pop(mid, []), *mp["moves"]["files"]} - set(mp["moves"].get("out") or []))
        state_mod.dump(
            state / state_mod.MOVES, {state_mod.SINCE: mp["moves"]["since"], **got, **({mid: yes} if yes else {})}
        )
    if said := mp.get("asked_back"):  # .get: a plan an earlier release saved has none, or a list (``state.asked``)
        got = state_mod.load(state / state_mod.ASKED_BACK, {})
        got[mid] = sorted({*state_mod.asked_back(state, mid), *said}) if isinstance(said, list) else _heard(mp, done)
        state_mod.dump(state / state_mod.ASKED_BACK, got)
    offer_check.remember(state, mp["held"])
    arrivals.commit(state_mod.WORK_KIND, mid, mp["cursor"], data=state)


def notices(mp: dict[str, Any], done: dict[str, Any]) -> list[dict[str, Any]]:
    """The emails a matter's plan sends the firm, once its rows are ``done`` (group key -> what each became)."""
    out = []
    for n in mp["notices"]:
        status = "not_entered"
        if n["type"] == "fixed":
            text = n["text"]
        else:
            g = done[n["group"]]
            got = g["entries"][n["entry"]]
            if got["status"] == "already_present":
                continue
            status = "entered" if got["status"] == "written" else "not_entered"
            if status == "not_entered" and n.get("earlier"):
                continue  # refused at the write, and the firm heard of it when its earlier paper was new
            rec = {**got, "event": n["event"], "status": "written" if status == "entered" else "not_entered"}
            rec["summary_stale"] = g["summary_stale"]
            fn = notice_mod.acceptance if n["type"] == "acceptance" else None
            text = (
                fn(n["matter"], n["doc"], n["event"], rec, n["plaintiff"])
                if fn
                else notice_mod.compose(n["matter"], n["doc"], rec, n["plaintiff"])
            )
        out.append(
            {"matter_id": n["matter"]["id"], "matter_number": n["matter"]["number"], "status": status, "text": text}
        )
    return out


def _counts(plan: dict[str, Any], done: dict[str, Any]) -> dict[str, int]:
    counts: dict[str, int] = {"matters_total": int(plan["counts"]["matters_total"])}
    for mp in plan["matters"]:
        for k, v in mp["counts"].items():
            counts[k] = counts.get(k, 0) + int(v)
    entries = [e for g in done.values() for e in g["entries"]]
    counts["rows_read_back"] = sum(1 for e in entries if e.get("read_back"))
    counts["rows_readback_mismatch"] = sum(1 for e in entries if e.get("mismatch"))
    counts["events_for_smd"] = sum(_for_smd(plan, done).values())
    return counts


def _for_smd(plan: dict[str, Any], done: dict[str, Any]) -> dict[str, int]:
    """Each matter's events SMD hears of: the ones the plan left off its tab, and every row the tab refused."""
    out: dict[str, int] = {}
    for mp in plan["matters"]:
        refused = [e for g in mp["groups"] for e in done[g["key"]]["entries"] if e["status"] == "not_entered"]
        n = int(mp["counts"].get("events_for_smd") or 0) + len(refused)
        if n:
            number = str(mp["matter"]["number"])
            out[number] = out.get(number, 0) + n
    return out


def _begin(work_kind: Any, task_id: str) -> bool:
    """The run's row says it is entering before anything is written. The ledger decides which came first: a
    run that gave way is refused here and enters nothing, and one marked here no longer gives way. A later
    slot's mark (:data:`FINISH`) stays, so the delivered row still says a slot waits. False when the row is
    already delivered: everything was written, and only what follows the record is left."""
    row = work_kind.broker.status(task_id) or {}
    if str(row.get("reason") or "").startswith(GAVE_WAY):
        raise Refused(f"task {task_id} gave way to a later slot; nothing was written")
    if row.get("state") == "running" and row.get("reason") != FINISH:
        work_kind.broker.record(task_id, "running", {"reason": ENTERING})
    return row.get("state") != "delivered"


def _rows(work_kind: Any, task_id: str, plan: dict[str, Any], done: dict[str, Any]) -> None:
    """Every group's rows not in ``done`` yet, and each matter's state and cursor after its own."""
    env = workspace_take.envelope(work_kind, task_id)
    seat = plan_by_workspace.open_seat(work_kind)
    layout = seat_view.bind_layout(seat, str(env.get("negotiation_design") or "") or None)
    state = state_mod.state_dir(getattr(work_kind, "state_dir", None))
    for mp in plan["matters"]:
        for g in mp["groups"]:
            if g["key"] in done:
                continue
            try:
                done[g["key"]] = write_group(layout, seat, mp["matter"]["id"], g)
            except Exception as exc:
                raise Transient(
                    f"a matter's Negotiation Details could not be written now ({type(exc).__name__})"
                ) from exc
            work_kind._write_state(task_id, **{WRITES: done})
        _state(state, mp, done)


def apply(work_kind: Any, task_id: str, plan: dict[str, Any]) -> None:
    """The rows, each matter's state and cursor, then the notices and the delivered record. Run again on a row
    already delivered it goes straight to the record, whose repeat answers the same notices (``report``)."""
    from ..negotiation_work_kind import report

    done = dict(work_kind._daemon_state(task_id).get(WRITES) or {})
    if _begin(work_kind, task_id):
        _rows(work_kind, task_id, plan, done)
        if spent := plan.get("look_spend"):
            state = state_mod.state_dir(getattr(work_kind, "state_dir", None))
            state_mod.add_look_spend(state, spent["day"], task_id, spent["micros"])
    counts = _counts(plan, done)
    verdict = {
        "verdict": "delivered",
        "stage": "report",
        "cents": int(plan["cents"]),
        **counts,
        "notices": [n for mp in plan["matters"] for n in notices(mp, done)],
        "proof": offer_check.proof(counts, _for_smd(plan, done)),
    }
    report(work_kind, task_id, verdict, run=run_record.block(EVENT, by="code", with_release=True))
    queued = work_kind.queue / f"{task_id}.json"
    if queued.is_file():
        smd_stop.set_aside(work_kind, queued, task_id, "delivered by the firm's workspace")


__all__ = ["ENTERING", "EVENT", "FINISH", "GAVE_WAY", "TAB_CHANGED", "WRITES", "apply", "notices", "write_group"]
