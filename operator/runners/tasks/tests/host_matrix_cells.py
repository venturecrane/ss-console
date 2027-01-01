"""One host matrix cell: build a seat, run the cell's steps through the real
kind of work, and record what every step left behind (``host_matrix_kit.py`` says
what is recorded and why)."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from pathlib import Path
from typing import Any, Callable

from host_matrix_kit import (
    CLOCK,
    ENDINGS,
    WORK_KINDS,
    NOT_APPLICABLE,
    PASSED_ENV,
    SLUG,
    WAKE_SECRET,
    Launches,
    Seat,
    broker_down,
    broker_up,
    build_broker,
    freeze_broker_clock,
    install_child,
    machine_stopping,
    secret_names,
    seed_random,
    serve,
)
from host_matrix_work_kinds import KITS, WorkKindKit, break_settings, remove
from host_matrix_normal import Normal, fixed_root, readers

#: Every cell the matrix runs: kind of work x ending, less the declared not-applicable.
CELLS = tuple(
    f"{work_kind}/{ending}"
    for work_kind in WORK_KINDS
    for ending in ENDINGS
    if f"{work_kind}/{ending}" not in NOT_APPLICABLE
)
#: The endings a verdict-returning child stands for.
VERDICT_ENDINGS = (
    "delivered",
    "held",
    "failed",
    "no_verdict_usage",
    "stopped_by_smd_running",
    "machine_stop",
    "broker_down_mid_run",
)


# ---------------------------------------------------------------------------
# One cell
# ---------------------------------------------------------------------------


class _Lines(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(f"{record.levelname} {record.name} {record.getMessage()}")


class Run:
    """The seat, the kind of work and the recorder for one cell."""

    def __init__(self, tmp_path: Path, mp: Any, work_kind_name: str, ending: str) -> None:
        self.work_kind_name, self.ending = work_kind_name, ending
        self.kit: WorkKindKit = KITS[work_kind_name]
        # A resolved root of the same length on every machine (fixed_root says why).
        self.sock_dir = fixed_root()
        self.seat = Seat(root=self.sock_dir / "seat", sock_dir=self.sock_dir)
        self.mp = mp
        self.launches = Launches(ending=ending if ending in VERDICT_ENDINGS else "delivered")
        self.steps: list[dict[str, Any]] = []
        self.norm = Normal([tmp_path, self.sock_dir], secret_names())
        self.marks = {"wire": 0, "posts": 0, "launches": 0, "audit": 0, "log": 0}
        self.handler = _Lines()
        self.work_kind: Any = None
        self.task_id = ""

    # -- the seat -------------------------------------------------------------
    def setup(self) -> None:
        from tasks import work_kinds, work_kind_proof

        seat, mp = self.seat, self.mp
        seat.run_dir.mkdir(parents=True)
        for work_kind in work_kinds.QUEUED_KINDS:
            (seat.run_dir / work_kinds.KIND_QUEUE_DIR[work_kind]).mkdir()
        cg = seat.root / "cgroup"
        cg.mkdir()
        (cg / "cgroup.controllers").write_text("cpu memory pids\n")
        # No secret from the shell running the tests reaches a child: every
        # registry name is unset, then the passed names get their placeholders.
        for name in sorted(self.norm.secrets):
            mp.delenv(name, raising=False)
        for name in PASSED_ENV:
            mp.setenv(name, f"value-of-{name}")
        pricing = seat.root / "pricing.json"
        from jobs_testkit import PRICING

        pricing.write_text(json.dumps(PRICING), encoding="utf-8")
        mp.setenv("TASKS_PRICING_JSON", str(pricing))
        mp.setenv("CUSTOMER_SLUG", SLUG)
        mp.setenv("SMD_TASK_STOP_GRACE_SECONDS", "0")
        mp.setenv("SMD_TASKS_GATE_URL", "http://127.0.0.1:1")
        mp.setenv("WEBHOOK_SECRET_MCP", WAKE_SECRET)
        if self.kit.queue_env:
            mp.setenv(self.kit.queue_env, str(seat.run_dir / work_kinds.KIND_QUEUE_DIR[self.kit.queue_work_kind]))
        for k, v in self.kit.env(seat).items():
            mp.setenv(k, v)
        if self.ending != "lane_unproven":
            keys = sorted(
                {work_kind_proof.work_kind_key(work_kind, {}) for work_kind in work_kinds.QUEUED_KINDS}
                | self._own_key()
            )
            (seat.run_dir / work_kind_proof.AUTHORED_NAME).write_text(
                "lanes:\n" + "".join(f"  {k}: {{verify_id: vfy_01KTJ0BX0000000000000000AA}}\n" for k in keys)
            )
        install_child(mp, self.launches, seat)
        logging.getLogger("tasks").addHandler(self.handler)

    def _own_key(self) -> set[str]:
        from tasks import work_kind_proof

        if self.work_kind_name == "library_setup":
            return {f"{work_kind_proof.SKILLS['drafting']}.{work_kind_proof.LIBRARY_SETUP_CLASS}"}
        if self.work_kind_name == "drafting":
            return {f"{work_kind_proof.SKILLS['drafting']}.mediation_brief"}
        return set()

    def build(self, port: int) -> Any:
        from tasks.broker_client import BrokerClient
        from tasks.daemon import Daemon

        self.mp.setenv("SMD_TASKS_GATE_URL", f"http://127.0.0.1:{port}")
        d = Daemon(
            run_dir=self.seat.run_dir,
            broker=BrokerClient(str(self.seat.socket_path)),
            runner_cmd=[],
            customer_slug=SLUG,
            sticky_db=str(self.seat.root / "sticky.db"),
            cgroup_root=self.seat.root / "cgroup",
            child_uid=None,
            clock=self.seat.clock,
        )
        work_kind = self.kit.module().build_work_kind(d)
        work_kind.clock = self.seat.clock
        work_kind.child_uid = None
        work_kind.drain_seconds = 0.0
        work_kind.heartbeat_seconds = 3600.0
        self.work_kind = work_kind
        return work_kind

    # -- recording --------------------------------------------------------------
    def _audit(self) -> list[dict[str, Any]]:
        try:
            conn = sqlite3.connect(self.seat.audit_db)
            rows = conn.execute(
                "SELECT rowid, action_type, actor, skill_name, matter_ref, metadata FROM audit_log WHERE rowid > ? ORDER BY rowid",
                (self.marks["audit"],),
            ).fetchall()
            conn.close()
        except sqlite3.Error:
            return []
        if rows:
            self.marks["audit"] = rows[-1][0]
        return [
            {"action_type": a, "actor": b, "skill": c, "matter_ref": m, "metadata": json.loads(md or "null")}
            for _r, a, b, c, m, md in rows
        ]

    def _since(self, key: str, rows: list[Any]) -> list[Any]:
        out = rows[self.marks[key] :]
        self.marks[key] = len(rows)
        return out

    def _tasks(self) -> tuple[dict[str, Any], dict[str, str]]:
        daemon: dict[str, Any] = {}
        files: dict[str, str] = {}
        # A folder of tasks under either of its names (jobs, tasks): the release before this one is measured too.
        for p in sorted(self.seat.run_dir.glob("*[bk]s/*/daemon.json")):
            daemon[f"{p.parent.parent.name}/{p.parent.name}"] = json.loads(p.read_text(encoding="utf-8"))
        for name in ("job.json", "job.yaml"):
            for p in sorted(self.seat.run_dir.glob(f"*[bk]s/*/{name}")):
                files[f"{p.parent.parent.name}/{p.parent.name}/{name}"] = p.read_text(encoding="utf-8")
        return daemon, files

    def _tree(self) -> list[str]:
        root = self.seat.root
        skip = ("inputs/", "state/")
        return sorted(
            str(p.relative_to(root)) + ("/" if p.is_dir() else "")
            for p in root.rglob("*")
            if not str(p.relative_to(root)).startswith(skip) and "__pycache__" not in p.parts
        )

    def _cgroup(self) -> dict[str, str]:
        cg = self.seat.root / "cgroup"
        return {
            str(p.relative_to(cg)): ("<PID>" if p.name == "cgroup.procs" else p.read_text().strip())
            for p in sorted(cg.rglob("*"))
            if p.is_file()
        }

    def snap(self, step: str, result: Any) -> None:
        daemon, files = self._tasks()
        launches = self._since("launches", self.launches.rows)
        children = [{**c, "env": self.norm.env(c["env"])} for c in launches]
        self.steps.append(
            self.norm(
                {
                    "step": step,
                    "result": result,
                    "wire": self._since("wire", self.seat.log),
                    "audit": self._audit(),
                    "daemon": daemon,
                    "job_files": files,
                    "children": [{**c, "env": c["env"]} for c in children],
                    "cgroup": self._cgroup() if children else {},
                    "wake_posts": self._since("posts", self.seat.posts),
                    "log": self._since("log", self.handler.lines),
                    "tree": self._tree(),
                    "readers": readers(self.seat.run_dir),
                }
            )
        )
        # The child env is normalised on its own (secret masking), never twice.
        for got, raw in zip(self.steps[-1]["children"], children):
            got["env"] = raw["env"]

    # -- steps ---------------------------------------------------------------------------
    def tick(self, label: str = "tick") -> None:
        self.snap(label, self.work_kind.tick())

    def submit(self) -> str:
        self.task_id = self.kit.submit(self.broker, self.seat)
        self.snap("submit", "queued")
        return self.task_id

    def advance(self, seconds: float) -> None:
        self.seat.now["t"] += seconds


def run_cell(tmp_path: Path, mp: Any, cell: str) -> list[dict[str, Any]]:
    work_kind_name, ending = cell.split("/")
    r = Run(tmp_path, mp, work_kind_name, ending)
    r.setup()
    r.broker = build_broker(r.seat)
    freeze_broker_clock(mp, r.seat)
    seed_random(mp)
    try:
        with serve(r.seat, r.broker) as port:
            r.build(port)
            STEPS[ending](r)
    finally:
        logging.getLogger("tasks").removeHandler(r.handler)
        remove(r.sock_dir)
    return r.steps


# ---------------------------------------------------------------------------
# The endings
# ---------------------------------------------------------------------------


def _plain(r: Run) -> None:
    """Delivered, held, failed, a lost verdict, SMD's stop mid-run: one run, then the wake."""
    r.submit()
    r.tick("run")
    r.tick("wake")


def _stopped_queued(r: Run) -> None:
    from tasks import smd_stop

    jid = r.submit()
    smd_stop.stop_queued(
        r.work_kind.queue, r.work_kind.task_dir(jid), by="smd@example.test", why="matrix stop", at=CLOCK
    )
    r.snap("smd stop (queued)", "stopped")
    r.tick("sweep")
    r.tick("idle")


def _machine_stop(r: Run) -> None:
    r.submit()
    # The Machine stops once the child is under way (host_matrix_child writes the mark).
    r.work_kind.stopping = machine_stopping(r.work_kind)
    r.tick("run, Machine stopping")
    r.work_kind.stopping = lambda: False
    r.launches.ending = "delivered"
    r.tick("next boot")
    r.tick("wake")


def _settings_missing(r: Run) -> None:
    r.submit()
    break_settings(r.kit)
    r.snap("settings removed", "removed")
    r.tick("first")
    r.advance(3601)
    r.tick("second")
    r.tick("wake")


def _broker_unreachable(r: Run) -> None:
    r.submit()
    hidden = broker_down(r.seat)
    r.tick("broker down")
    broker_up(r.seat, hidden)
    r.tick("broker back")
    r.tick("wake")


def _seat_paused(r: Run) -> None:
    r.submit()
    db = r.seat.root / "sticky.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE sticky_stop_state (scope TEXT, level TEXT)")
    conn.execute("INSERT INTO sticky_stop_state VALUES ('seat', 'HARD_STOP')")
    conn.commit()
    conn.close()
    r.tick("paused")
    r.tick("still paused")
    conn = sqlite3.connect(db)
    conn.execute("UPDATE sticky_stop_state SET level = 'OK'")
    conn.commit()
    conn.close()
    r.tick("cleared")
    r.tick("wake")


def _busy(r: Run) -> None:
    r.submit()
    pid = r.seat.run_dir / str(r.kit.busy_pid)
    pid.write_text(str(os.getpid()))
    r.tick("busy")
    pid.unlink()
    r.advance(31)
    r.tick("free")
    r.tick("wake")


def _resume_failed(r: Run) -> None:
    from tasks.broker_client import BrokerClient

    r.launches.ending = "failed"
    jid = r.submit()
    r.tick("run")
    req: dict[str, Any] = {"action": f"{r.kit.verbs}_task_resume", "task_id": jid, "reason": "the matrix fixed it"}
    if r.work_kind_name == "drafting":
        req["by"] = "matrix"  # a drafting resume names who at SMD took it
    if r.work_kind_name == "medchron":
        req["redo"] = []  # the chronology's resume names the stages it reopens
    reply = BrokerClient(str(r.seat.socket_path))._request(req)
    r.snap("resume requested", reply.get("ok"))
    r.launches.ending = "delivered"
    r.tick("resumed run")
    r.tick("wake")


def _work_kind_unproven(r: Run) -> None:
    from tasks import work_kind_proof

    r.submit()
    r.tick("unproven")
    env = json.loads((r.work_kind.queue / f"{r.task_id}.json").read_text(encoding="utf-8"))
    key = work_kind_proof.work_kind_key(r.work_kind.WORK_KIND, env)
    work_kind_proof.append_event(
        r.seat.run_dir, {"event": "proven", "key": key, "verify_id": "vfy_01KTJ0BX0000000000000000AA"}
    )
    r.snap("proven", key)
    r.tick("proven run")
    r.tick("wake")


def _wake_run(r: Run) -> None:
    """A run that leaves a DELIVER wake pending: delivered, or for the
    negotiation kind of work (whose delivered task wakes per notice) failed."""
    r.launches.ending = "failed" if r.work_kind_name == "negotiation" else "delivered"
    r.submit()
    r.tick("run")


def _wake_paused(r: Run) -> None:
    _wake_run(r)
    r.seat.gate_status = 503
    r.tick("gateway paused")
    r.seat.gate_status = 200
    r.tick("gateway back")


def _wake_lost(r: Run) -> None:
    _wake_run(r)
    r.seat.gate_status = 500
    for n in range(1, 6):
        r.tick(f"gateway refuses {n}")
    r.seat.gate_status = 200
    r.tick("gateway back")


def _broker_down_mid_run(r: Run) -> None:
    """The broker goes away while the child runs (the child takes the socket
    away): the ending cannot be recorded; the broker comes back."""
    r.submit()
    r.tick("run, broker gone mid-run")
    broker_up(r.seat, r.seat.sock_dir / "b.sock.down")
    r.tick("broker back")
    r.tick("wake")


def _orphan_envelope(r: Run) -> None:
    """An envelope in the queue with no ledger row: quarantined, never run."""
    from tasks import work_kinds

    q = r.seat.run_dir / work_kinds.KIND_QUEUE_DIR[r.kit.queue_work_kind]
    (q / "01KTJ0BX0000000000000000ZZ.json").write_text(json.dumps({"task_id": "01KTJ0BX0000000000000000ZZ"}))
    r.snap("orphan written", "written")
    r.tick("claim")


def _another(ref: str) -> str:
    """Another request's reference, in the same shape: the next scheduled
    slot, or another email's message id."""
    if ref.startswith("scheduled:"):
        return ref[:-2] + f"{(int(ref[-2:]) + 1) % 24:02d}"
    if ref.startswith("<") and "@" in ref:
        return ref.replace("@", "-second@", 1)
    return f"{ref}-second"


def _another_task(env: dict[str, Any]) -> dict[str, Any]:
    """Another request for other work (another matter, another caseload), so
    no kind's duplicate rule refuses it as the first task again."""
    out = dict(env)
    for key in ("request_ref", "message_ref"):
        if key in out:
            out[key] = _another(str(out[key]))
    if isinstance(out.get("matter"), dict):
        m = dict(out["matter"])
        m["id"] = str(m.get("id", ""))[:-1] + "9"
        m["number"] = f"{m.get('number', '')}-2"
        out["matter"] = m
    if isinstance(out.get("matter_id"), str):
        out["matter_id"] = out["matter_id"][:-1] + "9"
    scope = out.get("scope")
    if isinstance(scope, dict) and scope.get("paralegal_staff_ids"):
        out["scope"] = {**scope, "paralegal_staff_ids": [i[:-1] + "9" for i in scope["paralegal_staff_ids"]]}
    elif isinstance(scope, dict) and isinstance(scope.get("assisting"), dict):
        out["scope"] = {**scope, "assisting": {"names": ["Robin Example"]}}
    return out


def _queued_behind_same_work_kind(r: Run) -> None:
    """A second task of the same kind of work, submitted before the first has run: it
    waits in the kind's queue, is claimed once the first has finished, and
    each task gets its one wake (the ending ``medchron/busy`` does not cover:
    that is a wait behind another kind's child)."""
    r.submit()
    db = getattr(r.broker, r.kit.queue_work_kind)._db
    real = db.submit

    def second(env: dict[str, Any], *a: Any, **k: Any) -> str:
        # Another request: its own message, so the kind's duplicate rule admits it.
        return real(_another_task(env), *a, **k)

    r.mp.setattr(db, "submit", second)
    r.kit.submit(r.broker, r.seat)
    r.snap("second submit", "queued")
    r.tick("first")
    r.tick("second")
    r.tick("wake")


STEPS: dict[str, Callable[[Run], None]] = {
    "queued_behind_same_lane": _queued_behind_same_work_kind,
    "broker_down_mid_run": _broker_down_mid_run,
    "orphan_envelope": _orphan_envelope,
    "wake_paused": _wake_paused,
    "wake_lost": _wake_lost,
    "delivered": _plain,
    "held": _plain,
    "failed": _plain,
    "no_verdict_usage": _plain,
    "stopped_by_smd_running": _plain,
    "stopped_by_smd_queued": _stopped_queued,
    "machine_stop": _machine_stop,
    "settings_missing": _settings_missing,
    "broker_unreachable": _broker_unreachable,
    "seat_paused": _seat_paused,
    "busy": _busy,
    "resume_failed": _resume_failed,
    "lane_unproven": _work_kind_unproven,
}
assert set(STEPS) == set(ENDINGS)

__all__ = ["CELLS", "Run", "run_cell"]
