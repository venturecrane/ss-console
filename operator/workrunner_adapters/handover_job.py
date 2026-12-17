"""Carry one hand-over row from a client's seat through the general kind ``as_asked``, and back.

    python -m workrunner_adapters.handover_job <owed id> --seat-app hermes-<slug> --repo <checkout>
        --home <dir> [--pack law_ca] [--cap-usd N]

Run on the client's ops workspace by bin/ops-workrunner-run (the claim's kind ``as_asked``), under ops-job
(docs/plans/job-runner/workspace-handoff.md, sections 2 to 5). This driver:

1. reads the open row from the seat (seat_handover ``handover_row``): the request's envelope, the matter,
   why it was handed over, and the documents the thread delivered; a row closed meanwhile ends
   ``already_delivered`` (another route delivered it), one back with SMD ends ``handover_not_ours``;
2. lays out the inputs under ``<home>/<id>/inputs``: the request email and its thread, read by id from the
   Operator's mailbox up to the claim (``request/request.txt``, ``request/thread.txt``; seat_handover
   ``handover_mail``), and the hold (``request/hold.txt``), the matter's
   files, the delivered documents (fetched by id, as the firm has them now), the firm's base and examples
   for the row's document class, and its rules;
3. runs the REAL runner on ``as_asked`` with a Doorway that files only on the row's matter (seat_doorway)
   and the walled agent, with no ``reply_to``: the runner sends nothing;
4. finished: records the delivery on the seat (``handover_deliver``: the filed documents read back by id,
   or the answer's checked sentences), and the seat sends the Operator's one reply in code;
5. ended on one of the closed could-not codes: the seat ends the row could-not and pages SMD
   (``handover_end``). What the agent saw stays here, in ``could_not.seen``; only the code leaves;
6. a run that failed and will not become a result (a stop not on the list, the job failed): the row ends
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

from packs.general.handover import flow
from workrunner.core import intake, store
from workrunner.core.registry import Registry
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.ports.worker import Worker
from workrunner.standins.clock import SystemClock
from workrunner.standins.kit import standin_ports
from workrunner.standins.level import FixedLevel
from workrunner_adapters import firm_rules
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_errors import set_call_deadline
from workrunner_adapters.seat_doorway import SeatDoorway
from workrunner_adapters.seat_home import write_whole
from workrunner_adapters.seat_job import _drive, ending
from workrunner_adapters.seat_revise import lay_out_delivered

#: The paid route (the real hand-over a firm's request starts):
#: it runs a model on the key it is given and does not call paid_guard.refuse_on_client_key
#: (paid_guard.py, tests/test_paid_guard.py).
PAID_ROUTE = True

GENERAL_KINDS = Path(__file__).resolve().parents[1] / "packs" / "general" / "kinds"
KIND = "as_asked"
#: The seat's could-not codes a sitting may end a row with (workspace_broker/handover.py COULD_NOT, less
#: ``deadline``, which is the seat's own).
COULD_NOT = frozenset(
    {
        "not_clear_what_is_asked",
        "matter_not_settled",
        "needs_firm_input",
        "no_library_example",
        "outside_the_file",
        "legal_judgment_needed",
        "inputs_unreadable",
        "change_not_proven",
        "check_blocked",
        "answer_not_found",
        "cost_limit",
        "work_not_finished",
    }
)
#: The runner's endings that are over for this sitting and will not become a result by waiting: a step's help
#: (a stop not on the list above, such as ``work_failed``), or the job failed or cancelled. The row ends
#: ``work_not_finished`` at once, paged. A deferral (a usage limit, no time left) and a seat that could not be
#: read are not here: the claim offers them again, and the seat's deadline ends the row if they never finish.
FINAL_ENDINGS = ("help_", "failed_", "cancelled_")
#: The kind's own wall (kind.toml ``[limits] wall_s``): the runner stops taking steps this long before it.
WALL_S = 3600
DELIVER_MARGIN_S = 300
#: The runaway stop on one request's lead session, everything in it (the Captain, 2026-12-15: "no one cares about
#: spend limits. we need a working product first."). A kind's own cap below it is raised to it; above it (the
#: chronology's) is kept.
DEFAULT_CAP_USD = 200.0
STARTED = time.monotonic()


def _seen(home: Path, code: str, tried: str) -> None:
    """What the sitting saw when it could not: kept here, beside the job, and never sent anywhere."""
    write_whole(home / "could_not.seen", json.dumps({"code": code, "tried": tried, "at": time.time()}))


def lay_out(seat: SeatCall, row: dict[str, Any], inputs: Path, *, pull: bool = True) -> dict[str, Any]:
    """The run's inputs, once. ``{"folders", "ok", "delivered", "error"?}``. ``pull=False`` (to_monitor): the matter
    is not pulled; the lead lists and fetches what it needs (row_tools)."""
    folders = {
        "request": inputs / "request",
        "matter_files": inputs / "matter",
        "firm_base": inputs / "base",
        "examples": inputs / "examples",
        "rules": inputs / "rules.txt",
    }
    delivered = None
    if row.get("delivered"):
        folders["delivered"] = inputs / "delivered"
        job = {"matter_id": row["matter_id"], "revise": {"files": row["delivered"], "folder_id": ""}}
        delivered = lay_out_delivered(seat, job, inputs)
        if "error" in delivered:
            return {"folders": folders, "ok": False, "delivered": None, "error": "inputs_unreadable"}
    if (inputs / ".ready").exists():
        write_also(row, inputs / "request")
        return {"folders": folders, "ok": True, "delivered": delivered, "pulled": True}
    for key in ("request", "matter_files", "firm_base", "examples"):
        folders[key].mkdir(parents=True, exist_ok=True)
    request, thread = read_request(seat, row)
    asked, threaded, held = flow.REQUEST_FILES
    write_whole(folders["request"] / asked, request + "\n")
    write_whole(folders["request"] / threaded, thread + "\n")
    hold = f"reason: {row.get('reason')}\nstop: {row.get('refusal_code')}\nkind: {row.get('kind')}\n"
    write_whole(folders["request"] / held, hold)
    write_also(row, folders["request"])
    # A row that names no matter has nothing to pull: its request and thread are laid out all the same, and
    # prepare writes its empty index (prepare_matter's no-matter path), so the work starts from the request.
    pulled = (
        seat("pull_matter", {"matter_id": row["matter_id"], "dest": str(folders["matter_files"])})
        if row.get("matter_id") and pull
        else {"ok": True}
    )
    klass = str(row.get("document_class") or "")
    slots = library_slots(row)
    library = {"ok": True}
    for slot, sub in slots:
        base, examples = folders["firm_base"] / sub, folders["examples"] / sub
        base.mkdir(parents=True, exist_ok=True)
        examples.mkdir(parents=True, exist_ok=True)
        got = seat("library", {"kind": slot, "base_dir": str(base), "examples_dir": str(examples)})
        library = library if not library.get("ok") else got
    rules_kind = klass or LANE_KINDS.get(str((row.get("envelope") or {}).get("lane") or ""), "") or "memo"
    rules = firm_rules.of_matter(seat, rules_kind, str(folders["rules"]), str(row.get("matter_id") or ""), request)
    ok = bool(request) and all(x.get("ok") for x in (pulled, library, rules))
    if ok:
        (inputs / ".ready").write_text("ready\n")
    out = {"folders": folders, "ok": ok, "delivered": delivered, "pulled": bool(pulled.get("ok"))}
    return out | ({} if ok else {"error": "inputs_unreadable"})


def library_slots(row: dict[str, Any]) -> list[tuple[str, str]]:
    """The firm's library slots a row lays out, each with the folder under base/ and examples/ it goes in ("" the
    folder itself): the row's document class; with none, its lane's own, as that lane's recipe finds them (a
    chronology's ``medical_chronology``, chron_layout.py ``LIBRARY_KIND``; a demand's ``demand_letter.<variant>``,
    each variant). A row of neither names none."""
    klass = str(row.get("document_class") or "")
    if klass:
        return [(klass, "")]
    from workrunner_adapters.chron_layout import LIBRARY_KIND
    from workrunner_adapters.demand_sitting import SLOT

    kind = LANE_KINDS.get(str((row.get("envelope") or {}).get("lane") or ""), "")
    if kind == LIBRARY_KIND:
        return [(LIBRARY_KIND, "")]
    if kind and SLOT.startswith(f"{kind}."):
        from packs.law_ca.demand.steps import VARIANTS  # which variant a letter takes is the work's: each laid out

        return [(SLOT.format(variant=v), v) for v in VARIANTS]
    return []


def row_kind(row: dict[str, Any]) -> str:
    """The pack's kind (packs/law_ca/kinds/<kind>) of a row's document: its document class's, else its lane's, ""
    for neither. What its format check (result_check) reads, and its runaway stop after the lane's own
    (:func:`kind_cap_usd`)."""
    from workrunner_adapters.seat_job import KIND_OF

    klass = str(row.get("document_class") or "")
    lane = str((row.get("envelope") or {}).get("lane") or "")
    return KIND_OF.get(klass, klass) if klass else LANE_KINDS.get(lane, "")


def named_slots(name: str) -> tuple[list[tuple[str, str]], bool]:
    """The library slots a name the lead gives stands for, by the maps a row's own slots come from
    (:func:`library_slots`): a lane's name or its kind every slot of it, one of those slots itself, a document class
    or its kind that class's; any other name as it is. And whether the name is one code knows."""
    from workrunner_adapters.seat_job import KIND_OF

    wanted = "_".join(name.replace("-", " ").lower().split())
    for lane, kind in LANE_KINDS.items():
        slots = library_slots({"envelope": {"lane": lane}})
        if wanted in (lane, kind):
            return slots, True
        if hit := [s for s in slots if s[0] == wanted]:
            return hit, True
    klass = next((c for c, k in KIND_OF.items() if wanted == k), wanted)
    return [(klass, "")], klass in KIND_OF


#: The later emails asking for the same work, added to this row at intake (workspace_broker/job_intake.py
#: ``attach``): their ids and words, beside the request, rewritten at every lay-out so one added since is read.
ALSO_FILE = "also.txt"


def write_also(row: dict[str, Any], request: Path) -> None:
    also = [a for a in (row.get("envelope") or {}).get("also") or [] if isinstance(a, dict)]
    if not also:
        return
    request.mkdir(parents=True, exist_ok=True)
    text = "\n\n---\n\n".join(
        f"Email: {a.get('request_ref')}\n\n{str(a.get('request_text') or '').strip()}" for a in also
    )
    write_whole(request / ALSO_FILE, text + "\n")


def refresh_delivered(seat: SeatCall, home: Path, matter_id: str) -> list[str]:
    """Before each worker start: every delivered document laid out for the row read again by id (``read_sha``);
    one the firm changed since is pulled again, so a worker sent back starts from the live version, never the one
    first laid out. The changed file ids; a file that cannot be read is left as it was (the finish refuses a new
    version of a file no longer at its base sha256)."""
    from workrunner_adapters.seat_revise import KEPT

    inputs = home / "inputs"
    kept_path = inputs / KEPT
    if not kept_path.exists() or not matter_id:
        return []
    kept = json.loads(kept_path.read_text(encoding="utf-8"))
    folder, changed = inputs / "delivered", []
    for fid, f in (kept.get("files") or {}).items():
        live = seat("read_sha", {"matter_id": matter_id, "file_id": fid})
        if not live.get("ok") or live.get("sha256") == f.get("base_sha256"):
            continue
        got = seat("pull_files", {"matter_id": matter_id, "files": {fid: f["name"]}, "dest": str(folder)})
        sha = (got.get("sha256") or {}).get(fid) if got.get("ok") else None
        if sha:
            f["base_sha256"], f["bytes"] = sha, (folder / f["name"]).stat().st_size
            changed.append(fid)
    if changed:
        write_whole(kept_path, json.dumps(kept, indent=1))
    return changed


def refresh(seat: SeatCall, home: Path, row: dict[str, Any]) -> list[str]:
    """The row read again as the seat gives it now: its delivered files (:func:`refresh_delivered`), its later
    asks, and its conversation, so a row whose conversation the seat could not name at the claim joins that
    conversation's lead once it can. The changed file ids."""
    changed = refresh_delivered(seat, home, str(row.get("matter_id") or ""))
    write_also(row, home / "inputs" / "request")
    if row.get("conversation_id") and (home / CONVERSATION).is_file():
        write_whole(home / CONVERSATION, conversation_key(row) + "\n")
    return changed


def _message(m: dict[str, Any]) -> str:
    head = f"From: {m.get('sender')}\nReceived: {m.get('received_at')}\nSubject: {m.get('subject')}"
    return f"{head}\n\n{str(m.get('text') or '').strip()}"


def lay_out_request_again(
    seat: SeatCall, row: dict[str, Any], request_dir: Path, got: dict[str, Any] | None = None
) -> bool:
    """The request and its thread laid out again from the mailbox, up to the row's claim as it is now (the finish,
    after a reply went out in the thread meanwhile: handover_finish ``answered_since``). False, writing nothing,
    when the mailbox cannot give them. ``got``: the seat's ``handover_mail`` answer, when the caller read it."""
    got = seat("handover_mail", {"owed_id": str(row["id"])}) if got is None else got
    if not (got.get("ok") and isinstance(got.get("request"), dict)):
        return False
    asked, threaded, _held = flow.REQUEST_FILES
    request_dir.mkdir(parents=True, exist_ok=True)
    thread = [m for m in got.get("thread") or [] if isinstance(m, dict)]
    write_whole(request_dir / asked, _message(got["request"]) + "\n")
    write_whole(request_dir / threaded, "\n\n---\n\n".join(_message(m) for m in thread) + "\n")
    return True


def read_request(seat: SeatCall, row: dict[str, Any]) -> tuple[str, str]:
    """(the request email, its thread up to the claim), read by id from the Operator's mailbox on the seat
    (seat_handover ``handover_mail``); text kept in this job's home only. When the mailbox cannot give it,
    the words the seat recorded with the row (a refused drafting request's envelope), and no thread."""
    got = seat("handover_mail", {"owed_id": str(row["id"])})
    if got.get("ok") and isinstance(got.get("request"), dict):
        thread = [m for m in got.get("thread") or [] if isinstance(m, dict)]
        return _message(got["request"]), "\n\n---\n\n".join(_message(m) for m in thread)
    env = row.get("envelope") or {}
    return str(env.get("request_text") or "").strip(), ""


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


def _answer(home: Path) -> tuple[str, list[dict[str, Any]]]:
    """The form and the checked answer sentences, from the runner's saved code_check result."""
    st = store.Store(home / "state" / "state.db")
    try:
        job = int((home / "runner-job").read_text())
        got = st.conn.execute(
            "SELECT result_json FROM step_results WHERE job_id = ? AND step = 'code_check' "
            "ORDER BY committed_at DESC, rowid DESC",
            (job,),
        ).fetchone()
    finally:
        st.conn.close()
    done = json.loads(got[0]) if got else {}
    sentences = [
        {"sentence": s["sentence"], "page": s["page"], "file_name": shown(str(s["file"]))}
        for s in done.get("answer") or []
    ]
    return str(done.get("form") or ""), sentences


def shown(name: str) -> str:
    """A matter file's name as the firm knows it: the seat lays it out as "<id> <name>"."""
    head, _, rest = Path(name).name.partition(" ")
    return rest if rest and len(head) >= 8 and head.replace("-", "").isalnum() else Path(name).name


def deliver(seat: SeatCall, home: Path, owed_id: str) -> str:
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
    got = seat("handover_deliver", {"record": {"owed_id": owed_id, "form": form, "files": files, "answer": answer}})
    if not got.get("ok"):
        return f"deliver_{got.get('error') or 'refused'}"
    write_whole(home / "delivered.json", json.dumps({"owed_id": owed_id, "at": time.time(), "reply": got.get("reply")}))
    return "already_delivered" if got.get("already") else "delivered"


def run_job(
    owed_id: str,
    *,
    home_root: Path,
    seat: SeatCall,
    make_worker: Callable[[], Worker],
    pack: str,
    cap_usd: float,
    file_mode: str = "staged",
) -> str:
    home = home_root / owed_id
    home.mkdir(parents=True, exist_ok=True)
    if (home / "delivered.json").exists():
        return "already_delivered"
    # STAGED (handover_staged.py, workspaces.json handover.file): every step runs, every filing is held and the
    # delivery that sends the reply is never called; the hand process checks the result and files it.
    from workrunner_adapters import handover_route, handover_staged, still_ours

    # A row's route is read before its file-mode pin is first written (handover_route: a row pinned before every
    # reason took four steps keeps the walled route it started on).
    started = (home / handover_staged.PIN).exists()
    staging = (
        handover_staged.pinned_mode(home, file_mode) != handover_staged.LIVE
    )  # the row's mode, never the switch's now
    if staging and (home / handover_staged.OUT / handover_staged.STAGED_JSON).exists():
        return handover_staged.ENDING
    if staging:
        seat = handover_staged.hold(seat, home)
    got = seat("handover_row", {"owed_id": owed_id})
    if not got.get("ok"):
        return still_ours.refused(str(got.get("error") or ""))
    row = got["row"]
    # The matter's number, for the hand-work task bin/ops-workrunner-run leaves when this ends could-not.
    write_whole(home / "matter", str(row.get("matter_number") or row.get("matter_id") or ""))
    # The route comes before any matter check: a row of any reason that names no matter goes to the job runner's
    # agent with its request laid out (to_monitor's no-matter path), never ``matter_not_settled``.
    matter = bool(row.get("matter_id"))
    if handover_route.route(home, str(row.get("reason") or ""), started, matter) == handover_route.FOUR_STEP:
        return to_monitor(seat, home, row)
    if not row.get("matter_id"):
        return could_not(seat, home, owed_id, "matter_not_settled", "the row names no matter")
    laid = lay_out(seat, row, home / "inputs")
    if not laid["ok"]:
        return could_not(seat, home, owed_id, "inputs_unreadable", str(laid.get("error") or ""))
    doorway = SeatDoorway(
        seat=seat,
        matter=str(row.get("matter_number") or row["matter_id"]),
        matter_id=str(row["matter_id"]),
        folders=laid["folders"],
        home=home,
        folder=f"Requested {time.strftime('%Y-%m-%d', time.localtime())} {owed_id[-6:]}",
        delivered=laid["delivered"],
    )
    end = run_runner(home, row, doorway, make_worker(), pack, cap_usd)
    if end == "finished":
        if isinstance(seat, handover_staged.StagedSeat):
            return handover_staged.stage(seat, home, owed_id, str(row["matter_id"]), deliver, could_not)
        return deliver(seat, home, owed_id)
    # The runner's own cost question (core/spend.py on_limit) is never asked of the firm here: the cap ends it.
    code = "cost_limit" if end == "needs_firm:cost_limit" else end.removeprefix("help_")
    if code in COULD_NOT:
        return could_not(seat, home, owed_id, code, end)
    if end.startswith(FINAL_ENDINGS):
        return could_not(seat, home, owed_id, "work_not_finished", end)
    return end


#: Every hand-over row (handover_route.py; a row under way before 2026-12-15 keeps the walled route): no model and
#: no walled run here. Its request is laid out, its runaway stop written, and the claim ends ``to_monitor``:
#: bin/ops-workrunner-run leaves its one task for the conversation's lead (bin/ops-monitor).
LANE_KINDS = {"medchron": "medical_chronology", "demand": "demand_letter"}


def kind_cap_usd(row: dict[str, Any], pack: Path) -> float:
    """The row's runaway stop: its kind's own cap (kind.toml ``[cost] cap_micros``) when above
    :data:`DEFAULT_CAP_USD`, else that."""
    import tomllib

    lane = str((row.get("envelope") or {}).get("lane") or "")
    kind = LANE_KINDS.get(lane) or row_kind(row)
    if not kind:
        return DEFAULT_CAP_USD
    try:
        cost = tomllib.loads((pack / "kinds" / kind / "kind.toml").read_text(encoding="utf-8")).get("cost") or {}
        return max(int(cost["cap_micros"]) / 1_000_000, DEFAULT_CAP_USD)
    except (OSError, ValueError, KeyError, TypeError):
        return DEFAULT_CAP_USD


#: The row's conversation, as the lead for it is keyed (bin/ops-monitor): a safe name for the email conversation
#: the row's request is in, or for the row itself when the seat has not bound one.
CONVERSATION = "conversation"


def conversation_key(row: dict[str, Any]) -> str:
    import hashlib

    said = str(row.get("conversation_id") or "") or f"row:{row.get('id')}"
    return hashlib.sha256(said.encode("utf-8")).hexdigest()[:20]


def to_monitor(seat: SeatCall, home: Path, row: dict[str, Any]) -> str:
    """A firm job request handed to the workspace's lead at once: its request, thread, firm rules, library and
    delivered files laid out, nothing pulled and nothing prepared (the lead lists, fetches and reads what it needs,
    row_tools), its runaway stop and conversation written. The claim ends ``to_monitor``: a part of the lay-out the
    seat did not give is read by the lead itself (row_tools ``thread``)."""
    pack = Path(__file__).resolve().parent.parent / "packs" / "law_ca"
    write_whole(home / "cap_usd", f"{kind_cap_usd(row, pack):.2f}\n")
    write_whole(home / CONVERSATION, conversation_key(row) + "\n")
    lay_out(seat, row, home / "inputs", pull=False)
    return "to_monitor"


#: A matter prepare read (prepare_matter.py, the half-price reading): a chronology's page debit is made from it.
PREPARED = "prepared"


def matter_records(home: Path) -> Path:
    """Where prepare keeps chron_records' lay-out of the row's matter (its manifest.json): outside the row's home,
    so the worker's task names prepared/ only (prepare_reads ``records_dir``)."""
    from workrunner_adapters.prepare_reads import records_dir

    return records_dir(home)


def chronology_record(home: Path, row: dict[str, Any], *, filed: bool = True) -> dict[str, Any] | str:
    """The chronology's debit for a hand-over delivery that files a chronology document: the covered set and the
    pages read of each covered matter file, as the seat records it (handover_return). ``{}`` for a row that is not
    a chronology, or a delivery that files nothing (an answer); ``{"chronology": {...}}`` for one; a code the lead
    can act on when nothing was read.

    Built from what was really read, by either route: the pages ``row_tools read`` saved (``pages/<file id>/``),
    and the pages prepare read (prepared/index.json ``read``, through the lay-out's manifest at
    :func:`matter_records` when prepare made one, chron_delivery.matter_rows unchanged). A file is covered only when
    every page of it was read, by either route or both together; the matter listing
    (``row_tools list``, case-files/listing.json) names the rest as uncovered. The seat drops what an earlier delivery
    on the matter already covered, so the same pages are never paid twice."""
    if not filed or str((row.get("envelope") or {}).get("lane") or "") != "medchron":
        return {}
    try:
        read, covered = _prepared_reads(home)
        rows = _prepared_rows(home, covered, read)
    except (OSError, ValueError, TypeError, KeyError):
        return "chronology_unread"
    debit = {str(r["file_id"]): set(r["pages"]) for r in rows["read"]}
    done = set(rows["covered"])
    for fid, pages in _tool_reads(home).items():
        debit.setdefault(fid, set()).update(pages)
        if _every_page(_page_count(home, fid), debit[fid]):
            done.add(fid)
    unread = [f for f in rows["covered_unread"] if f not in debit]
    listed = _listed_ids(home) | set(rows["uncovered"]) | done
    if not done:
        return "chronology_no_file_read_whole"  # a chronology covers what was read cover to cover, nothing less
    record: dict[str, Any] = {
        "covered": {"covered": sorted(done), "uncovered": sorted(listed - done), "pulled": len(listed)},
        "read": [{"file_id": f, "pages": sorted(p)} for f, p in sorted(debit.items()) if p],
    }
    if unread:
        record["covered_unread"] = sorted(unread)
    return {"chronology": record}


def _prepared_reads(home: Path) -> tuple[dict[str, set[int]], set[str]]:
    """(pages prepare read by file id, the files it read every page of), from prepared/index.json."""
    path = home / PREPARED / "index.json"
    if not path.is_file():
        return {}, set()
    index = json.loads(path.read_text(encoding="utf-8"))
    from workrunner_adapters import chron_records

    manifest = matter_records(home) / chron_records.MANIFEST
    laid = json.loads(manifest.read_text(encoding="utf-8")).get("files") or [] if manifest.is_file() else []
    ids = {str(m.get("file")): str(m.get("file_id") or "") for m in laid}  # an index entry's id, by the lay-out
    counts = {str(m.get("file")): m.get("page_count") for m in laid}
    read: dict[str, set[int]] = {}
    covered: set[str] = set()
    for f in index.get("files") or []:
        fid = str(f.get("file_id") or "") or ids.get(str(f.get("name")), "")
        pages = {int(p) for p in f.get("read") or []}
        if fid and pages:
            read[fid] = pages
            if _every_page(f.get("pages") or counts.get(str(f.get("name"))), pages):
                covered.add(fid)
    return read, covered


def _prepared_rows(home: Path, covered: set[str], read: dict[str, set[int]]) -> dict[str, Any]:
    """prepare's reads as chron_delivery.matter_rows groups them, when prepare laid the matter out; else as read."""
    from workrunner_adapters import chron_records
    from workrunner_adapters.chron_delivery import matter_rows

    records = matter_records(home)
    if (records / chron_records.MANIFEST).is_file():
        return matter_rows(records, [], covered, read)
    rows = [{"file_id": f, "pages": sorted(read[f])} for f in sorted(covered)]
    return {"covered": sorted(covered), "read": rows, "covered_unread": [], "uncovered": sorted(set(read) - covered)}


def _every_page(count: Any, read: set[int]) -> bool:
    """Whether every page of a file of ``count`` pages was read: a file whose pages are not known is not."""
    return isinstance(count, int) and count > 0 and set(range(1, count + 1)) <= read


def _page_count(home: Path, fid: str) -> int | None:
    """The pages of the file ``row_tools fetch`` laid out (``case-files/files/<file id> <name>``): the pages a picture
    makes in an exhibit (jobs/drafting/exhibit_image.py; one, where no picture library is installed), else a PDF's by
    its bytes, whatever it is named; else None."""
    from workrunner_adapters.chron_records import IMAGES, is_pdf
    from workrunner_adapters.exhibit_check import jobs_module
    from workrunner_adapters.records_rehearsal import pdf_pages
    from workrunner_adapters.row_tools import CASE_FILES

    found = sorted((home / CASE_FILES / "files").glob(f"{fid} *"))
    if not found:
        return None
    if is_pdf(found[0]):
        return pdf_pages(found[0])
    count = jobs_module("drafting/exhibit_image.py").pages(found[0])
    return count or (1 if found[0].suffix.lower() in IMAGES else None)


def _tool_reads(home: Path) -> dict[str, set[int]]:
    """The pages ``row_tools read`` saved, by file id (``pages/<file id>/<n>.txt``)."""
    out: dict[str, set[int]] = {}
    for p in (home / "pages").glob("*/*.txt") if (home / "pages").is_dir() else []:
        if p.stem.isdigit():
            out.setdefault(p.parent.name, set()).add(int(p.stem))
    return out


def _listed_ids(home: Path) -> set[str]:
    """Every file on the matter as ``row_tools list`` read it (case-files/listing.json); none before it was listed."""
    from workrunner_adapters.row_tools import CASE_FILES

    try:
        listed = json.loads((home / CASE_FILES / "listing.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {str(f.get("id")) for f in listed if isinstance(f, dict) and f.get("id") and not f.get("deleted")}


def could_not(seat: SeatCall, home: Path, owed_id: str, code: str, tried: str) -> str:
    """The row ended could-not on the seat; what was seen stays here."""
    _seen(home, code, tried)
    got = seat("handover_end", {"owed_id": owed_id, "code": code})
    return f"could_not:{code}" if got.get("ok") else f"handover_end_{got.get('error') or 'refused'}"


def refresh_main(argv: list[str]) -> int:
    """``refresh <row> --seat-app --repo --home``: :func:`refresh_delivered` for the row, before a worker starts.
    Prints ``REFRESHED <row> <n changed>``; exits nonzero when the row cannot be read (nothing changed)."""
    from workrunner_adapters.seat_calls import RealSeat

    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.handover_job refresh")
    ap.add_argument("owed_id")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--home", required=True)
    args = ap.parse_args(argv)
    home = Path(args.home) / args.owed_id
    seat = RealSeat(
        args.seat_app, Path(args.repo), log=lambda line: print(line, file=sys.stderr), scratch=home / "readback"
    )
    got = seat("handover_row", {"owed_id": args.owed_id})
    if not got.get("ok"):
        print(f"REFRESHED {args.owed_id} row_{got.get('error') or 'unread'}")
        return 1
    print(f"REFRESHED {args.owed_id} {len(refresh(seat, home, got['row']))}")
    return 0


def main(argv: list[str] | None = None) -> int:
    from workrunner_adapters.seat_calls import RealSeat
    from workrunner_adapters.worker_cli import walled
    from workrunner_adapters import handover_staged

    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["refresh"]:
        return refresh_main(argv[1:])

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
    mode = handover_staged.file_mode(Path(args.repo), args.seat_app)  # a missing or unread switch: staged
    end = run_job(
        args.owed_id,
        home_root=Path(args.home),
        seat=seat,
        make_worker=lambda: walled(deadline=deadline),
        pack=args.pack,
        cap_usd=args.cap_usd,
        file_mode=mode,
    )
    print(f"WORKRUNNER_END {args.owed_id} {end}")
    done = ("delivered", "already_delivered", handover_staged.ENDING, "to_monitor")
    return 0 if end in done or end.startswith("could_not:") else 1


if __name__ == "__main__":
    raise SystemExit(main())
