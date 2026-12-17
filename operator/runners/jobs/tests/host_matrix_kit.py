"""The job host matrix: every lane host x every ending its code can reach,
run through the REAL lane class (built by its own ``build_lane``), the REAL
broker (``workspace_broker.server.Broker`` with every lane's verbs and
ledgers, answering over a real unix socket through the runner's real
``BrokerClient``), the real ``child.run_child`` spawning a real process, and
the real lane-proof gate. Only the child's RUN class is swapped
(``host_matrix_child.py``), for one returning the cell's verdict built by the
lane's own verdict class.

Each cell is a short list of steps. After every step the matrix records:

* ``result``: what the step returned (a tick's state word);
* ``wire``: every broker request and reply, as the bytes crossed the socket;
* ``audit``: every audit row the broker appended (action type and metadata);
* ``daemon``: every job dir's ``daemon.json``;
* ``job_files``: ``job.json`` / ``job.yaml`` as the lane wrote them;
* ``children``: each child launch: argv, env (verbatim: every secret is its
  placeholder), cwd, pid file, whether a cgroup preexec ran, and the cgroup
  tree after;
* ``wake_posts``: each DELIVER wake the gateway received;
* ``log``: the runner's warning and error lines;
* ``tree``: the run dir's file names;
* ``readers``: what the fleet busy probe (``bin/lib/fleet/remote_busy_probe``
  judged by ``busy.decide``) and the heartbeat reader
  (``hermes-smd-overlay/shared/fleet_facts.read_lane_counts``) say of the run dir.

Volatile values are normalised (temp paths, ULIDs in order of appearance,
timestamps, epochs, pids) so a golden is the same on any machine.
"""

from __future__ import annotations

import contextlib
import http.server
import importlib.util
import json
import os
import re
import socketserver
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

OPERATOR = Path(__file__).resolve().parents[3]
if str(OPERATOR) not in sys.path:
    sys.path.insert(0, str(OPERATOR))

from bin.lib.golden_diff import diffs, load_allowed, reviewed, unexplained  # noqa: E402 - needs the tree root on sys.path, set just above

CHILD = Path(__file__).resolve().parent / "host_matrix_child.py"
GOLDENS = Path(__file__).resolve().parent / "goldens" / "host_matrix"
#: The lane clock. Far from the real date, so a value read from the lane clock
#: and one read from the wall clock never look alike after normalising.
CLOCK = 1_700_000_000.0
WAKE_SECRET = "host-matrix-wake-secret"
SLUG = "example"

LANES = ("medchron", "demand", "drafting", "library_setup", "litigation", "negotiation", "records")
ENDINGS = (
    "delivered",
    "held",
    "failed",
    "no_verdict_usage",
    "stopped_by_smd_queued",
    "stopped_by_smd_running",
    "machine_stop",
    "settings_missing",
    "broker_unreachable",
    "seat_paused",
    "busy",
    "resume_failed",
    "lane_unproven",
    "wake_paused",
    "wake_lost",
    "broker_down_mid_run",
    "orphan_envelope",
    "queued_behind_same_lane",
)

#: Cells the host code cannot reach, each with the reason read from the code.
NOT_APPLICABLE: dict[str, str] = {
    "medchron/busy": "the chronology waits on no other lane's child (medchron/lane.py run_job has no busy check)",
    "demand/busy": "the demand lane waits on no other lane's child (demand_lane.py run_job has no busy check)",
    "library_setup/busy": "library setup runs inside the drafting lane before its demand-child wait (drafting_lane.py run_job returns library_setup_lane.run first)",
    "library_setup/settings_missing": "library setup runs before the drafting inputs check (drafting_lane.py run_job) and loads no firm file itself",
    "library_setup/resume_failed": "a library setup row has no resume verb (library_setup_verbs.VERBS)",
    "negotiation/held": "the negotiation lane records only delivered or failed (negotiation_lane.py _report)",
    "negotiation/settings_missing": "the negotiation lane loads no firm inputs before it runs (negotiation_lane.py run_job)",
    "records/wake_paused": "the records lane sends no DELIVER wake: its reply is an SMD review row (records_lane.py dispatch_wakes)",
    "records/wake_lost": "the records lane sends no DELIVER wake: its reply is an SMD review row (records_lane.py dispatch_wakes)",
    "library_setup/orphan_envelope": "an orphan envelope is quarantined before its kind is read; the drafting cell holds it (daemon.py claim_next)",
    "negotiation/queued_behind_same_lane": "one negotiation job at a time: a second is refused while one is queued or running, never queued behind it (negotiation_ledger.submit)",
    "library_setup/queued_behind_same_lane": "a second library setup is refused while one is underway, never queued (library_setup_ledger.Underway)",
    "medchron/queued_behind_same_lane": "the seat runs no chronology job since 2026-12-12: the firm's workspace makes every one, the lane never admits a job (medchron/lane.py RUNS_ON_SEAT), and the old run (jobs run) is removed",
    "medchron/delivered": "the seat runs no chronology job since 2026-12-12: the firm's workspace makes every one, the lane never admits a job (medchron/lane.py RUNS_ON_SEAT), and the old run (jobs run) is removed",
    "medchron/stopped_by_smd_running": "the seat runs no chronology job since 2026-12-12: the firm's workspace makes every one, the lane never admits a job (medchron/lane.py RUNS_ON_SEAT), and the old run (jobs run) is removed",
    "medchron/broker_unreachable": "the seat runs no chronology job since 2026-12-12: the firm's workspace makes every one, the lane never admits a job (medchron/lane.py RUNS_ON_SEAT), and the old run (jobs run) is removed",
    "medchron/no_verdict_usage": "the seat runs no chronology job since 2026-12-12: the firm's workspace makes every one, the lane never admits a job (medchron/lane.py RUNS_ON_SEAT), and the old run (jobs run) is removed",
    "medchron/machine_stop": "the seat runs no chronology job since 2026-12-12: the firm's workspace makes every one, the lane never admits a job (medchron/lane.py RUNS_ON_SEAT), and the old run (jobs run) is removed",
    "medchron/broker_down_mid_run": "the seat runs no chronology job since 2026-12-12: the firm's workspace makes every one, the lane never admits a job (medchron/lane.py RUNS_ON_SEAT), and the old run (jobs run) is removed",
    "medchron/seat_paused": "the seat runs no chronology job since 2026-12-12: the firm's workspace makes every one, the lane never admits a job (medchron/lane.py RUNS_ON_SEAT), and the old run (jobs run) is removed",
    "medchron/failed": "the seat runs no chronology job since 2026-12-12: the firm's workspace makes every one, the lane never admits a job (medchron/lane.py RUNS_ON_SEAT), and the old run (jobs run) is removed",
    "medchron/settings_missing": "the seat runs no chronology job since 2026-12-12: the firm's workspace makes every one, the lane never admits a job (medchron/lane.py RUNS_ON_SEAT), and the old run (jobs run) is removed",
    "medchron/resume_failed": "the seat runs no chronology job since 2026-12-12: the firm's workspace makes every one, the lane never admits a job (medchron/lane.py RUNS_ON_SEAT), and the old run (jobs run) is removed",
    "medchron/wake_paused": "the seat runs no chronology job since 2026-12-12: the firm's workspace makes every one, the lane never admits a job (medchron/lane.py RUNS_ON_SEAT), and the old run (jobs run) is removed",
    "medchron/lane_unproven": "the seat runs no chronology job since 2026-12-12: the firm's workspace makes every one, the lane never admits a job (medchron/lane.py RUNS_ON_SEAT), and the old run (jobs run) is removed",
    "medchron/wake_lost": "the seat runs no chronology job since 2026-12-12: the firm's workspace makes every one, the lane never admits a job (medchron/lane.py RUNS_ON_SEAT), and the old run (jobs run) is removed",
    "medchron/held": "the seat runs no chronology job since 2026-12-12: the firm's workspace makes every one, the lane never admits a job (medchron/lane.py RUNS_ON_SEAT), and the old run (jobs run) is removed",
    "demand/delivered": "the seat runs no demand job since 2026-12-12: the firm's workspace runs it, and the old run (jobs demand) is removed",
    "demand/failed": "the seat runs no demand job since 2026-12-12: the firm's workspace runs it, and the old run (jobs demand) is removed",
    "demand/held": "the seat runs no demand job since 2026-12-12: the firm's workspace runs it, and the old run (jobs demand) is removed",
    "demand/machine_stop": "the seat runs no demand job since 2026-12-12: the firm's workspace runs it, and the old run (jobs demand) is removed",
    "demand/stopped_by_smd_running": "the seat runs no demand job since 2026-12-12: the firm's workspace runs it, and the old run (jobs demand) is removed",
    "demand/no_verdict_usage": "the seat runs no demand job since 2026-12-12: the firm's workspace runs it, and the old run (jobs demand) is removed",
    "demand/broker_unreachable": "the seat runs no demand job since 2026-12-12: the firm's workspace runs it, and the old run (jobs demand) is removed",
    "demand/seat_paused": "the seat runs no demand job since 2026-12-12: the firm's workspace runs it, and the old run (jobs demand) is removed",
    "demand/resume_failed": "the seat runs no demand job since 2026-12-12: the firm's workspace runs it, and the old run (jobs demand) is removed",
    "demand/lane_unproven": "the seat runs no demand job since 2026-12-12: the firm's workspace runs it, and the old run (jobs demand) is removed",
    "demand/wake_paused": "the seat runs no demand job since 2026-12-12: the firm's workspace runs it, and the old run (jobs demand) is removed",
    "demand/wake_lost": "the seat runs no demand job since 2026-12-12: the firm's workspace runs it, and the old run (jobs demand) is removed",
    "demand/broker_down_mid_run": "the seat runs no demand job since 2026-12-12: the firm's workspace runs it, and the old run (jobs demand) is removed",
    "demand/queued_behind_same_lane": "the seat runs no demand job since 2026-12-12: the firm's workspace runs it, and the old run (jobs demand) is removed",
    "drafting/delivered": "the seat runs no drafting job since 2026-12-12: the firm's workspace runs it, and the old run (jobs draft) is removed",
    "drafting/held": "the seat runs no drafting job since 2026-12-12: the firm's workspace runs it, and the old run (jobs draft) is removed",
    "drafting/busy": "the seat runs no drafting job since 2026-12-12: the firm's workspace runs it, and the old run (jobs draft) is removed",
    "drafting/failed": "the seat runs no drafting job since 2026-12-12: the firm's workspace runs it, and the old run (jobs draft) is removed",
    "drafting/no_verdict_usage": "the seat runs no drafting job since 2026-12-12: the firm's workspace runs it, and the old run (jobs draft) is removed",
    "drafting/stopped_by_smd_running": "the seat runs no drafting job since 2026-12-12: the firm's workspace runs it, and the old run (jobs draft) is removed",
    "drafting/machine_stop": "the seat runs no drafting job since 2026-12-12: the firm's workspace runs it, and the old run (jobs draft) is removed",
    "drafting/broker_unreachable": "the seat runs no drafting job since 2026-12-12: the firm's workspace runs it, and the old run (jobs draft) is removed",
    "drafting/resume_failed": "the seat runs no drafting job since 2026-12-12: the firm's workspace runs it, and the old run (jobs draft) is removed",
    "drafting/seat_paused": "the seat runs no drafting job since 2026-12-12: the firm's workspace runs it, and the old run (jobs draft) is removed",
    "drafting/wake_lost": "the seat runs no drafting job since 2026-12-12: the firm's workspace runs it, and the old run (jobs draft) is removed",
    "drafting/wake_paused": "the seat runs no drafting job since 2026-12-12: the firm's workspace runs it, and the old run (jobs draft) is removed",
    "drafting/broker_down_mid_run": "the seat runs no drafting job since 2026-12-12: the firm's workspace runs it, and the old run (jobs draft) is removed",
    "drafting/lane_unproven": "the seat runs no drafting job since 2026-12-12: the firm's workspace runs it, and the old run (jobs draft) is removed",
    "drafting/queued_behind_same_lane": "the seat runs no drafting job since 2026-12-12: the firm's workspace runs it, and the old run (jobs draft) is removed",
    "drafting/settings_missing": "the lane admits no job of its own since 2026-12-14: its seat command (jobs draft) is gone, so lane_proof.runs_on_seat holds every job for the firm's workspace before any firm input is read",
    "demand/settings_missing": "the lane admits no job of its own since 2026-12-14: its seat command (jobs demand) is gone, so lane_proof.runs_on_seat holds every job for the firm's workspace before any firm input is read",
    "records/settings_missing": "the lane admits no job of its own since 2026-12-14: its seat command (jobs records) is gone, so lane_proof.runs_on_seat holds every job for the firm's workspace before any firm input is read",
    "negotiation/failed": "the seat runs no negotiation job since 2026-12-14: the firm's workspace runs the negotiation watch, and the old run (jobs negotiate) is removed",
    "negotiation/delivered": "the seat runs no negotiation job since 2026-12-14: the firm's workspace runs the negotiation watch, and the old run (jobs negotiate) is removed",
    "negotiation/no_verdict_usage": "the seat runs no negotiation job since 2026-12-14: the firm's workspace runs the negotiation watch, and the old run (jobs negotiate) is removed",
    "negotiation/stopped_by_smd_running": "the seat runs no negotiation job since 2026-12-14: the firm's workspace runs the negotiation watch, and the old run (jobs negotiate) is removed",
    "negotiation/machine_stop": "the seat runs no negotiation job since 2026-12-14: the firm's workspace runs the negotiation watch, and the old run (jobs negotiate) is removed",
    "negotiation/broker_unreachable": "the seat runs no negotiation job since 2026-12-14: the firm's workspace runs the negotiation watch, and the old run (jobs negotiate) is removed",
    "negotiation/seat_paused": "the seat runs no negotiation job since 2026-12-14: the firm's workspace runs the negotiation watch, and the old run (jobs negotiate) is removed",
    "negotiation/busy": "the seat runs no negotiation job since 2026-12-14: the firm's workspace runs the negotiation watch, and the old run (jobs negotiate) is removed",
    "negotiation/resume_failed": "the seat runs no negotiation job since 2026-12-14: the firm's workspace runs the negotiation watch, and the old run (jobs negotiate) is removed",
    "negotiation/lane_unproven": "the seat runs no negotiation job since 2026-12-14: the firm's workspace runs the negotiation watch, and the old run (jobs negotiate) is removed",
    "negotiation/wake_paused": "the seat runs no negotiation job since 2026-12-14: the firm's workspace runs the negotiation watch, and the old run (jobs negotiate) is removed",
    "negotiation/broker_down_mid_run": "the seat runs no negotiation job since 2026-12-14: the firm's workspace runs the negotiation watch, and the old run (jobs negotiate) is removed",
    "negotiation/wake_lost": "the seat runs no negotiation job since 2026-12-14: the firm's workspace runs the negotiation watch, and the old run (jobs negotiate) is removed",
    "records/no_verdict_usage": "the seat runs no records job since 2026-12-12: the firm's workspace runs it, and the old run (jobs records) is removed",
    "records/failed": "the seat runs no records job since 2026-12-12: the firm's workspace runs it, and the old run (jobs records) is removed",
    "records/delivered": "the seat runs no records job since 2026-12-12: the firm's workspace runs it, and the old run (jobs records) is removed",
    "records/held": "the seat runs no records job since 2026-12-12: the firm's workspace runs it, and the old run (jobs records) is removed",
    "records/stopped_by_smd_running": "the seat runs no records job since 2026-12-12: the firm's workspace runs it, and the old run (jobs records) is removed",
    "records/broker_unreachable": "the seat runs no records job since 2026-12-12: the firm's workspace runs it, and the old run (jobs records) is removed",
    "records/seat_paused": "the seat runs no records job since 2026-12-12: the firm's workspace runs it, and the old run (jobs records) is removed",
    "records/machine_stop": "the seat runs no records job since 2026-12-12: the firm's workspace runs it, and the old run (jobs records) is removed",
    "records/resume_failed": "the seat runs no records job since 2026-12-12: the firm's workspace runs it, and the old run (jobs records) is removed",
    "records/busy": "the seat runs no records job since 2026-12-12: the firm's workspace runs it, and the old run (jobs records) is removed",
    "records/broker_down_mid_run": "the seat runs no records job since 2026-12-12: the firm's workspace runs it, and the old run (jobs records) is removed",
    "records/lane_unproven": "the seat runs no records job since 2026-12-12: the firm's workspace runs it, and the old run (jobs records) is removed",
    "records/queued_behind_same_lane": "the seat runs no records job since 2026-12-12: the firm's workspace runs it, and the old run (jobs records) is removed",
}

#: Child-env names each lane passes from the daemon's own environment, given
#: a placeholder value so the matrix records which names reach the child.
PASSED_ENV = (
    "JOBS_DATA_DIR",
    "ANTHROPIC_API_KEY",
    "SMOKEBALL_REGION",
    "SMOKEBALL_ENVIRONMENT",
    "SMOKEBALL_CLIENT_ID",
    "SMOKEBALL_CLIENT_SECRET",
    "SMOKEBALL_API_KEY",
    "SMOKEBALL_AUTH_MODE",
    "SMOKEBALL_ACCOUNT_ID",
    "SMOKEBALL_REFRESH_TOKEN_FILE",
    "MEDCHRON_FIRM_CONFIG",
    "JOBS_PRICING_JSON",
    "CUSTOMER_SLUG",
    "RECORDS_VENDOR_API_TOKEN",
    "RECORDS_VENDOR_API_URL",
    "RECORDS_VENDOR_NAME",
    "NOT_PASSED_TO_ANY_CHILD",
)


# ---------------------------------------------------------------------------
# The secret-name registry (masking)
# ---------------------------------------------------------------------------


def _load_path(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def secret_names() -> frozenset[str]:
    """Every name the generated secret registry classifies: the custody rows of
    ``contracts/env-consumption.yaml`` (the source ``_env-arrays.generated.sh``
    is generated from) plus ``bin/lib/secret_custody``'s own tables."""
    custody = _load_path("host_matrix_secret_custody", OPERATOR / "bin" / "lib" / "secret_custody.py")
    names = set(custody.load_contract_custody())
    for attr in dir(custody):
        value = getattr(custody, attr)
        if attr.isupper() and isinstance(value, (dict, frozenset, set)) and all(isinstance(k, str) for k in value):
            names.update(k for k in value if re.fullmatch(r"[A-Z][A-Z0-9_]+", k))
    return frozenset(n for n in names if _classified(custody, n))


def _classified(custody: Any, name: str) -> bool:
    try:
        custody.classify(name)
    except KeyError:
        return False
    return True


# ---------------------------------------------------------------------------
# The broker: real verbs, real ledgers, a real unix socket
# ---------------------------------------------------------------------------


class _Handler(socketserver.StreamRequestHandler):
    """``server.RequestHandler`` without SO_PEERCRED (absent on macOS): the
    peer is the root daemon, uid 0, as on the seat."""

    def handle(self) -> None:
        from workspace_broker.canon import canonical
        from workspace_broker.request_errors import error_response_for

        raw = self.rfile.readline()
        try:
            request = json.loads(raw)
            response = self.server.broker.handle(request, os.getpid(), 0)  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001 - the server's own mapping
            response = error_response_for(exc)
        out = canonical(response) + b"\n"
        self.server.log.append({"request": json.loads(raw), "reply": json.loads(out)})  # type: ignore[attr-defined]
        self.wfile.write(out)


class _Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True


@dataclass
class Seat:
    """One seat in a temp dir: run dir, queues, inputs, broker, gateway."""

    root: Path
    sock_dir: Path
    log: list[dict[str, Any]] = field(default_factory=list)
    posts: list[dict[str, Any]] = field(default_factory=list)
    gate_status: int = 200
    now: dict[str, float] = field(default_factory=lambda: {"t": CLOCK})

    @property
    def run_dir(self) -> Path:
        return self.root / "run"

    @property
    def socket_path(self) -> Path:
        return self.sock_dir / "b.sock"

    @property
    def audit_db(self) -> Path:
        return self.root / "audit" / "audit.db"

    def clock(self) -> float:
        return self.now["t"]


def build_broker(seat: Seat) -> Any:
    """The real broker (``bin/lib/golden_broker.py``), queueing into this seat's run dir."""
    from bin.lib.golden_broker import build_broker as build

    from jobs import job_lanes

    queues = {lane: seat.run_dir / job_lanes.LANE_QUEUE_DIR[lane] for lane in job_lanes.QUEUED_LANES}
    return build(seat.root, seat.audit_db, queues, slug=SLUG, socket_path=seat.socket_path)


def freeze_broker_clock(mp: Any, seat: Seat) -> None:
    """Every broker module's ``datetime.now`` reads the seat clock, so a month
    window, a billing cycle or a staleness test the broker computes is the
    same on every machine and every day (no month is normalised away)."""
    import datetime as _dt

    import workspace_broker.server  # noqa: F401 - imported so every lane module is loaded before the patch

    class SeatClock(_dt.datetime):
        @classmethod
        def now(cls, tz: Any = None) -> Any:
            return _dt.datetime.fromtimestamp(seat.clock(), tz or _dt.timezone.utc)

        @classmethod
        def utcnow(cls) -> Any:
            return _dt.datetime.fromtimestamp(seat.clock(), _dt.timezone.utc).replace(tzinfo=None)

    for name, mod in list(sys.modules.items()):
        if name.startswith("workspace_broker") and mod is not None and getattr(mod, "datetime", None) is _dt.datetime:
            mp.setattr(mod, "datetime", SeatClock)


def seed_random(mp: Any) -> None:
    """The broker's random ids, made a fixed sequence for one cell: the
    attachment spool's handles (``secrets.token_hex``) and a held review row's
    id (``records_contract.review_row``, ``os.urandom``). Nothing random is
    left for a normaliser to hide, so every digest over them is pinned too."""
    import hashlib
    import itertools
    import secrets

    from records_contract import review_row

    counter = itertools.count(1)

    def hex_of(nbytes: int) -> str:
        return hashlib.sha256(f"host-matrix-{next(counter)}".encode()).hexdigest()[: 2 * nbytes]

    class SeededOs:
        def __getattr__(self, name: str) -> Any:
            return getattr(os, name)

        @staticmethod
        def urandom(nbytes: int) -> bytes:
            return bytes.fromhex(hex_of(nbytes))

    mp.setattr(secrets, "token_hex", lambda nbytes=32: hex_of(nbytes))
    mp.setattr(review_row, "os", SeededOs())


@contextlib.contextmanager
def serve(seat: Seat, broker: Any):
    """The broker on its socket, and a gateway that records every wake."""
    srv = _Server(str(seat.socket_path), _Handler)
    srv.broker = broker  # type: ignore[attr-defined]
    srv.log = seat.log  # type: ignore[attr-defined]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    class Gate(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seat.posts.append(
                {
                    "path": self.path,
                    "auth": self.headers.get("Authorization") == f"Bearer {WAKE_SECRET}",
                    "body": json.loads(body),
                }
            )
            self.send_response(seat.gate_status)
            self.end_headers()
            self.wfile.write(b"paused" if seat.gate_status == 503 else b"{}")

        def log_message(self, *a: Any) -> None:
            return None

    gate = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Gate)
    gt = threading.Thread(target=gate.serve_forever, daemon=True)
    gt.start()
    try:
        yield gate.server_address[1]
    finally:
        srv.shutdown()
        srv.server_close()
        gate.shutdown()
        gate.server_close()


def broker_down(seat: Seat) -> Path:
    """Take the socket away (the broker is not running): connect() fails."""
    hidden = seat.sock_dir / "b.sock.down"
    seat.socket_path.replace(hidden)
    return hidden


def broker_up(seat: Seat, hidden: Path) -> None:
    hidden.replace(seat.socket_path)


# ---------------------------------------------------------------------------
# Children: record what the lane launches, then launch the matrix child
# ---------------------------------------------------------------------------


@dataclass
class Launches:
    rows: list[dict[str, Any]] = field(default_factory=list)
    ending: str = "delivered"


#: The Machine-stop cell's drain deadline for a child that armed the checkpoint.
#: With the matrix's usual 0 s deadline the child had one ``child.POLL_SECONDS``
#: wait to find the request and exit 76, and a laptop at load ~160 sometimes
#: missed it: the same code logged a checkpoint one run and a terminate the
#: next. The stub finds the request within 0.05 s of being scheduled, so this
#: only has to outlast a starved scheduler; it stays under the stub's own 30 s
#: run, so a checkpoint that never comes still ends in a terminate the golden
#: shows. (The seat's deadline is ``child.DEFAULT_DRAIN_SECONDS``.)
ARMED_DRAIN_SECONDS = 20.0


def machine_stopping(lane: Any) -> Any:
    """The Machine-stop cell's ``lane.stopping``: true once the child is under
    way (``host_matrix_child`` writes the mark). The mark says whether the run
    armed the checkpoint: an armed one gets :data:`ARMED_DRAIN_SECONDS` to take
    it, an unarmed one (it never will) keeps the 0 s deadline and is terminated
    at the first look, as before."""

    def stopping() -> bool:
        marks = [m.read_text(encoding="utf-8") for m in lane.run_dir.glob("*jobs/*/.host-matrix-running")]
        if not marks:
            return False
        lane.drain_seconds = ARMED_DRAIN_SECONDS if "armed" in marks else 0.0
        return True

    return stopping


def install_child(mp: Any, launches: Launches, seat: Seat) -> None:
    from jobs import child as child_mod
    from jobs.seat_layout import JOBS_BIN

    real = child_mod.run_child

    def run_child(lane: Any, job_id: str, argv: list[str], *, cwd: Path, env: dict[str, str], log: Any,
                  pidfile: Path, preexec: Any) -> tuple[int, str]:  # fmt: skip
        launches.rows.append(
            {
                "lane": lane.LANE,
                "job_id": job_id,
                "argv": list(argv),
                "env": dict(env),
                "cwd": str(cwd),
                "pidfile": str(pidfile),
                "cgroup_preexec": preexec is not None,
            }
        )
        rest = argv[argv.index(JOBS_BIN) + 1 :] if JOBS_BIN in argv else argv
        child_env = {**env, "HOST_MATRIX_ENDING": launches.ending, "PYTHONDONTWRITEBYTECODE": "1",
                     "HOST_MATRIX_SOCKET": str(seat.socket_path)}  # fmt: skip
        for k in ("JOBS_LITIGATION_TEXTCACHE_DIR", "JOBS_SPEC_DIR", "JOBS_TEST"):
            if k in os.environ:
                child_env.setdefault(k, os.environ[k])
        return real(lane, job_id, [sys.executable, str(CHILD), *rest], cwd=cwd, env=child_env, log=log,
                    pidfile=pidfile, preexec=preexec)  # fmt: skip

    for mod in _lane_modules():
        if hasattr(mod, "run_child"):
            mp.setattr(mod, "run_child", run_child)
    mp.setattr(child_mod, "run_child", run_child)


def _lane_modules() -> list[Any]:
    from jobs import (
        demand_lane,
        drafting_lane,
        library_setup_lane,
        litigation_lane,
        negotiation_lane,
        records_lane,
    )
    from jobs.medchron import lane as medchron_lane

    return [
        medchron_lane,
        demand_lane,
        drafting_lane,
        library_setup_lane,
        litigation_lane,
        negotiation_lane,
        records_lane,
    ]


__all__ = [
    "CHILD",
    "CLOCK",
    "ENDINGS",
    "GOLDENS",
    "LANES",
    "NOT_APPLICABLE",
    "OPERATOR",
    "Launches",
    "Seat",
    "broker_down",
    "broker_up",
    "build_broker",
    "freeze_broker_clock",
    "seed_random",
    "diffs",
    "install_child",
    "load_allowed",
    "reviewed",
    "secret_names",
    "serve",
    "unexplained",
]
