"""The chronology kind's seat for the workspace-route tests: the REAL chronology
kind of work (built by its own ``build_work_kind``) against the REAL broker over its socket
(the host matrix's seat, ``host_matrix_kit.py``), and the verbs a test drives on
it (submit, resume, SMD's hand delivery, a resubmit).

Until 2026-12-12 this module was also the chronology LIFECYCLE MATRIX: every
task state x every event, graded on where the task ended, built around the
seat's own chronology child. That child and its run are removed (the firm's
workspace makes every chronology), so the matrix, its cells and its golden went
with them; what stays is the seat the workspace-route tests stand on.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from host_matrix_cells import Run
from host_matrix_kit import build_broker, freeze_broker_clock, seed_random, serve
from host_matrix_work_kinds import remove

PROOF = {
    "readback": "confirmed",
    "files": [{"name": "x.docx", "file_id": "f1", "size": 10, "sha256": "a" * 64}],
    "review": "passed",
    "review_cents": 0,
}
DELIVERY_FILES = [{"name": "A.docx", "sha256": "ab", "bytes": 10, "confirmed": True}]
SETTLE_TICKS = 8
SETTLE_STEP = 1000.0
ALLOWANCE = 100_000


@dataclass
class Life:
    """One seat, one chronology kind of work, and the cell's record."""

    run: Run
    children: list[Callable[[Path], tuple[int, str]]] = field(default_factory=list)
    during: list[Callable[[], Any]] = field(default_factory=list)
    acts: list[tuple[str, str]] = field(default_factory=list)
    #: Delivered messages the firm had before the broker came back (``broker_away_past_bound``).
    told_while_away: int = 0
    #: Whether the task's ending came while the broker was away.
    ended_while_away: bool = False
    #: Indexes of the gateway's posts it answered with an error (never delivered).
    refused_posts: set[int] = field(default_factory=set)
    #: Lifts the broker's injected error (``_error_ending``): SMD's repair.
    heal: Callable[[], Any] | None = None

    @property
    def work_kind(self) -> Any:
        return self.run.work_kind

    @property
    def seat(self) -> Any:
        return self.run.seat

    def client(self) -> Any:
        from tasks.broker_client import BrokerClient

        return BrokerClient(str(self.seat.socket_path))

    def child(self, work_kind: Any, task_id: str, argv: list[str], **_kw: Any) -> tuple[int, str]:
        jd = work_kind.task_dir(task_id)
        self.run.launches.rows.append({"task_id": task_id, "argv": list(argv)})
        while self.during:
            self.during.pop(0)()
        make = self.children.pop(0) if self.children else delivered()
        return make(jd)

    def submit(self, number: str = "2026-PI-102", matter: str = "m-1") -> str:
        env = _envelope(number, matter)
        return self.run.broker.medchron._db.submit(env, remaining=40)

    def tick(self) -> Any:
        return self.work_kind.tick()

    def settle(self) -> None:
        for _ in range(SETTLE_TICKS):
            self.seat.now["t"] += SETTLE_STEP
            if self.tick() is None and not _wakes_pending(self):
                return


def _envelope(number: str, matter: str) -> dict[str, Any]:
    unit = {"unit": "alpha", "client_name": "Alpha Example", "name_token": "Example", "surname": "Example"}
    return {
        "matter": {"id": matter, "number": number, "title": "Example v. Example"},
        "units": [{**unit, "dob": "01/02/1980"}],
        "incident": {"date": "2026-01-15", "source": "administrator_request"},
        "cap_usd": 25.0,
        "requested_by": "admin@firm.example",
        "request_ref": f"<req-{matter}@firm.example>",
    }


def _wakes_pending(life: Life) -> bool:
    for p in life.seat.run_dir.glob("[jt]*[bk]s/*/daemon.json"):
        if (json.loads(p.read_text(encoding="utf-8")).get("wake") or {}).get("pending"):
            return True
    return False


def _verdict(jd: Path, outcome: str, *, stage: str | None, reason: str | None, **kw: Any) -> None:
    """A verdict in the shape the chronology child wrote (one object per unit)."""
    from tasks import verdict as verdict_mod

    o = {"unit": "alpha", "outcome": outcome, "reason": reason, "stage": stage, "dollars": 1.0, "pages": 30,
         "documents": 4, **kw}  # fmt: skip
    verdict_mod.write(jd, json.dumps([o]))


def delivered(proof: dict[str, Any] | None = None) -> Callable[[Path], tuple[int, str]]:
    def make(jd: Path) -> tuple[int, str]:
        _verdict(jd, "delivered", stage=None, reason=None, folder_id="folder-9", files=list(DELIVERY_FILES),
                 proof=dict(proof or PROOF))  # fmt: skip
        return 0, ""

    return make


def ended(outcome: str, stage: str, reason: str, exit_code: int | None = None) -> Callable[[Path], tuple[int, str]]:
    def make(jd: Path) -> tuple[int, str]:
        _verdict(jd, outcome, stage=stage, reason=reason, **({"exit_code": exit_code} if exit_code else {}))
        return {"held": 3, "refused": 4}.get(outcome, 1), ""

    return make


def stopped(life: Life, code: int) -> Callable[[Path], tuple[int, str]]:
    """A child cut short by the Machine's stop: no verdict, the stop flag set."""

    def make(jd: Path) -> tuple[int, str]:
        life.work_kind.stopping = lambda: True
        return code, ""

    return make


def build(tmp_path: Path, mp: Any) -> tuple[Life, Any]:
    """The seat, the broker on its socket (a context to enter) and the kind of work."""
    r = Run(tmp_path, mp, "medchron", "delivered")
    r.setup()
    r.broker = build_broker(r.seat)
    freeze_broker_clock(mp, r.seat)
    seed_random(mp)
    _author_allowance(r.seat.root / "customer.yaml")
    life = Life(run=r)
    from tasks import child as child_mod
    from tasks.medchron import work_kind as medchron_work_kind

    mp.setattr(child_mod, "run_child", life.child)
    from tasks import work_kind_fingerprint

    mp.setenv(
        work_kind_fingerprint.ENV, str(r.seat.root / work_kind_fingerprint.NAME)
    )  # written by ``release_drain`` only
    if hasattr(medchron_work_kind, "run_child"):
        mp.setattr(medchron_work_kind, "run_child", life.child)
    return life, serve(r.seat, r.broker)


def _author_allowance(path: Path) -> None:
    import yaml

    from workspace_broker.medchron_ledger import ALLOWANCE_KEY, SKILL_NAME

    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    for persona in doc["personas"]:
        for skill in persona["skills"]:
            if skill["name"] == SKILL_NAME:
                skill["settings"] = {ALLOWANCE_KEY: ALLOWANCE}
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")


def teardown(life: Life) -> None:
    logging.getLogger("tasks").removeHandler(life.run.handler)
    remove(life.run.sock_dir)


# ---------------------------------------------------------------------------
# Reaching a state
# ---------------------------------------------------------------------------

#: The full chronology's audit holds when an entry could not be read against
#: its cited pages, or the corrections passed the edit tripwire
#: (``stages/entry_audit``, 2026-11-18; it was the per-claim coverage gate).
AUDIT_HOLD = "audit coverage: entry N2 was not read against its pages"


def reach(life: Life, state: str) -> str:
    """Submit one task and tick it into ``state``; returns its id. ``running``
    is reached by the event's own tick (the event runs during the child)."""
    jid = life.submit()
    if state in ("submitted", "running"):
        return jid
    if state == "parked":
        _sticky(life, "HARD_STOP")
        life.tick()
        return jid
    make = {
        "held": ended("held", "audit", AUDIT_HOLD),
        "failed": ended("failed", "extract", "extract: a stage failed"),
        "delivered": delivered(),
        "requeued_waiting": ended("failed", "map", "map: model API error (infrastructure)", exit_code=75),
    }[state]
    life.children.append(make)
    life.tick()
    if state == "delivered":
        life.tick()  # its DELIVER wake
    return jid


def _sticky(life: Life, level: str) -> None:
    db = life.seat.root / "sticky.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE IF NOT EXISTS sticky_stop_state (scope TEXT, level TEXT)")
    conn.execute("DELETE FROM sticky_stop_state")
    conn.execute("INSERT INTO sticky_stop_state VALUES ('seat', ?)", (level,))
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# The events (each the real verb, tool write or tick the seat would see)
# ---------------------------------------------------------------------------


def _resume(life: Life, jid: str, **extra: Any) -> None:
    from tasks.broker_client import BrokerError

    try:
        life.client()._request({"action": "medchron_task_resume", "task_id": jid, "reason": "the matrix fixed it",
                                "redo": [], **extra})  # fmt: skip
        life.acts.append(("medchron_task_resume", "accepted"))
    except BrokerError:
        life.acts.append(("medchron_task_resume", "refused"))


def _marker(life: Life, jid: str, intervention: str, redo: list[str]) -> None:
    """The marker each ``*_decide`` tool and ``redo_doc`` writes in ``apply``,
    in its own shape (``medchron/<tool>.py``), at the daemon's own path."""
    from tasks.resume import MARKER_PREFIX

    life.work_kind.queue.mkdir(parents=True, exist_ok=True)
    body = {"task_id": jid, "intervention": intervention, "reason": f"{intervention} recorded by SMD", "redo": redo}
    (life.work_kind.queue / f"{MARKER_PREFIX}{jid}.json").write_text(json.dumps(body), encoding="utf-8")
    life.acts.append((intervention, "written"))


def _hand(life: Life, jid: str) -> None:
    from tasks.medchron import deliver_by_smd

    rec = {"documents": 4, "pages": 30, "cents": 100, "folder_id": "folder-9",
           "files": [{"name": "A.docx", "file_id": "f1", "bytes": 10, "sha256": "a" * 64}],
           "covered": {"covered": [], "uncovered": [], "pulled": 0},
           "filed_at": datetime.now(timezone.utc).isoformat()}  # fmt: skip

    class _Filed:  # the matter in Smokeball, holding the file: --notify reads it
        def list_files(self, matter_id: str) -> list[dict[str, Any]]:
            return [{"id": "f1", "name": "A.docx", "size": 10}]

    try:
        # The runbook's path: the requester is told (--notify), files proven on the matter.
        p = deliver_by_smd.plan(life.work_kind, jid, rec, update=False, notify=True, seat_factory=_Filed)
    except deliver_by_smd.Refused:
        life.acts.append(("deliver_by_smd", "refused"))
        return
    deliver_by_smd.apply(life.work_kind, p)
    life.acts.append(("deliver_by_smd", "accepted"))


def _resubmit(life: Life, jid: str) -> None:
    reply = life.client()._request({"action": "medchron_task_submit", "envelope": _envelope("2026-PI-102", "m-1")})
    life.acts.append(("medchron_task_submit", "accepted" if reply.get("accepted") else "refused"))
