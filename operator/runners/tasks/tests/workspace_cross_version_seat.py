"""The made-up seat ``test_workspace_cross_version.py`` boots, reached as the firm's workspace reaches the real one.

    workspace_cross_version_seat.py ssh console -a <app> --pty=false -C <command>   (this file is ``fly`` on PATH)
    workspace_cross_version_seat.py python <the arguments of the seat's jobs python>

``ssh`` runs the command with every seat path under ``$XV_ROOT``; a path the booted version does not have is not
there. ``python`` is the interpreter the image holds: the booted version's own runner and broker, with a made-up
Smokeball and mailbox kept on disk between commands. No client text."""

from __future__ import annotations

import contextlib
import importlib
import importlib.util
import json
import os
import pickle
import re
import shlex
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(os.environ["XV_ROOT"])
SEAT_PATH = re.compile(r"(?<![\w./-])(?=/(?:(?:opt|run|var/lib)/|tmp/workrunner-))")


def ssh(command: str) -> int:
    """The command after the workspace's own wrapper (its bound and its release guard), which other tests hold."""
    words = shlex.split(command)
    argv = words[next(i for i, w in enumerate(words) if w.startswith("SMD_DIRECT_WRITE_ACTOR=")) + 1 :]
    argv = [SEAT_PATH.sub(str(ROOT), w) for w in argv]
    if argv[0] == "python3":
        argv[0] = sys.executable
    return subprocess.run(argv, check=False).returncode  # noqa: S603 - the workspace's own command, on this made-up seat


def _layout() -> dict[str, str]:
    from tasks import seat_layout

    return {k: str(ROOT) + v for k, v in vars(seat_layout).items() if isinstance(v, str) and v.startswith("/")}


def _module(*names: str) -> Any:
    """A module by its name of today or, in the released version, the one it had before 2026-12-30."""
    for name in names[:-1]:
        with contextlib.suppress(ModuleNotFoundError):
            return importlib.import_module(name)
    return importlib.import_module(names[-1])


def _first(at: dict[str, Any], *names: str) -> Any:
    return next(at[n] for n in names if n in at)


#: The workspace's word for a kind in its calls, and the seat's.
KINDS = {"chron": "medchron", "demand": "demand", "litigation": "litigation"}


class Kept:
    """An object that outlives the command that used it."""

    def __init__(self, name: str, make: Any) -> None:
        self.path = ROOT / f"{name}.pickle"
        self.value = pickle.loads(self.path.read_bytes()) if self.path.exists() else make()

    def keep(self) -> None:
        self.path.write_bytes(pickle.dumps(self.value))


def _queues() -> dict[str, Path]:
    """Each kind of work's queue, in the run dir as the booted version names both."""
    from tasks import work_kinds

    at = _layout()
    run = Path(_first(at, "TASKS_RUN", "JOBS_RUN"))
    names = vars(work_kinds)  # the constants' names moved on 2026-12-30; the released version has the older ones
    folders = _first(names, "KIND_QUEUE_DIR", "LANE_QUEUE_DIR")
    return {kind: run / folders[kind] for kind in _first(names, "QUEUED_KINDS", "QUEUED_LANES")}


#: The runner's settings began JOBS_ until bundle layout 4 (2026-12-30): each is set in both, so either release reads its own.
WORDS = ("TASKS", "JOBS")


def _environment(at: dict[str, str]) -> None:
    """What the entrypoint exports to the jobs daemon, which a root command takes from it."""
    run = _first(at, "TASKS_RUN", "JOBS_RUN")
    os.environ |= {
        "CUSTOMER_SLUG": "example",
        "SMD_WORKSPACE_BROKER_SOCKET": str(ROOT / "b.sock"),
        **{f"SMD_{word}_RUN_DIR": run for word in WORDS},
        **{f"{word}_DATA_DIR": _first(at, "TASKS_DATA", "JOBS_DATA") for word in WORDS},
        **{f"SMD_{kind.upper()}_QUEUE_DIR": str(at) for kind, at in _queues().items()},
        **{f"{word}_NEGOTIATION_STATE_DIR": f"{run}/negotiation/state" for word in WORDS},
        "SMD_STICKY_STOP_DB_PATH": str(ROOT / "sticky.db"),
    }


def _broker(at: dict[str, str], mailbox: Any) -> Any:
    from bin.lib.golden_broker import build_broker
    from workspace_broker.msgraph_ops import MsGraphOps
    from workspace_broker.tests.test_reply_binding import YAML

    broker = build_broker(ROOT, Path(at["AUDIT_VOLUME_DB"]), _queues())
    for name in ("send", "read"):
        (ROOT / f"{name}.json").write_text(json.dumps({"tenant_id": "t", "client_id": name, "client_secret": "x"}))
    (ROOT / "mail.yaml").write_text(YAML)
    broker.customer_path = ROOT / "mail.yaml"
    broker.msgraph = MsGraphOps(ROOT / "send.json", broker.customer_path, read_credential_path=ROOT / "read.json",
                                opener=mailbox, sleep=lambda _s: None)  # fmt: skip
    handed = _module("workspace_broker.handed", "workspace_broker.handover")
    handed.switched_on = lambda: frozenset({"could_not_reply", "no_reply", "request", "job_stopped", "task_stopped"})
    return broker


def _wire(at: dict[str, str], broker: Any, smokeball: Any) -> None:
    """The runner's calls to the broker answered by the broker itself, and its Smokeball by the made-up one."""
    from negotiation_ws_kit import Seat
    from operator_connector_sdk import seat_limit
    from tasks import broker_client
    from tasks.negotiation import doc_text, plan_by_workspace, scan, seat_view, view
    from workspace_broker.canon import canonical
    from workspace_broker.request_errors import error_response_for

    def answer(_socket: str, frame: bytes, **_: Any) -> bytes:
        try:
            got = broker.handle(json.loads(frame), os.getpid(), 0)
        except Exception as exc:  # noqa: BLE001 - the server's own mapping
            got = error_response_for(exc)
        return canonical(got)

    broker_client.broker_socket.send_frame = answer
    os.geteuid = lambda: 0
    seat_limit.SETTINGS = str(ROOT / "limit.yaml")
    Path(seat_limit.SETTINGS).write_text(
        "personas: [{slug: operator, entitlements: {exposure: {internal_write: autonomous}}}]"
    )
    seat = Seat.__new__(Seat)
    seat.sb = smokeball
    plan_by_workspace.open_seat = lambda _work_kind: smokeball
    seat_view.bind_layout = lambda _seat, _design: smokeball
    scan.arrivals.open_matters = lambda _seat, _statuses: [dict(m) for m in smokeball.matters.values()]
    doc_text.fetch = seat._fetch
    view.now = lambda: datetime(2026, 10, 20, 15, 0, tzinfo=timezone.utc)


def _seed(at: dict[str, str], broker: Any, smokeball: Any) -> dict[str, str]:
    """One offer slot and one emailed request, as the seat has them the moment they arrive."""
    from negotiation_ws_kit import ENV, M1, carrier_email
    from tasks import arrivals

    settle = _module("workspace_broker.tests.test_handed_settle", "workspace_broker.tests.test_handover_settle")
    smokeball.matter()
    smokeball.add_file("f0", "Intake", b"intake", "2026-09-01T00:00:00Z", ext=".pdf")
    arrivals.commit("negotiation", M1, smokeball.list_files(M1), data=Path(os.environ["TASKS_NEGOTIATION_STATE_DIR"]))
    body = carrier_email("We are authorized to offer $15,000 to resolve all claims.")
    smokeball.add_file("f1", "Offer 10-05", body, "2026-10-05T17:00:00Z")
    slot = broker.negotiation._db.submit({**ENV, "message_ref": "scheduled:2026-12-07T08"})
    came = {"vendor_message_id": settle.GRAPH_ID}
    broker.ledger.append({"action_type": "INBOUND_RECEIVED", "actor": "operator", "metadata": json.dumps(came)})
    return {"slot": slot, "owed": settle._open(broker.audit_db_path)}


def _seed_kinds(broker: Any) -> dict[str, str]:
    """One waiting task of each other kind the workspace takes from the seat."""
    from host_matrix_kit import Seat

    kits = _module("host_matrix_work_kinds", "host_matrix_lanes").KITS
    seat = Seat(root=ROOT, sock_dir=ROOT)
    return {op: kits[kind].submit(broker, seat) for op, kind in KINDS.items()}


def _table(ledger: Any) -> str:
    """A ledger's table of tasks: the constant's name moved on 2026-12-30, and the released version has the older one."""
    return _first(vars(ledger), "TASKS", "JOBS")


def _states(broker: Any) -> list[tuple[str, str]]:
    """Every row of every kind of work's ledger, by the names the booted version gives its tables: id and state."""
    from workspace_broker.demand_ledger import DemandLedger
    from workspace_broker.drafting_ledger import DraftingLedger
    from workspace_broker.litigation_ledger import LitigationLedger
    from workspace_broker.medchron_ledger import MedchronLedger
    from workspace_broker.negotiation_ledger import NegotiationLedger

    ledgers = (DraftingLedger, MedchronLedger, DemandLedger, NegotiationLedger, LitigationLedger)
    with sqlite3.connect(f"file:{broker.audit_db_path}?mode=ro", uri=True) as db:
        held = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")}
        return [
            row
            for at in ledgers
            if _table(at) in held
            for row in db.execute(f"SELECT {at.ID}, state FROM {_table(at)}")  # noqa: S608 - the ledgers' own names
        ]


def _seen(broker: Any, smokeball: Any, mailbox: Any, slot: str) -> dict[str, Any]:
    """What the firm has: rows written on the matter, notices of the slot, and replies in the request's thread."""
    return {
        "writes": len(smokeball.writes),
        "rows": len(smokeball.tabs[next(iter(smokeball.tabs))][0]["rows"]),
        "notices": len(broker.negotiation._db.notices_of(slot)),
        "replies": len(mailbox.sent),
    }


class Stopped(BaseException):
    """The Machine stopped there and then: no handler of its own runs."""


def _stops_at_its_end(work_kind: Any, act: Any) -> None:
    """``act``, with the Machine stopped at the write that closes the task."""
    write = work_kind._write_state

    def cut(task: str, **fields: Any) -> Any:
        if "finished_at" in fields or fields.get("state") == "delivered":
            raise Stopped
        return write(task, **fields)

    work_kind._write_state = cut
    try:
        act()
    except Stopped:
        return
    raise AssertionError("nothing closed the task")


def _work_kind(op: str) -> Any:
    """The seat's own program for the kind; the chronology's file was named another way by the release before."""
    where = {"chron": ("medchron.work_kind", "medchron.lane"), "litigation": ("litigation.workspace_task",)}[op]
    found = next(name for name in where if importlib.util.find_spec(f"tasks.{name}"))
    return importlib.import_module(f"tasks.{found}").build()


def _plan(work_kind: Any, task: str) -> dict[str, Any]:
    """The workspace's delivery of the chronology, as either release plans it."""
    from tasks.medchron import deliver_by_smd
    from test_medchron_deliver_workrunner import _rec

    deliver_by_smd.workspace_delivery.gate = lambda *_a, **_k: {"email": "the Operator will email"}
    deliver_by_smd.workspace_delivery._within_allowance = lambda *_a: None
    record = _rec(covered={"covered": ["d1", "d2"], "uncovered": [], "pulled": 2})
    plan: dict[str, Any] = deliver_by_smd.plan(work_kind, task, record, update=False, notify=True, by="workrunner")
    return plan


def _save(op: str, task: str) -> dict[str, Any]:
    """What the workspace made is saved on the task's row, and the Machine stops before its task is closed."""
    work_kind = _work_kind(op)
    if op == "chron":
        from tasks.medchron import deliver_by_smd

        plan = _plan(work_kind, task)
        _stops_at_its_end(work_kind, lambda: deliver_by_smd.apply(work_kind, plan))
        return {"digest": plan["digest"]}
    from tasks.litigation import workspace_task
    from test_saved_is_answered import _saved

    verdict = ROOT / "verdict.json"
    verdict.write_text(json.dumps(_saved()))
    _stops_at_its_end(work_kind, lambda: workspace_task.deliver(work_kind, task, str(verdict), by="workrunner"))
    return {}


def _look(broker: Any, op: str, *stopped: str) -> None:
    """The seat's own next look; ``stopped``: a day too late to answer, and the Machine stops once SMD was told."""
    from tasks import workspace_take

    work_kind = _work_kind(op)
    if stopped:
        ledger = getattr(broker, KINDS[op])._db
        with sqlite3.connect(broker.audit_db_path) as db:
            db.execute(f"UPDATE {_table(type(ledger))} SET updated_at='2026-01-02T03:04:05Z'")  # noqa: S608 - the ledger's own name
    finish = workspace_take.finish_ended
    if stopped:
        _stops_at_its_end(work_kind, lambda: finish(work_kind))
    else:
        finish(work_kind)


def _answered(broker: Any, op: str, task: str) -> dict[str, Any]:
    """How the task reads to its own release, and how often SMD was told of it and its proof written."""
    work_kind = _work_kind(op)
    state = work_kind._daemon_state(task)
    with sqlite3.connect(broker.audit_db_path) as db:
        said = [kind for (kind,) in db.execute("SELECT action_type FROM audit_log")]
    return {
        "state": {k: state.get(k) for k in ("state", "reason", "delivered_by")},
        "left": bool(state.get("delivery_to_finish")),  # what is in it each release reads under its own names
        "wake": (state.get("wake") or {}).get("pending"),
        "told": list(state.get("proof_alerts") or {}),
        "pages": said.count("DELIVERY_PROOF_FAILED"),
        "proofs": said.count("DELIVERY_PROVEN"),
        "queued": (work_kind.queue / f"{task}.json").exists(),
    }


def python(argv: list[str]) -> int:
    from negotiation_ws_kit import Smokeball
    from workspace_broker.tests.test_reply_binding import FakeMailbox

    at = _layout()
    _environment(at)
    smokeball, mailbox = Kept("smokeball", Smokeball), Kept("mailbox", FakeMailbox)
    broker = _broker(at, mailbox.value)
    _wire(at, broker, smokeball.value)
    try:
        if argv[0] == "-m":
            return importlib.import_module(argv[1]).main(argv[2:])
        if argv[0] == "-c":
            sys.argv = ["-c", *argv[2:]]
            exec(argv[1], {"__name__": "__main__"})  # noqa: S102 - the workspace's own script, as python -c runs it
            return 0
        if argv[0] == "seed":
            print(json.dumps(_seed(at, broker, smokeball.value)))
        elif argv[0] == "seed_kinds":
            print(json.dumps(_seed_kinds(broker)))
        elif argv[0] == "usage":
            with sqlite3.connect(broker.audit_db_path) as db:
                print(
                    json.dumps(db.execute("SELECT run, work_kind FROM drafting_usage_runs ORDER BY rowid").fetchall())
                )
        elif argv[0] == "states":
            print(json.dumps(_states(broker)))
        elif argv[0] == "save":
            print(json.dumps(_save(*argv[1:])))
        elif argv[0] == "look":
            _look(broker, *argv[1:])
        elif argv[0] == "digest":
            print(json.dumps(_plan(_work_kind("chron"), argv[1])["digest"]))
        elif argv[0] == "answered":
            print(json.dumps(_answered(broker, *argv[1:])))
        elif argv[0] == "seen":
            print(json.dumps(_seen(broker, smokeball.value, mailbox.value, argv[1])))
        elif (
            argv[0] == "break"
        ):  # the next write to the matter lands and its answer is lost, and so is the next reply's
            smokeball.value.crash_on = len(smokeball.value.writes) + 1
            mailbox.value.post_status, mailbox.value.post_lands_anyway = 503, True
        elif argv[0] == "mend":
            mailbox.value.post_status = None
        return 0
    finally:
        smokeball.keep()
        mailbox.keep()


if __name__ == "__main__":
    sys.exit(ssh(sys.argv[-1]) if sys.argv[1] == "ssh" else python(sys.argv[2:]))
