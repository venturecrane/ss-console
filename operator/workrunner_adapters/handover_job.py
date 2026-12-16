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
import importlib
import json
import re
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
#: A request's matter copy starts no batch past its sitting's deadline less this: the batch in flight then has it
#: to finish before the wall, and the copy ends ``continue`` with its count, never stopped at the wall.
COPY_MARGIN_S = 300
DEFAULT_CAP_USD = 20.0
STARTED = time.monotonic()


def _seen(home: Path, code: str, tried: str) -> None:
    """What the sitting saw when it could not: kept here, beside the job, and never sent anywhere."""
    write_whole(home / "could_not.seen", json.dumps({"code": code, "tried": tried, "at": time.time()}))


def lay_out(
    seat: SeatCall, row: dict[str, Any], inputs: Path, copy: Path | None = None, until: float | None = None
) -> dict[str, Any]:
    """The run's inputs, once. ``{"folders", "ok", "delivered", "error"?}``. ``copy``: the matter's own copy to
    pull through (pull_matter); one ``until`` cut short ends ``pull_unfinished`` with its ``copied`` count."""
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
    pulled = pull_matter(seat, row, folders["matter_files"], copy, until) if row.get("matter_id") else {"ok": True}
    if pulled.get("error") == "pull_unfinished":  # the copy goes on next sitting: nothing else is laid out yet
        copied = int(pulled.get("copied") or 0)
        return {"folders": folders, "ok": False, "delivered": delivered, "pulled": False, "copied": copied,
                "error": "pull_unfinished"}  # fmt: skip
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
    rules = seat("rules", {"kind": rules_kind, "dest": str(folders["rules"])})
    ok = bool(request) and all(x.get("ok") for x in (pulled, library, rules))
    if ok:
        (inputs / ".ready").write_text("ready\n")
    out = {"folders": folders, "ok": ok, "delivered": delivered, "pulled": bool(pulled.get("ok"))}
    return out | ({} if ok else {"error": "inputs_unreadable"})


def pull_matter(
    seat: SeatCall, row: dict[str, Any], dest: Path, copy: Path | None, until: float | None
) -> dict[str, Any]:
    """The row's matter pulled into ``dest``; with ``copy``, through that resumable copy of the matter, under the
    matter's lock (pull_cache.py). The lock held by another row on the matter is a copy not finished here."""
    args = {"matter_id": row["matter_id"], "dest": str(dest)}
    if copy is None:
        return seat("pull_matter", args)
    from workrunner_adapters import pull_cache

    with pull_cache.matter_lock(copy.parent) as held:
        if not held:
            return {"ok": False, "error": "pull_unfinished", "copied": pull_cache.copied(copy)}
        return seat("pull_matter", {**args, "cache": str(copy), "until": until})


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


def _message(m: dict[str, Any]) -> str:
    head = f"From: {m.get('sender')}\nReceived: {m.get('received_at')}\nSubject: {m.get('subject')}"
    return f"{head}\n\n{str(m.get('text') or '').strip()}"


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
    from workrunner_adapters import handover_staged

    staging = (
        handover_staged.pinned_mode(home, file_mode) != handover_staged.LIVE
    )  # the row's mode, never the switch's now
    if staging and (home / handover_staged.OUT / handover_staged.STAGED_JSON).exists():
        return handover_staged.ENDING
    if staging:
        seat = handover_staged.hold(seat, home)
    got = seat("handover_row", {"owed_id": owed_id})
    if not got.get("ok"):
        error = str(got.get("error") or "unread")
        return {"already_delivered": "already_delivered", "not_the_workspaces": "handover_not_ours"}.get(
            error, f"handover_row_{error}"
        )
    row = got["row"]
    # The matter's number, for the hand-work task bin/ops-workrunner-run leaves when this ends could-not.
    write_whole(home / "matter", str(row.get("matter_number") or row.get("matter_id") or ""))
    if row.get("reason") == REQUEST:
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


#: A firm person's job request passed to the workspace at intake (workspace_broker/job_intake.py): no model and
#: no walled run here. Its inputs are laid out when the row names a matter, its kind's cap is written, and the
#: claim ends ``to_monitor``: bin/ops-workrunner-run leaves its one task for the monitor agent (bin/ops-monitor).
REQUEST = "request"
LANE_KINDS = {"medchron": "medical_chronology", "demand": "demand_letter"}


def kind_cap_usd(row: dict[str, Any], pack: Path) -> float:
    """The row's kind's own per-job cap (kind.toml ``[cost] cap_micros``), else :data:`DEFAULT_CAP_USD`."""
    import tomllib

    from workrunner_adapters.seat_job import KIND_OF

    lane = str((row.get("envelope") or {}).get("lane") or "")
    kind = LANE_KINDS.get(lane) or KIND_OF.get(str(row.get("document_class") or ""), "")
    if not kind:
        return DEFAULT_CAP_USD
    try:
        cost = tomllib.loads((pack / "kinds" / kind / "kind.toml").read_text(encoding="utf-8")).get("cost") or {}
        return int(cost["cap_micros"]) / 1_000_000
    except (OSError, ValueError, KeyError, TypeError):
        return DEFAULT_CAP_USD


#: The prepared matter the monitor's worker reads (workrunner_adapters/prepare_matter.py): never inputs/matter.
PREPARED = "prepared"
#: Written last by prepare: only a prepared/ holding it is given to the agent.
READY = "READY"
#: A continue's marker from prepare, as the claim keeps it (ops-finisher-claim: a-z0-9_.,- only): the pages and
#: summaries done, so a sitting that moved on is never three of the same marker.
_PREPARE_MARK = re.compile(r"^prepare\.[0-9]{1,9}\.[0-9]{1,9}$")
#: The endings a failed prepare may give that the tick already knows (bin/ops-workrunner-run's case).
_ENDING = re.compile(r"^[a-z0-9_.:,-]{1,120}$")
#: Written when the row names no matter: the task says nothing was prepared (design risk 9).
NO_MATTER = "prepared.none"


def to_monitor(seat: SeatCall, home: Path, row: dict[str, Any], deadline: float | None = None) -> str:
    """A firm job request: its inputs laid out, its matter PREPARED once (prepare_matter.prepare: the text and
    summaries the worker reads, at half price), and only then the monitor's task (``to_monitor``). A prepare not
    done in this sitting ends ``continue:prepare.<pages>.<summaries>`` (offered again next tick, nothing
    counted); a prepare that failed ends with its own code. A row with no matter still lays out its request and
    thread and is prepared (an empty index and READY), so it never waits on a READY nothing would write.

    The matter is copied into its own resumable copy (pull_cache ``matter_copy``), so a second request on it copies
    only what changed. ``deadline`` (monotonic): the sitting's, which prepare waits on its batches to, and a batch
    still out then is resumed next tick, never paid twice. A copy cut short at the deadline less ``COPY_MARGIN_S`` ends
    ``continue:prepare.0.<files copied>``: inside the marker form the claim keeps, a count that grows while the copy
    moves, and the same count three times (no file copied) held by the claim as no progress, as any stalled
    prepare is. Prepare's own markers never read ``prepare.0.<n>`` with n above 0 (a summary needs a page read)."""
    pack = Path(__file__).resolve().parent.parent / "packs" / "law_ca"
    cap = kind_cap_usd(row, pack)
    write_whole(home / "cap_usd", f"{cap:.2f}\n")
    if row.get("matter_id"):
        (home / NO_MATTER).unlink(missing_ok=True)
    else:
        write_whole(home / NO_MATTER, "the row names no matter: its request is laid out, no matter files\n")
    copy = pull_cache_copy(home, row)
    deadline = STARTED + WALL_S - DELIVER_MARGIN_S if deadline is None else deadline
    laid = lay_out(seat, row, home / "inputs", copy, deadline - COPY_MARGIN_S)  # the request, thread, matter, examples
    if "copied" in laid:
        return f"continue:prepare.0.{laid['copied']}"
    if not laid.get("pulled"):
        # The matter not pulled (a seat read that failed): read again next tick, held after three. A request whose
        # words or examples did not come still goes on, as it always did: the worker reads the thread it has.
        return "continue:prepare.inputs"
    if (home / PREPARED / READY).exists():
        return "to_monitor"
    prepare_matter = importlib.import_module("workrunner_adapters.prepare_matter")
    got = prepare_matter.prepare(home, home / "inputs" / "matter", seat, row, cap, deadline=deadline)
    state = str(got.get("state") or "")
    if state == "ready" and (home / PREPARED / READY).exists():
        return "to_monitor"
    if state == "continue":
        marker = str(got.get("marker") or "")
        return f"continue:{marker}" if _PREPARE_MARK.fullmatch(marker) else "continue:prepare.0.0"
    code = str(got.get("code") or "")
    if state == "failed" and _ENDING.fullmatch(code):
        return code
    return f"needs_smd:prepare_{state or 'no_outcome'}"  # ready with no READY, or an outcome it never gives


def pull_cache_copy(home: Path, row: dict[str, Any]) -> Path | None:
    """The row's matter's own copy, beside its prepared cache under the job runner's home; None with no matter."""
    from workrunner_adapters.pull_cache import matter_copy

    return matter_copy(home.parent, str(row["matter_id"])) if row.get("matter_id") else None


def matter_records(home: Path) -> Path:
    """Where prepare keeps chron_records' lay-out of the row's matter (its manifest.json): outside the row's home,
    so the worker's task names prepared/ only. prepare_matter's own ``records_dir`` when it gives one."""
    try:
        return Path(importlib.import_module("workrunner_adapters.prepare_matter").records_dir(home))
    except (ImportError, AttributeError):
        return home.parent / ".matter" / home.name / "records"


def chronology_record(home: Path, row: dict[str, Any]) -> dict[str, Any] | str:
    """The chronology's debit for a hand-over delivery, as the chronology recipe's delivery records it
    (chron_delivery.matter_rows, unchanged): the covered set and the pages read of each covered matter file,
    from the prepared matter (prepared/index.json, and the lay-out's manifest.json at :func:`matter_records`). ``{}`` for a row that is
    not a chronology; ``{"chronology": {...}}`` for one; a code when it cannot be made, so nothing is staged.

    A file is covered when no page of it is still unread (its ``no_text`` empty); its pages read are its
    ``read``. The seat drops what an earlier delivery on the matter already covered (handover_return), so the
    same pages are never paid twice."""
    if str((row.get("envelope") or {}).get("lane") or "") != "medchron":
        return {}
    from workrunner_adapters.chron_delivery import matter_rows

    prepared = home / PREPARED
    try:
        index = json.loads((prepared / "index.json").read_text(encoding="utf-8"))
        covered, read = set(), {}
        for f in index.get("files") or []:
            fid = str(f.get("file_id") or "")
            if not fid:
                continue
            pages = {int(p) for p in f.get("read") or []}
            if pages:
                read[fid] = pages
            if not f.get("no_text"):
                covered.add(fid)
        rows = matter_rows(matter_records(home), [], covered, read)
    except (OSError, ValueError, TypeError, KeyError):
        return "chronology_unread"
    record: dict[str, Any] = {
        "covered": {"covered": rows["covered"], "uncovered": rows["uncovered"], "pulled": rows["pulled"]},
        "read": rows["read"],
    }
    if rows["covered_unread"]:
        record["covered_unread"] = rows["covered_unread"]
    return {"chronology": record}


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
    changed = refresh_delivered(seat, home, str(got["row"].get("matter_id") or ""))
    write_also(got["row"], home / "inputs" / "request")
    print(f"REFRESHED {args.owed_id} {len(changed)}")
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
