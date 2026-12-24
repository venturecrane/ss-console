"""The seat writes one negotiation watch run's confirmed plan (``enter_by_workspace``'s ``apply``): the rows,
then each matter's state and cursor, then the notices and the delivered record. A crash anywhere is
finished by the same confirm, which runs this again over the SAME saved plan (never a re-plan):

* EACH FILE'S ROWS are written in one connector call, the tab read again first (rows the run already
  wrote count as written; a row someone else filled in between is not entered, and the firm is told).
  Each file's outcome is kept in the job's daemon state (``WRITES``) the moment it lands, so a repeat
  never writes a file's rows twice and still knows what each row became;
* EACH MATTER'S STATE is set to the values the plan computed (a repeat sets the same values), and its
  cursor moves only after its rows, and only past what was handled;
* THE NOTICES are composed from the plan and the kept outcomes, so a crash after a row write still sends
  its email: the confirmed plan, not a re-plan, drives them. The delivered record goes through the lane's
  own report (``negotiation_lane.report``): the broker answers a repeat with the same notice ids, and
  each notice's wake is written once, so the firm gets one email per notice.
* ONE NOTICE PER OFFER (2026-12-23). Under each matter's lock (``told.locked``), held from the check to
  the mark: a notice that names an offer is sent only when no OTHER job's record of the matter holds it;
  this job's offers are kept ``pending`` with their notices BEFORE the notices go, and marked told only once
  the broker took the delivery. A confirm cut short sends the same notices again from the same plan (the
  broker answers with the same ids); a delivery the gate turned to failed leaves them pending, and the next
  confirm sends them (``told.stale``), so no offer is kept as told that the firm was never sent. A row the
  tab did not take (it could not be updated, or did not read back) is still told to the firm, once, in the
  lane's "not entered" words, and recorded: its file stays new and the next run enters it with no second
  email, up to ``scan.MAX_ATTEMPTS`` runs, then it is held for SMD (``held.json``, which pages SMD).
"""

from __future__ import annotations

import sys
from typing import Any

from smokeball_connector.layout_sections import norm

from .. import arrivals, run_record, smd_stop, workspace_take
from ..workspace_write import Transient
from . import notice as notice_mod, offer_check, scan as scan_mod, seat_view, state as state_mod, summary as summary_mod
from . import plan_by_workspace, told as told_mod
from .enter_outcomes import RECORD_UNREADABLE

#: The daemon state key: {group key: {"entries": [{status, row, reason?}], "summary_stale": bool}}.
WRITES = "negotiation_writes"
TAB_CHANGED = "the tab changed while this was being entered"
FIGURES = ("demand_amount", "demand_date", "offer_amount", "offer_date")
#: The delivery's run block (``run_record``): the Operator's own, by code.
EVENT = "workrunner_delivery"
#: Why a row is entered again next run, and the firm told nothing now.
NOT_TAKEN = "the tab could not be updated"
HELD_WRITE = "the Operator could not enter it after three tries"


def _log(msg: str) -> None:
    print(msg, file=sys.stderr)


def _against(want: dict[str, Any], row: dict[str, Any]) -> str:
    """``written``: every figure we write is already on the row (an earlier attempt's write landed);
    ``free``: none of them is filled yet; ``changed``: someone else's figure is there."""
    figs = {k: v for k, v in want.items() if k in FIGURES}
    have = {k: norm(k, row.get(k)) for k in figs}
    if all(have[k] == norm(k, v) for k, v in figs.items()):
        return "written"
    if all(have[k] in (None, "") for k in figs):
        return "free"
    return "changed"


def _mapped(status: str, entry: dict[str, Any]) -> dict[str, Any]:
    """One entry's outcome from the connector's answer (the old lane's ``_write`` mapping)."""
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
            "retry": True,
        }
    return {"status": "not_entered", "reason": NOT_TAKEN, "retry": True}


def write_group(layout: Any, seat: Any, mid: str, g: dict[str, Any]) -> dict[str, Any]:
    """One file's rows: the tab read again, then one connector call for what is still to write."""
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
        seen = _against(e["fields"], rows.get(int(e["row"])) or {})
        if seen == "written":
            out.append({"status": "written", "row": e["row"], "read_back": True})
        elif seen == "changed":
            out.append({"status": "not_entered", "reason": TAB_CHANGED, "row": e["row"]})
        else:
            out.append(None)
            args.append({"row": e["row"], **e["fields"]})
            where.append(i)
    stale = False
    if args:
        details = g["details"] if not tab["rows"] and not tab.get("details") else ""
        res = layout.add_negotiation_rows(mid, args, plaintiff_index=g["pidx"], details=details)
        status = res.get("status") if isinstance(res, dict) else "refused"
        entries = (res.get("entries") or []) if isinstance(res, dict) else []
        for k, i in enumerate(where):
            got = _mapped(str(status), entries[k] if k < len(entries) else {})
            out[i] = {**got, "row": g["entries"][i]["row"], "read_back": got["status"] == "written"}
        if status == "written":
            stale = not _refresh_summary(layout, mid, g["pidx"], res)
    return {"entries": out, "summary_stale": stale}


def _refresh_summary(layout: Any, mid: str, pidx: int, res: dict[str, Any]) -> bool:
    """An Operator-written summary brought in line with the tab (``summary``); False only when such a
    summary was left stale. A firm-written summary is never touched."""
    view = res.get("negotiation") or {}
    new = summary_mod.refreshed(view.get("details"), view.get("rows") or [], {})
    if new is None:
        return True
    try:
        got = layout.refresh_operator_details(mid, new, view.get("details"), plaintiff_index=pidx)
    except Exception as exc:  # noqa: BLE001 - the rows are in; a stale summary is reported, never a crash
        got = {"status": "refused", "reason": type(exc).__name__}
    return isinstance(got, dict) and got.get("status") in ("written", "nothing_to_write")


def _state(
    state: Any, mp: dict[str, Any], offers: list[dict[str, Any]], read: list[str], job_id: str, delivered: Any
) -> None:
    """The matter's state set to the plan's values (a repeat sets the same), its record of the offers the
    firm is told of, then its cursor."""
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
    offer_check.remember(state, mp["held"])
    if mp.get("announce") is not None:
        told_mod.record(state, mid, offers, read, job_id, delivered=delivered)
    arrivals.commit(state_mod.LANE, mid, mp["cursor"], data=state)


def _outcome(n: dict[str, Any], done: dict[str, Any]) -> dict[str, Any] | None:
    """What a notice's row became (None for a fixed notice)."""
    if n["type"] == "fixed":
        return None
    return done[n["group"]]["entries"][n["entry"]]


def _text(n: dict[str, Any], done: dict[str, Any]) -> tuple[str, str]:
    """A notice's status and words."""
    if n["type"] == "fixed":
        return "not_entered", n["text"]
    g = done[n["group"]]
    got = g["entries"][n["entry"]]
    status = "entered" if got["status"] == "written" else "not_entered"
    rec = {**got, "event": n["event"], "status": "written" if status == "entered" else "not_entered"}
    rec["summary_stale"] = g["summary_stale"]
    if n["type"] == "acceptance":
        return status, notice_mod.acceptance(n["matter"], n["doc"], n["event"], rec, n["plaintiff"])
    return status, notice_mod.compose(n["matter"], n["doc"], rec, n["plaintiff"])


def _settled(
    mp: dict[str, Any], done: dict[str, Any], before: dict[str, Any], job_id: str, delivered: Any
) -> dict[str, Any]:
    """The matter's plan as the writes left it: each file a row of which the tab did not take kept new for the
    next run (its notices not sent), or after the last try held for SMD; the notices to send (none for an offer
    another job's record already holds); the offers to record; and the documents decided to the end."""
    mp = {**mp, "attempts": dict(mp["attempts"]), "held": list(mp["held"]), "counts": dict(mp["counts"])}
    again: set[str] = set()
    for g in mp["groups"]:
        fid = g["file_id"]
        if not any(e and e.get("retry") for e in done[g["key"]]["entries"]):
            mp["attempts"][f"{state_mod.WRITE_KEY}{fid}"] = None
            continue
        n = int((mp.get("write_attempts") or {}).get(fid) or 0) + 1
        if n < scan_mod.MAX_ATTEMPTS:
            mp["attempts"][f"{state_mod.WRITE_KEY}{fid}"] = n
            again.add(fid)
            continue
        mp["attempts"][f"{state_mod.WRITE_KEY}{fid}"] = None
        for i, e in enumerate(done[g["key"]]["entries"]):
            if e and e.get("retry"):
                f = g["entries"][i]["fields"]
                mp["held"].append(
                    {"matter_id": mp["matter"]["id"], "matter_number": mp["matter"]["number"], "file_id": fid,
                     "file": "", "by": "", "kind": "offer" if f.get("offer_amount") or f.get("offer_date") else "demand",
                     "amount": f.get("offer_amount") or f.get("demand_amount"),
                     "date": f.get("offer_date") or f.get("demand_date"), "reason": HELD_WRITE,
                     "channel": "triage", "held_by": "code", "retry": False}
                )  # fmt: skip
                mp["counts"]["offers_held_final"] = int(mp["counts"].get("offers_held_final") or 0) + 1
    others = [k for k in before["offers"] if k.get("job") != job_id]
    send, offers = _stale(before, job_id, delivered)
    offers += list((mp.get("announce") or {}).get("seed") or [])
    for n in mp["notices"]:
        got = _outcome(n, done)
        if got is not None and got["status"] == "already_present":
            continue  # on the tab already
        offer = n.get("offer")
        if offer and any(told_mod.same_offer(offer, k) for k in others):
            continue
        status, text = _text(n, done)
        out = {"matter_id": n["matter"]["id"], "matter_number": n["matter"]["number"], "status": status, "text": text}
        send.append(out)
        if offer:
            offers.append({**offer, "notice": out})
    if again:
        mp["cursor"] = [r for r in mp["cursor"] if r["id"] not in again]
    files = (mp.get("announce") or {}).get("files") or {}
    read = [sha for sha in (mp.get("announce") or {}).get("read") or [] if files.get(sha) not in again]
    return {"plan": mp, "send": send, "offers": offers, "read": read, "again": again}


def _stale(before: dict[str, Any], job_id: str, delivered: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The notices another job kept pending and never delivered (``told.stale``), sent by this job, and their
    offers kept again under it."""
    send, offers = [], []
    for o in told_mod.stale(before, job_id, delivered):
        send.append(dict(o["notice"]))
        offers.append({k: v for k, v in o.items() if k not in ("job", "pending", "on")})
    return send, offers


def _delivered(lane: Any) -> Any:
    """Whether a job's delivery was taken: its daemon state says ``delivered``."""

    def got(job: str) -> bool:
        try:
            return str(lane._daemon_state(str(job)).get("state") or "") == "delivered"
        except (OSError, ValueError):
            return False

    return got


def _write_rows(lane: Any, job_id: str, layout: Any, seat: Any, mp: dict[str, Any], done: dict[str, Any]) -> None:
    """The matter's rows, each file's group once (a repeated confirm skips a group already written)."""
    for g in mp["groups"]:
        if g["key"] in done:
            continue
        try:
            done[g["key"]] = write_group(layout, seat, mp["matter"]["id"], g)
        except Exception as exc:
            raise Transient(f"a matter's Negotiation Details could not be written now ({type(exc).__name__})") from exc
        lane._write_state(job_id, **{WRITES: done})


def _record_hold(state: Any, mid: str, number: str, why: str) -> bool:
    """The hold for SMD on a matter whose record cannot be read, kept in ``held.json`` with the sha256 of the
    record's bytes. True (page SMD) only when this version of the bytes was not held before."""
    sha = told_mod.digest(state, mid)
    have = state_mod.load(state / state_mod.HELD, [])
    have = have if isinstance(have, list) else []
    mine = [h for h in have if isinstance(h, dict) and h.get("matter_id") == mid and h.get("kind") == "record"]
    if any(h.get("record_sha") == sha for h in mine):
        return False
    keep = [h for h in have if not any(h is m for m in mine)]
    keep.append({"matter_id": mid, "matter_number": number, "file_id": "", "file": "", "by": "", "kind": "record",
                 "amount": None, "date": None, "reason": f"{RECORD_UNREADABLE} ({why})", "record_sha": sha,
                 "channel": "triage", "held_by": "code", "retry": False})  # fmt: skip
    state_mod.dump(state / state_mod.HELD, keep)
    return True


def _unmoved(state: Any, mp: dict[str, Any], why: str) -> dict[str, Any]:
    """A matter whose record cannot be read: nothing written, sent, kept or moved; SMD paged once per version of
    the record's bytes."""
    m = mp["matter"]
    paged = _record_hold(state, m["id"], str(m.get("number") or ""), why)
    return {"plan": {"counts": {"offers_held_final": int(paged), "matters_waiting": 1}}, "send": [], "again": set()}


def _counts(plan: dict[str, Any], done: dict[str, Any], settled: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {"matters_total": int(plan["counts"]["matters_total"]), "offers_reviewed": 0}
    for st in settled:
        for k, v in st["plan"]["counts"].items():
            counts[k] = counts.get(k, 0) + int(v)
    entries = [e for g in done.values() for e in g["entries"]]
    counts["rows_read_back"] = sum(1 for e in entries if e.get("read_back"))
    counts["rows_readback_mismatch"] = sum(1 for e in entries if e.get("mismatch"))
    counts["rows_entered_again_next_run"] = sum(len(st["again"]) for st in settled)
    return counts


def apply(lane: Any, job_id: str, plan: dict[str, Any]) -> None:
    """The rows, each matter's state, record and cursor, then the notices and the delivered record."""
    from ..negotiation_lane import report

    env = workspace_take.envelope(lane, job_id)
    seat = plan_by_workspace.open_seat(lane)
    layout = seat_view.bind_layout(seat, str(env.get("negotiation_design") or "") or None)
    state = state_mod.state_dir(getattr(lane, "state_dir", None))
    done = dict(lane._daemon_state(job_id).get(WRITES) or {})
    delivered = _delivered(lane)
    mids = [mp["matter"]["id"] for mp in plan["matters"]]
    waiting = [mid for mid in told_mod.pending_matters(state) if mid not in mids]
    with told_mod.locked(state, mids + waiting) as held:
        settled, planned = [], []
        for mp in plan["matters"]:
            mid = mp["matter"]["id"]
            if mid not in held:
                if any(g["key"] in done for g in mp["groups"]):
                    # This job wrote rows here already: leaving it would lose their notices. Run again later.
                    raise Transient("a matter's record is held by another confirm; this one is run again")
                continue  # another confirm holds it: nothing written, recorded or sent; the next run tries it
            try:
                before = told_mod.announced(state, mid)
            except told_mod.Unreadable as exc:
                settled.append(_unmoved(state, mp, str(exc)))
                continue
            _write_rows(lane, job_id, layout, seat, mp, done)
            st = _settled(mp, done, before, job_id, delivered)
            _state(state, st["plan"], st["offers"], st["read"], job_id, delivered)
            settled.append(st)
            planned.append(mid)
        for mid in (m for m in waiting if m in held):
            try:
                rec = told_mod.announced(state, mid)
            except told_mod.Unreadable as exc:
                settled.append(_unmoved(state, {"matter": {"id": mid, "number": ""}}, str(exc)))
                continue
            send, offers = _stale(rec, job_id, delivered)
            if send:
                told_mod.record(state, mid, offers, [], job_id, delivered=delivered)
                settled.append({"plan": {"counts": {}}, "send": send, "again": set()})
                planned.append(mid)
        state_mod.drop_legacy(state)
        counts = _counts(plan, done, settled)
        verdict = {
            "verdict": "delivered",
            "stage": "report",
            "cents": int(plan["cents"]),
            **counts,
            "notices": [n for st in settled for n in st["send"]],
            "proof": offer_check.proof(counts, {}),
        }
        got = report(lane, job_id, verdict, run=run_record.block(EVENT, by="code", with_release=True))
        if got == "delivered":
            for mid in planned:
                told_mod.mark_told(state, mid, job_id)
    queued = lane.queue / f"{job_id}.json"
    if queued.is_file():
        smd_stop.set_aside(lane, queued, job_id, "delivered by the firm's workspace")


__all__ = ["EVENT", "HELD_WRITE", "NOT_TAKEN", "TAB_CHANGED", "WRITES", "apply", "write_group"]
