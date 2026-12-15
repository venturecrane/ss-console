"""Carry one hand-over row from a client's seat through the general kind ``as_asked``, and back.

    python -m workrunner_adapters.handover_job <owed id> --seat-app hermes-<slug> --repo <checkout>
        --home <dir> [--pack law_ca] [--cap-usd N]

Run on the client's ops workspace by bin/ops-workrunner-run (the claim's kind ``as_asked``), under ops-job
(docs/plans/job-runner/workspace-handoff.md, sections 2 to 5). This driver:

1. reads the open row from the seat (seat_handover ``handover_row``): the request's envelope, the matter,
   why it was handed over, and the documents the thread delivered; a row closed meanwhile ends
   ``already_delivered`` (another route delivered it), one back with SMD ends ``handover_not_ours``;
2. reads back every document on the matter tied to the request (on_matter.py: the thread's deliveries before
   it, and what the job it took over filed for it), into ``request/on_matter.json`` and ``delivered/``. The
   job taken over is never resumed: the agents do the whole request again from the request email, told what
   is already filed. When that job already filed AND replied, the row ends ``already_answered``; a filing of
   it whose outcome cannot be read ends the row before any spend;
3. lays out the rest of the inputs under ``<home>/<id>/inputs``: the request email and its thread, read by id
   from the Operator's mailbox up to the claim (``request/request.txt``, ``request/thread.txt``; seat_handover
   ``handover_mail``), the matter's files, the firm's base and examples for the row's document class, and its
   rules;
4. runs the REAL runner on ``as_asked`` with a Doorway that files only on the row's matter (seat_doorway)
   and the walled agent, with no ``reply_to``: the runner sends nothing. The kind's gate holds the agent's
   manifest to the facts and files only what is not already on the matter at its sha;
5. finished: records the delivery on the seat (``handover_deliver``: every document of the manifest read back
   by id, filed now or already there, or the answer's checked sentences), and the seat sends the Operator's
   one reply in code;
6. ended on one of the closed could-not codes: the seat ends the row could-not and pages SMD
   (``handover_end``). What the agent saw stays here, in ``could_not.seen``; only the code leaves;
7. a run that failed and will not become a result (a stop not on the list, the job failed): the row ends
   ``work_not_finished`` the same way, at once. A deferral (a usage limit, no time left) or a seat that
   could not be read reaches nothing: the claim offers it again, and the seat's own deadline ends the row
   and pages if it never finishes (and a wall or a crash, which end this process, likewise).

Prints one line, ``WORKRUNNER_END <id> <code>``, with the codes the tick already knows, plus
``could_not:<code>``, which the claim ends done (the row is SMD's now, and paged): never handed over again.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner.core import intake, store
from workrunner.core.registry import Registry
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.ports.worker import Worker
from workrunner.standins.clock import SystemClock
from workrunner.standins.kit import standin_ports
from workrunner.standins.level import FixedLevel
from workrunner_adapters import on_matter
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_errors import set_call_deadline
from workrunner_adapters.seat_doorway import SeatDoorway
from workrunner_adapters.seat_home import write_whole
from workrunner_adapters.seat_job import _drive, ending
from workspace_broker.handover import WORKSPACE_COULD_NOT

#: Each thread message by its Graph id, beside thread.txt: what a delivery covers is read from it (:func:`covers`).
THREAD_IDS = "thread.json"
GENERAL_KINDS = Path(__file__).resolve().parents[1] / "packs" / "general" / "kinds"
KIND = "as_asked"
#: The seat's could-not codes a sitting may end a row with: imported from their one home
#: (``workspace_broker/handover.py`` ``WORKSPACE_COULD_NOT``: every code but the seat's own ``deadline``).
COULD_NOT = WORKSPACE_COULD_NOT
#: The runner's endings that are over for this sitting and will not become a result by waiting: a step's help
#: (a stop not on the list above, such as ``work_failed``), or the job failed or cancelled. The row ends
#: ``work_not_finished`` at once, paged. A deferral (a usage limit, no time left) and a seat that could not be
#: read are not here: the claim offers them again, and the seat's deadline ends the row if they never finish.
FINAL_ENDINGS = ("help_", "failed_", "cancelled_")
#: The kind's own wall (kind.toml ``[limits] wall_s``): the runner stops taking steps this long before it.
WALL_S = 3600
DELIVER_MARGIN_S = 300
DEFAULT_CAP_USD = 20.0
STARTED = time.monotonic()


def _seen(home: Path, code: str, tried: str) -> None:
    """What the sitting saw when it could not: kept here, beside the job, and never sent anywhere."""
    write_whole(home / "could_not.seen", json.dumps({"code": code, "tried": tried, "at": time.time()}))


def lay_out(seat: SeatCall, row: dict[str, Any], inputs: Path, delivered: dict[str, Any] | None) -> dict[str, Any]:
    """The run's inputs, once, beside the documents on the matter already laid out (on_matter.py).
    ``{"folders", "ok", "delivered", "error"?}``."""
    folders = {
        "request": inputs / "request",
        "matter_files": inputs / "matter",
        "firm_base": inputs / "base",
        "examples": inputs / "examples",
        "rules": inputs / "rules.txt",
    }
    if delivered is not None:
        folders["delivered"] = inputs / "delivered"
    if (inputs / ".ready").exists():
        return {"folders": folders, "ok": True, "delivered": delivered}
    for key in ("request", "matter_files", "firm_base", "examples"):
        folders[key].mkdir(parents=True, exist_ok=True)
    request, thread, ids = read_request(seat, row)
    write_whole(folders["request"] / "request.txt", request + "\n")
    write_whole(folders["request"] / "thread.txt", thread + "\n")
    write_whole(folders["request"] / THREAD_IDS, json.dumps(ids))
    pulled = seat("pull_matter", {"matter_id": row["matter_id"], "dest": str(folders["matter_files"])})
    klass = str(row.get("document_class") or "")
    library = {"ok": True}
    if klass:
        library = seat(
            "library", {"kind": klass, "base_dir": str(folders["firm_base"]), "examples_dir": str(folders["examples"])}
        )
    rules = seat("rules", {"kind": klass or "memo", "dest": str(folders["rules"])})
    ok = bool(request) and all(x.get("ok") for x in (pulled, library, rules))
    if ok:
        (inputs / ".ready").write_text("ready\n")
    return {"folders": folders, "ok": ok, "delivered": delivered, **({} if ok else {"error": "inputs_unreadable"})}


def _message(m: dict[str, Any]) -> str:
    head = f"From: {m.get('sender')}\nReceived: {m.get('received_at')}\nSubject: {m.get('subject')}"
    return f"{head}\n\n{str(m.get('text') or '').strip()}"


def read_request(seat: SeatCall, row: dict[str, Any]) -> tuple[str, str, list[dict[str, Any]]]:
    """(the request email, its thread up to the claim, each thread message by its Graph id with its words), read
    by id from the Operator's mailbox on the seat (seat_handover ``handover_mail``); text kept in this job's home
    only. When the mailbox cannot give it, the words the seat recorded with the row (a refused drafting
    request's envelope), and no thread."""
    got = seat("handover_mail", {"owed_id": str(row["id"])})
    if got.get("ok") and isinstance(got.get("request"), dict):
        thread = [m for m in got.get("thread") or [] if isinstance(m, dict)]
        own = str(got["request"].get("graph_message_id") or "")
        ids = [{"graph_message_id": str(m.get("graph_message_id") or ""), "text": str(m.get("text") or ""),
                "request": str(m.get("graph_message_id") or "") == own} for m in thread]  # fmt: skip
        return _message(got["request"]), "\n\n---\n\n".join(_message(m) for m in thread), ids
    env = row.get("envelope") or {}
    return str(env.get("request_text") or "").strip(), "", []


def within_caps(cap_usd: float, limits: Any) -> float:
    """The hand-over's dollar cap inside the firm's own (the Captain, 12-14): the lowest of this run's own cap, the
    firm's per-job cap and what its month has left, as the seat states them on the row (``limits``:
    ``per_job_cap_usd``, ``month_left_usd``, for the stopped job's lane; ``handover_return.limits``). The seat's
    ``lifted`` setting, which lifts the lanes' caps for the firm's own jobs, leaves the hand-over's own cap. A
    figure the seat does not state leaves the cap as it is; one that cannot be read counts as nothing left, so
    the hand-over never spends past a cap it could not read. Hitting the cap inside the run ends it
    ``could_not:cost_limit``: the row goes back to SMD, paged, and the firm is never asked about cost here."""
    if not isinstance(limits, dict) or limits.get("lifted") is True:
        return cap_usd  # the seat lifts every lane's caps for the firm's jobs: the hand-over's own cap alone
    if limits.get("unreadable"):
        return 0.0
    out = cap_usd
    for key in ("per_job_cap_usd", "month_left_usd"):
        if key not in limits or limits[key] is None:
            continue
        try:
            value = float(limits[key])
        except (TypeError, ValueError):
            return 0.0
        out = min(out, max(value, 0.0))
    return out


def run_runner(home: Path, row: dict[str, Any], doorway: SeatDoorway, worker: Worker, pack: str, cap_usd: float) -> str:
    state = home / "state"
    state.mkdir(parents=True, exist_ok=True)
    ports = standin_ports(state / "standins.db", clock=SystemClock())
    ports.doorway, ports.worker = doorway, worker
    ports.level = FixedLevel("handles")
    st = store.Store(state / "state.db")
    registry = Registry([GENERAL_KINDS])
    inputs = {"row": str(row["id"]), "matter": doorway.matter, "pack": pack}
    if row.get("document_class"):
        inputs["library_class"] = str(row["document_class"])
    job_id = intake.submit(
        st,
        registry,
        kind=KIND,
        inputs=inputs,
        routine_id=f"handover:{row['reason']}",
        reply_to=None,  # the runner sends nothing: the seat sends the one reply in code
        now=SystemClock().now(),
        submit_key=str(row["id"]),
        cost_cap_micros=int(cap_usd * 1_000_000),
    )
    runner = Runner(Runtime(st, registry, ports, state), slots=1)
    runner.start()
    try:
        _drive(runner, st, job_id, STARTED + WALL_S - DELIVER_MARGIN_S)
    finally:
        runner.close()
    (home / "runner-job").write_text(str(job_id))
    return ending(st.conn, job_id)


def _step_result(home: Path, step: str) -> dict[str, Any]:
    """The runner's saved result of one step of this hand-over's job ({} when none)."""
    st = store.Store(home / "state" / "state.db")
    try:
        job = int((home / "runner-job").read_text())
        got = st.conn.execute(
            "SELECT result_json FROM step_results WHERE job_id = ? AND step = ? ORDER BY committed_at DESC, rowid DESC",
            (job, step),
        ).fetchone()
    finally:
        st.conn.close()
    return json.loads(got[0]) if got else {}


def _answer(home: Path) -> tuple[str, list[dict[str, Any]]]:
    """The form and the checked answer sentences, from the runner's saved code_check result."""
    done = _step_result(home, "code_check")
    sentences = [
        {"sentence": s["sentence"], "page": s["page"], "file_name": shown(str(s["file"]))}
        for s in done.get("answer") or []
    ]
    return str(done.get("form") or ""), sentences


def shown(name: str) -> str:
    """A matter file's name as the firm knows it: the seat lays it out as "<id> <name>"."""
    head, _, rest = Path(name).name.partition(" ")
    return rest if rest and len(head) >= 8 and head.replace("-", "").isalnum() else Path(name).name


def _listed(home: Path) -> list[dict[str, Any]]:
    """The manifest's documents already on the matter at their sha, as the file step listed them (read back by id
    before the run): named in the one reply, never filed again."""
    return list(_step_result(home, "file").get("listed") or [])


def deliver(seat: SeatCall, home: Path, owed_id: str) -> str:
    """The one delivery: every document the manifest names, filed by this hand-over (its receipts) or already on
    the matter (listed), each read back by id; or the answer. A reply about new versions only says so; any other
    names the documents filed on the matter."""
    form, answer = _answer(home)
    receipts = json.loads((home / "filed.json").read_text()) if (home / "filed.json").exists() else {}
    files = [
        {
            "file_id": r.get("file_id"),
            "name": r.get("name") or r.get("document"),
            "bytes": r.get("bytes"),
            "sha256": r.get("sha256"),
            **({"revises": r["echo"]["revises"]} if (r.get("echo") or {}).get("revises") else {}),
        }
        for r in receipts.values()
    ]
    seen = {str(f["file_id"]) for f in files}
    files += [f for f in _listed(home) if str(f.get("file_id")) not in seen]
    if form != "answer":
        form = "revision" if files and all(f.get("revises") for f in files) else "new_document"
    record = {"owed_id": owed_id, "form": form, "files": files, "answer": answer, "covers": covers(home)}
    spent = spent_cents(home)
    if spent is not None:
        record["cents"] = spent
    got = seat("handover_deliver", {"record": record})
    if not got.get("ok"):
        return f"deliver_{got.get('error') or 'refused'}"
    if got.get("reply") not in REPLY_WENT:
        # Filed and recorded, but the firm was not told (a refused or failed send, "unknown"): never "delivered".
        # The seat reopens the row to SMD and pages (``handover.end_could_not``, ``reply_not_sent``).
        return could_not(seat, home, owed_id, "reply_not_sent", f"reply {got.get('reply')}")
    write_whole(home / "delivered.json", json.dumps({"owed_id": owed_id, "at": time.time(), "reply": got.get("reply")}))
    return "already_delivered" if got.get("already") else "delivered"


#: The outcomes of the seat's one reply (``job_note_send``) that mean the firm was told: sent now, or this reply
#: key's own reply already sent. Anything else (refused, failed, not owed, unknown) is not a delivery.
REPLY_WENT = ("sent", "already_sent")


def covers(home: Path) -> list[str]:
    """The other emails of the thread this delivery answers too: each one a need of the delivered manifest quotes
    from that email's own words and not from the request's (``request/thread.json``, by Graph id). Only these are
    closed as covered on the seat; any other request in the thread stays open and runs next."""
    from packs.general.handover.words import quote_in

    request_dir = home / "inputs" / "request"
    try:
        request = (request_dir / "request.txt").read_text(encoding="utf-8")
        thread = json.loads((request_dir / THREAD_IDS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    needs = [n for d in _step_result(home, "code_check").get("documents") or [] for n in d.get("needs") or []]
    return [
        str(m["graph_message_id"])
        for m in thread
        if isinstance(m, dict) and m.get("graph_message_id") and not m.get("request")
        and any(quote_in(str(m.get("text") or ""), n) and not quote_in(request, n) for n in needs)
    ]  # fmt: skip


def run_job(
    owed_id: str, *, home_root: Path, seat: SeatCall, make_worker: Callable[[], Worker], pack: str, cap_usd: float
) -> str:
    home = home_root / owed_id
    home.mkdir(parents=True, exist_ok=True)
    if (home / "delivered.json").exists():
        return "already_delivered"
    got = seat("handover_row", {"owed_id": owed_id})
    if not got.get("ok"):
        error = str(got.get("error") or "unread")
        return {"already_delivered": "already_delivered", "not_the_workspaces": "handover_not_ours"}.get(
            error, f"handover_row_{error}"
        )
    row = {**got["row"], "id": owed_id}  # the row asked for, by the id it was asked for under
    # The matter's number, for the hand-work task bin/ops-workrunner-run leaves when this ends could-not.
    write_whole(home / "matter", str(row.get("matter_number") or row.get("matter_id") or ""))
    said = row.get("original")
    original: dict[str, Any] = said if isinstance(said, dict) else {}
    if original.get("unreadable"):
        # What the job it took over did cannot be read: nothing is redone or sent on a guess (review of #4649).
        return could_not(seat, home, owed_id, "already_answered", "the job it took over cannot be read")
    if not row.get("matter_id"):
        return could_not(seat, home, owed_id, "matter_not_settled", "the row names no matter")
    try:
        mine = on_matter.this_request(home_root, original)
        rows, delivered = on_matter.lay_out(
            seat, str(row["matter_id"]), list(row.get("delivered") or []), mine, home / "inputs"
        )
    except on_matter.Unknown as exc:
        # A document for this request that cannot be read back: nothing is spent, nothing filed beside it.
        return could_not(seat, home, owed_id, "inputs_unreadable", str(exc))
    if original.get("replied") and any(r["from"] == on_matter.THIS for r in rows):
        # The job it took over already filed AND answered this request: nothing is redone, nothing is sent; the
        # row goes back to SMD, paged, to record it.
        return could_not(seat, home, owed_id, "already_answered", "the job it took over filed and replied")
    cap_usd = within_caps(cap_usd, row.get("limits"))
    if cap_usd <= 0:
        # The firm's month is spent: nothing is run or spent, and the row goes back to SMD, paged (an escalation).
        return could_not(seat, home, owed_id, "cost_limit", "the firm's monthly budget has nothing left")
    laid = lay_out(seat, row, home / "inputs", delivered)
    if not laid["ok"]:
        return could_not(seat, home, owed_id, "inputs_unreadable", str(laid.get("error") or ""))
    doorway = SeatDoorway(
        seat=one_folder(seat, home / "filed.json"),
        matter=str(row.get("matter_number") or row["matter_id"]),
        matter_id=str(row["matter_id"]),
        folders=laid["folders"],
        home=home,
        folder=f"Requested {time.strftime('%Y-%m-%d', time.localtime())} {owed_id[-6:]}",
        delivered=laid["delivered"],
    )
    end = run_runner(home, row, doorway, make_worker(), pack, cap_usd)
    if end == "finished":
        return deliver(seat, home, owed_id)
    # The runner's own cost question (core/spend.py on_limit) is never asked of the firm here: the cap ends it.
    code = "cost_limit" if end == "needs_firm:cost_limit" else end.removeprefix("help_")
    if code in COULD_NOT:
        return could_not(seat, home, owed_id, code, end)
    if end.startswith(FINAL_ENDINGS):
        return could_not(seat, home, owed_id, "work_not_finished", end)
    return end


def one_folder(seat: SeatCall, receipts: Path) -> SeatCall:
    """The seat as the hand-over's Doorway calls it: every new document of one hand-over goes in ONE folder. The
    Doorway files a new document beside documents already on the matter into their delivery's folder, and where
    that folder is not known (``""``) the seat makes a new one per call; so once this hand-over's first new
    document made its folder (its receipt in ``filed.json``), each later new document goes into that folder."""

    def call(op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "file" and not args.get("folder_id") and receipts.exists():
            made = [
                str(r["folder_id"])
                for r in json.loads(receipts.read_text() or "{}").values()
                if r.get("folder_id") and not r.get("in_flight") and not (r.get("echo") or {}).get("revises")
            ]
            if made:
                args = {**args, "folder_id": made[0]}
        return seat(op, args)

    return call


def spent_cents(home: Path) -> int | None:
    """What this hand-over's runner spent, in cents (metered spend only), or None when no run was recorded."""
    db = home / "state" / "state.db"
    if not db.exists():
        return 0
    from workrunner.core import spend

    st = store.Store(db)
    try:
        micros = sum(spend.spend_of(st.conn, int(r[0])) for r in st.conn.execute("SELECT id FROM jobs"))
    except Exception:  # noqa: BLE001 - an unread record is "not measured", never a crash of the ending
        return None
    finally:
        st.conn.close()
    return -(-micros // 10_000)


def could_not(seat: SeatCall, home: Path, owed_id: str, code: str, tried: str) -> str:
    """The row ended could-not on the seat, with what it spent; what was seen stays here."""
    _seen(home, code, tried)
    spent = spent_cents(home)
    got = seat("handover_end", {"owed_id": owed_id, "code": code, **({"cents": spent} if spent is not None else {})})
    return f"could_not:{code}" if got.get("ok") else f"handover_end_{got.get('error') or 'refused'}"


def main(argv: list[str] | None = None) -> int:
    from workrunner_adapters.seat_calls import RealSeat
    from workrunner_adapters.worker_cli import walled

    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.handover_job")
    ap.add_argument("owed_id")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--home", required=True)
    ap.add_argument("--pack", default="law_ca")
    ap.add_argument("--cap-usd", type=float, default=DEFAULT_CAP_USD)
    args = ap.parse_args(argv)
    scratch = Path(args.home) / args.owed_id / "readback"
    seat = RealSeat(args.seat_app, Path(args.repo), log=lambda line: print(line, file=sys.stderr), scratch=scratch)
    deadline = STARTED + WALL_S - DELIVER_MARGIN_S
    set_call_deadline(deadline)  # no seat call waits out a release past it
    end = run_job(
        args.owed_id,
        home_root=Path(args.home),
        seat=seat,
        make_worker=lambda: walled(deadline=deadline),
        pack=args.pack,
        cap_usd=args.cap_usd,
    )
    print(f"WORKRUNNER_END {args.owed_id} {end}")
    return 0 if end in ("delivered", "already_delivered") or end.startswith("could_not:") else 1


if __name__ == "__main__":
    raise SystemExit(main())
