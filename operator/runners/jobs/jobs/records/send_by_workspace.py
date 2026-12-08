"""The seat sends the records the firm's workspace chose: one review row, through the seat's own route.

    python -m jobs.records.send_by_workspace <job_id> <record.json> --by workrunner --dry-run
    python -m jobs.records.send_by_workspace <job_id> <record.json> --by workrunner --confirm <digest> --plan <plan>

The dry run prints both: ``digest`` (the record: what the workspace chose) and ``plan`` (the reply:
what the seat made of it, :func:`plan_digest`). The confirm repeats both; a plan that differs now
(a file renamed or moved since the check) is ``changed`` and nothing is sent.

WHY (2026-12-07). The records kind moves onto the rebuilt job runner in the
firm's workspace. The workspace decides which of the matter's files answer each
item asked for; it never sends, and never supplies a byte that is sent. It
passes VALUES (``send_check.parse_record``: file ids, page ranges, a reason and
the request's own words per item, the sha256 and size of each file as it read
it) to this one root command, which does on the seat what the records lane's
report does after a run (``records_lane``), through the same three writes:

1. the matter re-listed and each file fetched by id, its own record naming the
   envelope's matter, compared with what the workspace read, checked and cut
   (``send_check``); the reply's words are code's, from the seat's own names;
2. each cut spooled ONCE through the broker's ``attachment_put``
   (``records_lane.spooled``), and the ONE review row written, its id saved
   before it is (``records_lane.review_row``);
3. ROOT's approve only where the review hold allows it today
   (``records_lane.decision_for``): a ``delivered`` reply, on a seat whose
   ``matter_file_delivery`` no longer asks for SMD review (``review_first``).
   A request for a record about someone other than the matter's client
   (``for_another_person``) is ``held``: its row carries no file and waits for
   SMD, as the old route's does.

Then the ledger moves ``running`` -> ``review``, the take's queued copy of the
envelope is set aside, and the job's daemon state is ``review`` with the lane's
own review watch: the gateway's sweeper sends an approved row through
``msgraph_reply`` with the ``records_reply`` mark at its first POST, and the
watch records ``delivered`` (or ``failed`` and pages SMD) from the row's status.
The recipient and the thread are the envelope's, never the record's.

ONCE. Only an open take is sent (``workspace_take.mine``, the row ``running``
with a ``workrunner`` reason). A live run needs ``--confirm`` with the dry run's
digest, which covers the job, the recipient and thread, the matter and every
value of the record, never the row's state. The digest and the plan are saved
before the first write; a repeat of that confirm after a lost answer finishes
what was cut short (the same spool handles, the same row) or, once all of it
landed, writes nothing and says so. A different record after the first write is
refused: one row per job, ever.

EXIT: 0 done, a dry run printed, or already sent (``"already": true``); 2 refused
(nothing written: SMD looks); 3 a write failed partway, or a read of the matter
failed for now (a 5xx, a 429, a timeout: ``"retry": true``), and the same command
run again finishes it; 5 the matter changed since the workspace read it (a selected
file's bytes, a file gone from the listing or answering 404, or the reply the seat
would send now differs from the dry run's ``plan``): nothing written, the workspace
selects again.

Root only, on the seat, with the jobs venv's python, like ``deliver_by_smd``:
the daemon's environment names this needs are read from the running daemon
(``hand_delivery.daemon_env``). A dry run fetches and cuts in a folder it removes,
and writes nothing else, so it needs no take: it runs for a job still waiting (a
hold-and-check run reads one before anything is taken) or one the work runner runs.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from .. import daemon as daemon_mod, hand_delivery, hand_notify, seat_config, smd_stop, workspace_take
from ..broker_client import BrokerError
from ..hand_delivery import Refused
from . import send_check
from .workspace_job import BINDING

WORKRUNNER = workspace_take.STATE
DONE, REFUSED, PARTWAY, CHANGED = 0, 2, 3, 5
STAGE = "send"
#: The daemon environment this reads (``daemon.build``, the records lane, Smokeball, the review dirs).
ENV = (
    daemon_mod.SOCKET_ENV,
    seat_config.SLUG_VAR,
    daemon_mod.RUN_DIR_ENV,
    "SMD_RECORDS_QUEUE_DIR",
    "JOBS_RECORDS_INPUTS_DIR",
    "SMD_CUSTOMER_YAML",
    "SMD_MATTER_FILE_REVIEW_DIR",
    "SMD_MATTER_FILE_DECISIONS_DIR",
    *hand_notify.SMOKEBALL_ENV,
)


def record_digest(env: dict[str, Any], fields: dict[str, Any]) -> str:
    """What would be sent, by whom to whom: the job, the recipient and thread (the
    envelope's), the matter and every value of the record. Never the row's state."""
    return hand_delivery.digest(
        {
            "job": fields["job_id"],
            "to": str(env.get("requester") or "").lower(),
            "thread": str(env.get("message_ref") or ""),
            "matter": fields["matter_id"],
            "cents": fields["cents"],
            "items": fields["items"],
            "held": fields["held"],
            "by": WORKRUNNER,
        }
    )


def resolve_matter(env: dict[str, Any], client: Any) -> str:
    """The envelope's one matter as the seat resolves it: its id, or its number naming exactly one
    open or pending matter (``run.matter_by_number``, the records lane's own resolution). The
    workspace's listing read calls this too, so the matter it lists is the one this sends from.
    Raises :class:`Refused` when the envelope names none, or the number names none or several."""
    from .job import _NUMBER, _UUID
    from .outcome import RecordsFailed, RecordsHold
    from .run import matter_by_number

    raw = " ".join(str(env.get("matter_id") or "").split())
    if _UUID.match(raw):
        return raw.lower()
    if not raw or not _NUMBER.match(raw):
        raise Refused("the job's envelope names no matter; nothing is sent")
    try:
        return matter_by_number(client, raw)
    except (RecordsHold, RecordsFailed) as exc:
        raise Refused(str(exc)) from exc


def _gate(lane: Any, job_id: str, dig: str) -> dict[str, Any]:
    """The open take, or the take this very send already moved to ``review``. Refused otherwise."""
    row, st = workspace_take.mine(lane, job_id, WORKRUNNER, BINDING)
    saved = st.get("sending") or {}
    if saved and saved.get("digest") != dig:
        raise Refused(f"job {job_id} is already being sent with another record; one reply per job")
    mid_send = bool(saved) and row.get("state") == "review" and row.get("review_id") == (st.get("row") or {}).get("id")
    if not (workspace_take.ours(row) or mid_send):
        raise Refused(f"job {job_id} is {row.get('state')}; only a job the workspace runs is sent")
    return row


def _dry_gate(lane: Any, job_id: str) -> None:
    """A dry run writes nothing, so it needs no take: a hold-and-check run reads a job still
    waiting. It runs for a job of this lane that is waiting (its row ``queued``, never claimed
    by the seat's own route) or that the work runner has taken; refused for any other."""
    row, st = workspace_take.row_of(lane, job_id, BINDING), lane._daemon_state(job_id)
    taken = st.get("state") == WORKRUNNER and st.get("taken_by") == WORKRUNNER and workspace_take.ours(row)
    waiting = row.get("state") == BINDING.waiting and not st.get("claimed") and st.get("state") != WORKRUNNER
    if not (taken or waiting):
        raise Refused(f"job {job_id} is {row.get('state')}; only a waiting job or one the workspace runs is checked")


def _verdict(fields: dict[str, Any], results: list[dict[str, Any]], cuts: list[dict[str, Any]]) -> dict[str, Any]:
    items = [{"n": r["n"], "outcome": r["outcome"], "files": len(r.get("attached") or [])} for r in results]
    reason = send_check.hold_reason(fields)
    if reason:
        return {"verdict": "held", "stage": STAGE, "reason": reason, "items": items, "cents": fields["cents"]}
    proof: dict[str, Any] = {
        "readback": "confirmed",
        "files": [{k: c[k] for k in ("name", "file_id", "size", "sha256")} for c in cuts],
        "review": "code_only",
        "review_cents": 0,
        "review_model": "",
        **({} if cuts else {"nothing_to_file": True}),
    }
    return {"verdict": "delivered", "stage": STAGE, "items": items, "cents": fields["cents"], "proof": proof}


def compose(lane: Any, job_id: str, fields: dict[str, Any], seat: send_check.Seat) -> dict[str, Any]:
    """The checks on the seat, the cuts, the reply and its verdict. A held request (another person,
    or the workspace's check held an item) fetches nothing and attaches nothing."""
    from .assemble import compose as held_words

    if send_check.hold_reason(fields):
        results = [{"n": i["n"], "outcome": "held"} for i in fields["items"]]
        text, html = held_words("", "", held=True)
        facts = {"reply_text": text, "reply_html": html}
    else:
        seat.read_listing()
        results = send_check.outcomes(seat, fields["items"])
        facts = send_check.reply(results)
    v = _verdict(fields, results, seat.cuts)
    reviews = v["verdict"] != "delivered" or lane._review_by_smd()
    return {"verdict": v, "cuts": list(seat.cuts), "facts": facts, "results": results, "smd_reviews_first": reviews}


def plan(
    lane: Any, job_id: str, rec: Any, *, by: str, client: Any, data: Path, dry_run: bool = False
) -> dict[str, Any]:
    """Every check, and what would be sent; cuts are written into ``data``. Raises
    :class:`Refused` or :class:`send_check.Changed`. A dry run needs no take (:func:`_dry_gate`);
    a live one needs the open take (:func:`_gate`)."""
    if by != WORKRUNNER:
        raise Refused(f"only the work runner sends this way (--by {WORKRUNNER})")
    env = workspace_take.envelope(lane, job_id)
    if not env.get("requester") or not env.get("message_ref") or not env.get("request_text"):
        raise Refused("the job's envelope lacks its requester, its thread or its request; nothing is sent")
    fields = send_check.parse_record(rec, job_id, str(env["request_text"]))
    dig = record_digest(env, fields)
    st = lane._daemon_state(job_id)
    if st.get("sent_digest") == dig:
        return {"job_id": job_id, "digest": dig, "already": True}
    if dry_run and not st.get("sending"):
        _dry_gate(lane, job_id)
    else:
        _gate(lane, job_id, dig)
    saved = (st.get("sending") or {}).get("plan")
    if isinstance(saved, dict):
        return {"job_id": job_id, "digest": dig, **saved}  # what the first confirm saved; nothing fetched again
    mid = resolve_matter(env, client)
    if mid != fields["matter_id"]:
        raise Refused("the record's matter is not the job's matter; nothing is sent")
    from .firm import RecordsConfigError, load

    try:
        marks = load(lane.inputs_dir).internal_marks()
    except RecordsConfigError as exc:
        raise Refused(f"the records inputs are not usable on this seat ({exc}); nothing is sent") from exc
    built = compose(lane, job_id, fields, send_check.Seat(client=client, matter_id=mid, data=data, marks=marks))
    return {"job_id": job_id, "digest": dig, "matter_id": mid, **built}


def plan_digest(p: dict[str, Any]) -> str:
    """What the reply IS, as the seat composed it: each cut (sha256, name, pages, page count), each
    item's outcome, the verdict and the reply's words. The record's digest covers what the workspace
    chose; this one covers what the seat made of it, so a file renamed, or moved into an internal
    folder, between the checked dry run and the confirm is never sent unseen (``--plan``)."""
    return hand_delivery.digest(
        {
            "cuts": [[c["sha256"], c["name"], c["pages"], c["page_count"]] for c in p["cuts"]],
            "items": [[r["n"], r["outcome"]] for r in p["results"]],
            "verdict": p["verdict"]["verdict"],
            "reply_text": p["facts"]["reply_text"],
            "reply_html": p["facts"]["reply_html"],
        }
    )


def page_once(lane: Any, job_id: str) -> None:
    """A held reply pages SMD once: after its final state write, recorded by ``alert_sent``, so a
    repeat after a crash between the two pages then, and never twice."""
    from .lane_writes import held_alert

    st = lane._daemon_state(job_id)
    v = (st.get("reported") or {}).get("verdict") or {}
    if v.get("verdict") == "held" and not st.get("alert_sent"):
        held_alert(lane, job_id, str(v.get("reason") or ""))
        lane._write_state(job_id, alert_sent=True)


def apply(lane: Any, job_id: str, p: dict[str, Any]) -> None:
    """The writes, each saved before the next (``records_lane``'s order): the plan, each
    spool, the row, ROOT's approve where the hold allows it, the ledger, the envelope set
    aside, and last the daemon state the lane's review watch reads."""
    from .lane_writes import decision_for, review_row, spooled

    jd = lane.job_dir(job_id)
    saved = {k: p[k] for k in ("matter_id", "verdict", "cuts", "facts", "results", "smd_reviews_first")}
    lane._write_state(job_id, sending={"digest": p["digest"], "plan": saved})
    (jd / "data").mkdir(exist_ok=True)
    (jd / "data" / "matter.json").write_text(json.dumps({"matter_id": p["matter_id"]}), encoding="utf-8")
    v = p["verdict"]
    files = [spooled(lane, job_id, jd, c, False) for c in p["cuts"]]
    row = review_row(lane, job_id, v, p["facts"], files, False)
    decision = decision_for(lane, job_id, v["verdict"], row)
    delivery = {"review_id": row["id"], "digest": row["digest"], **({"decision": decision} if decision else {})}
    fields = {k: v[k] for k in ("verdict", "stage", "cents", "items")}
    fields.update({"delivery": delivery, **({"reason": v["reason"]} if v.get("reason") else {})})
    if (lane.broker.status(job_id) or {}).get("state") != "review":
        lane.broker.record(job_id, None, fields)
    queued = lane.queue / f"{job_id}.json"
    if queued.is_file():
        smd_stop.set_aside(lane, queued, job_id, "sent by the firm's workspace")
    lane._write_state(
        job_id,
        state="review",
        reported={"verdict": v},
        review_watch={"id": row["id"], "since": lane.clock(), "alerted": False},
        sent_digest=p["digest"],
    )
    page_once(lane, job_id)


def shown(p: dict[str, Any], *, dry_run: bool) -> dict[str, Any]:
    """The one JSON object printed: what is sent, never the bytes."""
    if p.get("already"):
        return {"dry_run": dry_run, "job_id": p["job_id"], "digest": p["digest"], "already": True}
    from records_contract import batches as batches_mod
    from records_contract.replies import label

    items = []
    for r in p["results"]:
        attached = [{k: c[k] for k in ("name", "pages", "page_count", "size")} for c in r.get("attached") or []]
        named = [*(r.get("refused") or []), *(r.get("candidates") or []), *(r.get("files") or [])]
        listed = [label(f) for f in named]
        items.append({"n": r["n"], "outcome": r["outcome"], "attached": attached, "listed": listed})
    return {
        "dry_run": dry_run,
        "job_id": p["job_id"],
        "digest": p["digest"],
        "plan": plan_digest(p),
        "verdict": p["verdict"]["verdict"],
        "smd_reviews_first": p["smd_reviews_first"],
        "items": items,
        "replies": len(batches_mod.split(p["cuts"])) or 1,
        "reply_text": p["facts"]["reply_text"],
    }


def run(
    lane: Any,
    job_id: str,
    rec: Any,
    *,
    dry_run: bool,
    confirm: str | None,
    by: str,
    client: Any,
    plan_seen: str | None = None,
) -> int:
    """Plan, print one JSON object, and (not a dry run) apply. See the module's EXIT."""
    try:
        if lane is None:
            raise Refused("this seat runs no records lane; nothing was written")
        from .lane_writes import SEND_SCRATCH, sweep_send_scratch

        sweep_send_scratch(Path(lane.run_dir), lane.clock())  # a killed run's leftovers, past their hour
        if dry_run:
            # In the seat's run dir, root's own: a waiting job has no job dir yet, and the folder goes either way.
            with tempfile.TemporaryDirectory(prefix=f"{SEND_SCRATCH}{job_id}-", dir=lane.run_dir) as tmp:
                p = plan(lane, job_id, rec, by=by, client=client, data=Path(tmp), dry_run=True)
        else:
            if not confirm or not plan_seen:
                raise Refused("a live run needs --confirm <digest> and --plan <plan> from a dry run of the same record")
            data = lane.job_dir(job_id) / "data"
            p = plan(lane, job_id, rec, by=by, client=client, data=data)
            if not p.get("already") and confirm != p["digest"]:
                raise Refused("--confirm is not this record's digest; run the dry run again")
            if not p.get("already") and plan_seen != plan_digest(p):
                raise send_check.Changed("what the seat would send now is not what the dry run showed (--plan)")
    except send_check.Changed as exc:
        print(json.dumps({"ok": False, "changed": True, "reason": str(exc)}))
        return CHANGED
    except send_check.Transient as exc:
        print(json.dumps({"ok": False, "retry": True, "reason": str(exc)}))
        return PARTWAY
    except (Refused, OSError, ValueError, BrokerError) as exc:
        print(json.dumps({"ok": False, "refused": str(exc)}))
        return REFUSED
    if dry_run or p.get("already"):
        if p.get("already") and not dry_run:
            page_once(lane, job_id)  # a crash after the final state write and before the page
        print(json.dumps(shown(p, dry_run=dry_run)))
        return DONE
    try:
        apply(lane, job_id, p)
    except (BrokerError, OSError) as exc:
        print(json.dumps({"ok": False, "partway": str(exc)}))
        return PARTWAY
    print(json.dumps({**shown(p, dry_run=False), "ok": True}))
    return DONE


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="jobs.records.send_by_workspace", description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("job_id")
    ap.add_argument("record", help="JSON: job_id, matter_id, cents?, items (send_check.parse_record)")
    ap.add_argument("--by", required=True, help=f"'{WORKRUNNER}': the work runner, from the firm's workspace")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="print what would be sent and its digest")
    mode.add_argument("--confirm", default=None, help="the digest the dry run printed")
    ap.add_argument("--plan", default=None, help="with --confirm: the plan digest the dry run printed")
    a = ap.parse_args(argv)
    if a.plan and a.dry_run:
        ap.error("--plan goes with --confirm")
    _exit_on_signals()
    for k, v in hand_delivery.daemon_env([n for n in ENV if not os.environ.get(n)]).items():
        os.environ[k] = v
    from smokeball_connector.client import build_client_from_env

    from ..records_lane import build_lane

    try:
        rec = hand_delivery.read_record(a.record)
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "refused": f"the record cannot be read: {exc}"}))
        return REFUSED
    lane = build_lane(daemon_mod.build())
    client = build_client_from_env()
    return run(
        lane, a.job_id, rec, dry_run=a.dry_run, confirm=a.confirm, by=a.by.strip(), client=client, plan_seen=a.plan
    )


def _exit_on_signals() -> None:
    """SIGTERM and SIGHUP (the workspace's wall, a dropped ssh) end the run through ``SystemExit``,
    so the temporary folders holding the matter's bytes are removed by their own context managers.
    A SIGKILL leaves them: the next run and the records lane's tick remove one past its hour."""
    import signal

    def stop(signum: int, _frame: Any) -> None:
        raise SystemExit(128 + signum)

    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, stop)


__all__ = [
    "CHANGED",
    "DONE",
    "ENV",
    "PARTWAY",
    "REFUSED",
    "WORKRUNNER",
    "apply",
    "main",
    "page_once",
    "plan",
    "plan_digest",
    "record_digest",
    "resolve_matter",
    "run",
]


if __name__ == "__main__":
    sys.exit(main())
