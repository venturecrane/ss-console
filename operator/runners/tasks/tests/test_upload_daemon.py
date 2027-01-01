"""The on-Machine daemon (queue, one at a time, quarantine, pause-once,
resume, wipe, heartbeat), and the read-back's vendor file names."""

from __future__ import annotations

import json
import os
import stat
import sqlite3
from pathlib import Path

import pytest

from tasks import daemon as daemon_mod, resume as resume_mod, wake_grace
from tasks.proof import readback
from tasks.daemon import BrokerError, memory_cap_mode, sticky_level
from scripted_work_kind import ScriptedChronologyWorkKind as MedchronWorkKind
from jobs_testkit import FIRM_CONFIG


# ---- the read-back's vendor file names ---------------------------------------------


def test_the_read_back_matches_a_vendor_row_whose_name_carries_no_extension():
    """ss#2914. The vendor returns `name` without the extension and `ext` with
    its leading dot, so a read-back keyed on the bare name can never match a
    manifest filename -- it held a real 13-file delivery whose every file was
    already on the matter.

    Both axes are pinned here because the obvious fix breaks the second: 6 of
    356 rows on that live matter ALREADY ended with their own extension, and
    appending unconditionally moves the false negative rather than removing it.
    """
    assert readback.vendor_name({"name": "Chronology 09-24-26", "ext": ".docx"}) == "Chronology 09-24-26.docx"
    # already suffixed (6 of 356 live rows): must not become `.pdf.pdf`
    assert readback.vendor_name({"name": "Signed Agreement.pdf", "ext": ".pdf"}) == "Signed Agreement.pdf"
    # case-insensitively suffixed, and a row the vendor gave no extension at all
    assert readback.vendor_name({"name": "Scan.PDF", "ext": ".pdf"}) == "Scan.PDF"
    assert readback.vendor_name({"name": "no-extension", "ext": ""}) == "no-extension"
    assert readback.vendor_name({"name": "no-extension", "ext": None}) == "no-extension"


# ---- daemon -------------------------------------------------------------------


class FakeBroker:
    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}
        self.records: list[tuple[str, str, dict]] = []
        self.down = False
        # The month's state the daemon re-reads before every run. `month` is a
        # dict the test can mutate between ticks, which is how "fresh, not the
        # envelope's stale copy" is made observable.
        self.month = {
            "month": "2026-09",
            "allowance": 40,
            "used": 0,
            "remaining": 40,
            "authored": True,
            "unit": "pages",
            "pages_used": 0,
            "pages_remaining": 40,
            "documents_used": 0,
            "cents_used": 0,
        }
        self.allowance_calls: list[str | None] = []
        self.proof_requests: list[dict] = []

    def status(self, task_id):
        if self.down:
            raise BrokerError("down")
        return self.rows.get(task_id)

    def allowance(self, exclude_task_id=None):
        self.allowance_calls.append(exclude_task_id)
        if self.down:
            raise BrokerError("down")
        return dict(self.month)

    def record(self, task_id, state, fields):
        if self.down:
            raise BrokerError("down")
        self.records.append((task_id, state, fields))
        self.rows.setdefault(task_id, {})["state"] = state
        return {"ok": True}

    def _request(self, req):
        """The daemon's proven-delivery verbs (proof/watch.py) and the dead-hold
        sweep's task list (retention.close_dead_holds) ride the raw client."""
        assert req["action"].startswith("delivery_") or req["action"] == "medchron_task_list", req
        self.proof_requests.append(req)
        if req["action"] == "medchron_task_list":
            return {"ok": True, "jobs": [{"id": k, **v} for k, v in self.rows.items()]}
        return {"ok": True, "replies": []}


def _fake_runner(tmp_path: Path, script: str) -> list[str]:
    p = tmp_path / "fake-medchron.py"
    p.write_text(script)
    return [os.environ.get("PYTHON", "python3"), str(p)]


OK_RUNNER = """
import json, sys, pathlib
jd = pathlib.Path(sys.argv[1])
assert jd.joinpath('job.yaml').is_file()
marker = jd / 'ran'
n = int(marker.read_text()) + 1 if marker.exists() else 1
marker.write_text(str(n))
if n == 1 and (jd / 'crash-once').exists():
    sys.exit(137)
print(json.dumps([{"unit": "alpha", "outcome": "delivered", "reason": None, "stage": None, "dollars": 12.34,
                   "pages": 300, "documents": 40, "folder_id": "folder-9",
                   "files": [{"name": "A.docx", "sha256": "ab", "bytes": 10, "confirmed": True}],
                   "proof": {"readback": "confirmed", "files": [{"name": "x.docx", "file_id": "f1", "size": 10, "sha256": "a" * 64}], "review": "passed", "review_cents": 0}}]))
"""


# Captured VERBATIM from the broker's own MedchronLedger.submit() (2026-09-09,
# `validate_envelope(...)` then `submit(env, remaining=40)`, job_id and
# submitted_at edited to fixed values). This is the W1/W2 wire: if either side
# renames a key, the round-trip test below goes red rather than a seat
# discovering it.
BROKER_SUBMIT_ENVELOPE = {
    "allowance_remaining_documents": 40,
    "allowance_remaining_pages": 40,
    "cap_usd": 25.0,
    "incident": {"date": "2026-01-15", "source": "administrator_request"},
    "task_id": "01Q",
    "matter": {"id": "m-1", "number": "2026-PI-102", "title": "Example v. Example"},
    "requested_by": "admin@example.test",
    "submitted_at": "2026-09-09T17:11:01.062Z",
    "units": [
        {
            "client_name": "Alpha Example",
            "dob": "01/02/1980",
            "name_token": "Example",
            "surname": "Example",
            "unit": "alpha",
        }
    ],
}


def _envelope(task_id: str) -> dict:
    return {
        "task_id": task_id,
        "matter": {"id": "m-1", "number": "2026-PI-102", "title": ""},
        "units": [
            {
                "unit": "alpha",
                "client_name": "Alpha Example",
                "name_token": "Example",
                "surname": "Example",
                "dob": "01/02/1980",
            }
        ],
        "incident": {"date": "2026-01-15", "source": "administrator_request"},
        "allowance_remaining_documents": 100,
        "cap_usd": 25,
    }


def _firm_yaml(tmp_path: Path) -> Path:
    """The daemon refuses to start a task while the firm config does not
    validate, so every daemon test needs one on disk."""
    import yaml as _yaml

    p = tmp_path / "firm.yaml"
    if not p.is_file():
        p.write_text(_yaml.safe_dump(FIRM_CONFIG, sort_keys=False), encoding="utf-8")
    return p


def _daemon(tmp_path: Path, script: str = OK_RUNNER, **kw) -> tuple[MedchronWorkKind, FakeBroker]:
    run_dir = tmp_path / "run"
    (run_dir / "queue").mkdir(parents=True, exist_ok=True)
    broker = FakeBroker()
    now = {"t": 1_000_000.0}
    kw.setdefault("firm_config", str(_firm_yaml(tmp_path)))
    d = MedchronWorkKind(
        run_dir=run_dir,
        broker=broker,
        runner_cmd=_fake_runner(tmp_path, script),
        customer_slug="example",
        sticky_db=str(tmp_path / "sticky.db"),
        cgroup_root=tmp_path / "cgroup",
        child_uid=None,
        clock=lambda: now["t"],
        **kw,
    )
    d._now = now  # type: ignore[attr-defined]
    return d, broker


def _submit(d: MedchronWorkKind, broker: FakeBroker, task_id: str) -> None:
    broker.rows[task_id] = {"state": "submitted"}
    (d.queue / f"{task_id}.json").write_text(json.dumps(_envelope(task_id)))


def test_daemon_quarantines_an_envelope_without_a_ledger_row(tmp_path):
    d, broker = _daemon(tmp_path)
    (d.queue / "01Z.json").write_text(json.dumps(_envelope("01Z")))
    assert d.tick() is None
    assert (d.queue / "quarantine" / "01Z.json").exists() and not broker.records


def test_daemon_holds_once_at_hard_stop_and_releases(tmp_path):
    d, broker = _daemon(tmp_path)
    conn = sqlite3.connect(d.sticky_db)
    conn.execute("CREATE TABLE sticky_stop_state (customer TEXT, persona TEXT, level TEXT, updated_at TEXT)")
    conn.execute("INSERT INTO sticky_stop_state VALUES ('example', '_machine', 'HARD_STOP', 'now')")
    conn.commit()
    _submit(d, broker, "01A")
    assert d.tick() == "paused" and d.tick() == "paused"
    assert [(j, s) for j, s, _ in broker.records] == [("01A", "held")]  # once
    conn.execute("UPDATE sticky_stop_state SET level='OK'")
    conn.commit()
    conn.close()
    assert d.tick() == "delivered"
    assert [s for _, s, _ in broker.records] == ["held", "running", "delivered"]


def test_sticky_level_reads_the_worst_row_and_fails_toward_unknown(tmp_path):
    assert sticky_level(str(tmp_path / "none.db")) is None
    p = tmp_path / "s.db"
    conn = sqlite3.connect(p)
    conn.execute("CREATE TABLE sticky_stop_state (customer TEXT, persona TEXT, level TEXT)")
    conn.executemany("INSERT INTO sticky_stop_state VALUES (?,?,?)", [("x", "a", "OK"), ("x", "b", "SOFT_STOP")])
    conn.commit()
    conn.close()
    assert sticky_level(str(p)) == "SOFT_STOP"
    p.write_bytes(b"not a database")
    assert sticky_level(str(p)) == "unknown"


def test_daemon_resumes_a_task_after_a_crash(tmp_path):
    d, broker = _daemon(tmp_path)
    _submit(d, broker, "01A")
    jd = d.tasks / "01A"
    jd.mkdir(parents=True)
    (jd / "crash-once").write_text("")
    assert d.tick() == "failed"  # exit 137, no verdict
    assert broker.records[-1][1] == "failed" and "exited 137" in broker.records[-1][2]["reason"]
    # A kill mid-run leaves no terminal record at all: the daemon restarts and finds the claimed task.
    d2, broker2 = _daemon(tmp_path)
    broker2.rows["01A"] = {"state": "running"}
    d2._write_state("01A", claimed=True, state="running", attempts=1)
    assert d2.tick() == "delivered"
    assert d2._daemon_state("01A")["attempts"] == 2


def _wake_sent(d: MedchronWorkKind, task_id: str) -> None:
    """The task's DELIVER wake went out (the next tick sends it, minutes after
    the task ends): a workdir whose wake is still owed is never wiped."""
    st = d._daemon_state(task_id)
    if st.get("wake"):
        d._write_state(task_id, wake={**st["wake"], "pending": False})


def test_daemon_wipes_terminal_tasks_after_the_hold_and_never_live_ones(tmp_path):
    d, broker = _daemon(tmp_path, wipe_hours=72)
    _submit(d, broker, "01A")
    d.tick()
    _wake_sent(d, "01A")
    assert (d.tasks / "01A").exists()
    d._now["t"] += 71 * 3600
    assert d.wipe_expired() == [] and (d.tasks / "01A").exists()
    d._now["t"] += 2 * 3600
    assert d.wipe_expired() == ["01A"] and not (d.tasks / "01A").exists()
    _submit(d, broker, "01B")
    d.claim_next()
    d._now["t"] += 1000 * 3600
    assert d.wipe_expired() == [] and (d.tasks / "01B").exists()


# ---- retention: a task that stopped and waited is not kept forever (ss#2912) ----


def _parked(d: MedchronWorkKind, broker: FakeBroker, task_id: str, state: str = "held") -> None:
    """A task that ran, stopped, and is waiting for a person: `finished_at` is
    stamped (it always was) but the state is not terminal."""
    _submit(d, broker, task_id)
    d.tick()
    _wake_sent(d, task_id)
    d._write_state(task_id, state=state, finished_at=d.clock())


def test_a_parked_task_is_wiped_after_its_own_longer_window(tmp_path):
    """The live defect. `wipe_expired` tested `state in TERMINAL`, and `held`
    is deliberately not terminal, so a parked workdir was kept forever. Found
    2026-09-24 on the firm's seat: four task dirs 15 to 24 days old holding
    1.77 GB of a matter's documents and the text extracted from them.

    Falsifier: the first two assertions. If the window did not apply, the task
    would still be there at 30 days; if it applied at the TERMINAL window, it
    would be gone at 4 days and the second assertion fires.
    """
    d, broker = _daemon(tmp_path, wipe_hours=72, held_wipe_hours=24 * 7)
    _parked(d, broker, "01A")
    assert (d.tasks / "01A").exists()
    d._now["t"] += 4 * 24 * 3600
    assert d.wipe_expired() == [] and (d.tasks / "01A").exists(), "a hold gets longer than the terminal window"
    d._now["t"] += 4 * 24 * 3600
    assert d.wipe_expired() == ["01A"] and not (d.tasks / "01A").exists()


def test_wiping_a_held_chronology_closes_its_ledger_row_and_pages_once(tmp_path):
    """A hold on a client seat: its workdir was wiped, its row stayed `held`
    for three weeks until SMD closed it by hand. The wipe now closes the row
    with a reason that says it expired unattended, and pages SMD once under the
    hold's own code. Falsifier: a row the broker no longer has held (a delivery
    closed it) is neither re-recorded nor paged."""
    d, broker = _daemon(tmp_path, wipe_hours=72, held_wipe_hours=24 * 7)
    _parked(d, broker, "01A")
    _parked(d, broker, "01B")
    broker.rows["01A"].update(state="held", reason="upload: held")
    broker.rows["01B"]["state"] = "failed"
    broker.records.clear()
    broker.proof_requests.clear()
    d._now["t"] += 8 * 24 * 3600
    assert sorted(d.wipe_expired()) == ["01A", "01B"]
    assert broker.rows["01A"]["state"] == "failed"
    assert [(j, s) for j, s, _ in broker.records] == [("01A", "failed")]
    reason = broker.records[0][2]["reason"]
    assert reason.startswith("expired: held past the retention window") and reason.endswith("(held: upload: held)")
    pages = [r for r in broker.proof_requests if r["action"] == "delivery_proof_alert"]
    assert [(r["task_id"], r["code"]) for r in pages] == [("01A", "upload_held")]


def test_a_hold_wiped_before_its_row_could_close_is_closed_by_the_sweep(tmp_path):
    """The rows already dead on a seat: held, no workdir, no queue entry, held
    longer than the parked window. One sweep closes each once. Falsifiers: a
    recent hold, a hold whose workdir is still there and a delivered row are
    left alone, and a second tick inside the hour lists nothing."""
    d, broker = _daemon(tmp_path, wipe_hours=72, held_wipe_hours=24 * 7)
    d._now["t"] = 1_790_000_000.0  # 2026-09, between the two dates below
    d.tasks.mkdir(parents=True, exist_ok=True)
    (d.tasks / "01LIVE").mkdir()
    old, recent = "2000-01-01T00:00:00.000Z", "2999-01-01T00:00:00.000Z"
    broker.rows.update(
        {
            "01DEAD": {"state": "held", "reason": "gate: x", "updated_at": old},
            "01NEW": {"state": "held", "reason": "gate: x", "updated_at": recent},
            "01LIVE": {"state": "held", "reason": "gate: x", "updated_at": old},
            "01DONE": {"state": "delivered", "reason": None, "updated_at": old},
        }
    )
    d.wipe_expired()
    d.wipe_expired()
    assert [(j, s) for j, s, _ in broker.records] == [("01DEAD", "failed")]
    assert [r["action"] for r in broker.proof_requests].count("medchron_task_list") == 1
    pages = [r for r in broker.proof_requests if r["action"] == "delivery_proof_alert"]
    assert [(r["task_id"], r["code"]) for r in pages] == [("01DEAD", "gate_held")]


def test_wiping_a_parked_task_takes_its_queue_entry_too(tmp_path):
    """A hard-stopped seat records a task `held` and leaves it QUEUED on purpose.
    Removing the workdir alone would hand the daemon a task it can claim and
    cannot run."""
    d, broker = _daemon(tmp_path, held_wipe_hours=24)
    _parked(d, broker, "01A")
    (d.queue / "01A.json").write_text(json.dumps(_envelope("01A")))
    d._now["t"] += 2 * 24 * 3600
    assert d.wipe_expired() == ["01A"]
    assert not (d.queue / "01A.json").exists()
    assert d._queued() == []


def test_a_pending_wake_keeps_its_workdir_for_the_grace_then_pages_and_is_wiped(tmp_path):
    """A delivered task whose one message is still pending at its 72-hour wipe is
    kept for ``WAKE_WIPE_GRACE_HOURS`` (a gateway restarting), never longer: past
    the grace SMD is paged ``wake_lost`` once and the workdir is wiped on
    schedule, because it holds a firm's records (the lifecycle matrix and its
    review, 2026-11-17). Falsifiers: inside the grace nothing is paged or wiped;
    a task with its wake sent is wiped at its window, not at the grace."""
    from tasks import retention

    d, broker = _daemon(tmp_path, wipe_hours=72)
    _submit(d, broker, "01A")
    d.tick()
    assert (d._daemon_state("01A").get("wake") or {}).get("pending")
    d._now["t"] += 73 * 3600
    assert d.wipe_expired() == [] and (d.tasks / "01A").exists()
    assert [r for r in broker.proof_requests if r.get("code") == "wake_lost"] == []
    d._now["t"] += retention.WAKE_WIPE_GRACE_HOURS * 3600
    assert d.wipe_expired() == ["01A"] and not (d.tasks / "01A").exists()
    pages = [r for r in broker.proof_requests if r.get("code") == "wake_lost"]
    assert [(r["task_id"], r["code"]) for r in pages] == [("01A", "wake_lost")]
    d2, broker2 = _daemon(tmp_path / "two", wipe_hours=72)
    _submit(d2, broker2, "01B")
    d2.tick()
    _wake_sent(d2, "01B")
    d2._now["t"] += 73 * 3600
    assert d2.wipe_expired() == ["01B"]


def test_a_terminal_task_keeps_the_short_window(tmp_path):
    """The parked window must not loosen the one that already worked."""
    d, broker = _daemon(tmp_path, wipe_hours=72, held_wipe_hours=24 * 7)
    _submit(d, broker, "01A")
    d.tick()
    _wake_sent(d, "01A")
    assert d._daemon_state("01A")["state"] == "delivered"
    d._now["t"] += 71 * 3600
    assert d.wipe_expired() == []
    d._now["t"] += 2 * 3600
    assert d.wipe_expired() == ["01A"]


def test_a_live_task_is_never_wiped_however_old(tmp_path):
    """`running` is neither terminal nor parked: no window applies at all."""
    d, broker = _daemon(tmp_path, wipe_hours=72, held_wipe_hours=24)
    _submit(d, broker, "01B")
    d.claim_next()
    d._now["t"] += 1000 * 24 * 3600
    assert d.wipe_expired() == [] and (d.tasks / "01B").exists()


def _fail_task(d: MedchronWorkKind, broker: FakeBroker, task_id: str = "01A") -> None:
    """Run a task to a recorded failure, the state a resume acts on."""
    _submit(d, broker, task_id)
    d.tick()
    d._report(task_id, 4, "")  # no verdict -> failed, and finished_at is stamped
    assert d._daemon_state(task_id)["state"] == "failed"


def test_a_failed_task_is_not_picked_up_without_a_resume_request(tmp_path):
    """The falsifier for every test below: if the daemon ran a failed task on its
    own, none of them would be measuring the resume."""
    d, broker = _daemon(tmp_path)
    _fail_task(d, broker)
    before = list(broker.records)
    assert d.tick() is None
    assert broker.records == before and d._daemon_state("01A")["state"] == "failed"


def test_a_resume_marker_re_queues_the_task_and_the_daemon_runs_it(tmp_path):
    d, broker = _daemon(tmp_path)
    _fail_task(d, broker)
    (d.queue / ".resume-01A.json").write_text(json.dumps({"task_id": "01A", "reason": "merge fixed", "redo": []}))
    assert d.tick() == "delivered"
    # The tail is the whole claim: a FAILED row moved to running and then
    # delivered, which `_ALLOWED_NEXT` refused outright before ss#2903.
    assert [s for _, s, _ in broker.records][-3:] == ["failed", "running", "delivered"]
    assert not (d.queue / ".resume-01A.json").exists()  # consumed
    assert d._daemon_state("01A")["resumes"] == 1


def test_a_task_held_at_the_audit_gate_stays_parked_until_a_resume_then_runs(tmp_path):
    """2026-10-07: the broker now accepts a resume for a task held at the final
    audit gate. The daemon half: the hold parks (no re-run every tick), and the
    marker re-queues it exactly as it does a failed task, so the driver re-enters
    at the audit stage, which state.json records as `held`, not `done`."""
    d, broker = _daemon(tmp_path)
    _submit(d, broker, "01A")
    d.tick()
    held = [
        {
            "unit": "alpha",
            "outcome": "held",
            "stage": "audit",
            "dollars": 3.0,
            "pages": 10,
            "documents": 1,
            "reason": "audit coverage: a live claim is not finally SUPPORTED; last output: GATE FAIL",
        }
    ]
    assert d._report("01A", 3, json.dumps(held)) == "held"
    before = list(broker.records)
    assert d.tick() is None and broker.records == before, "an audit-gate hold must park, not re-run every tick"
    (d.queue / ".resume-01A.json").write_text(json.dumps({"task_id": "01A", "reason": "loop fixed", "redo": []}))
    assert d.tick() == "delivered"
    assert [s for _, s, _ in broker.records][-3:] == ["held", "running", "delivered"]
    assert d._daemon_state("01A")["resumes"] == 1


def test_a_resume_marker_is_never_mistaken_for_an_envelope(tmp_path):
    """`_queued` skips dotfiles, so a marker must not be claimed as a task."""
    d, _broker = _daemon(tmp_path)
    (d.queue / ".resume-01Z.json").write_text(json.dumps({"task_id": "01Z", "reason": "x", "redo": []}))
    assert d._queued() == []
    # 01Z has no task dir, so the marker is refused and cleared rather than left
    # to be retried forever.
    assert resume_mod.take_requests(d) == []
    assert not (d.queue / ".resume-01Z.json").exists()


def test_a_resume_clears_finished_at_before_the_wipe_can_delete_the_work(tmp_path):
    """The money bug. `tick` wipes BEFORE it claims, and the marker leaves
    daemon.json otherwise untouched, so a task that crossed the window between
    the request and the claim would lose its `data/` and silently restart from
    stage 1 at full price -- looking exactly like a successful resume."""
    d, broker = _daemon(tmp_path, wipe_hours=72)
    _fail_task(d, broker)
    d._now["t"] += 100 * 3600  # well past the wipe window
    (d.queue / ".resume-01A.json").write_text(json.dumps({"task_id": "01A", "reason": "fixed", "redo": []}))
    assert d.tick() == "delivered"
    assert (d.tasks / "01A").exists(), "the resumed job's workdir was wiped out from under it"


def test_a_resume_drops_the_stale_failure_wake(tmp_path):
    """`_report` left a wake describing the FAILURE. Dispatching it against a
    task that is running again is the duplicate deliver turn the daemon calls
    worse than a lost one."""
    d, broker = _daemon(tmp_path)
    _fail_task(d, broker)
    assert (d._daemon_state("01A").get("wake") or {}).get("pending") is True
    resume_mod.take_requests(d)  # no marker yet: the wake must survive
    assert (d._daemon_state("01A").get("wake") or {}).get("pending") is True
    (d.queue / ".resume-01A.json").write_text(json.dumps({"task_id": "01A", "reason": "fixed", "redo": []}))
    assert resume_mod.take_requests(d) == ["01A"]
    assert not (d._daemon_state("01A").get("wake") or {}).get("pending")


def test_a_resume_passes_redo_to_the_runner_and_consumes_it(tmp_path):
    """Without --redo the driver skips every `done` stage, including the one the
    fix changed: `is_done` is `status == "done"` and `input_sha` is never
    compared."""
    script = """
import json, pathlib, sys
pathlib.Path(sys.argv[1], 'argv.json').write_text(json.dumps(sys.argv[1:]))
print(json.dumps([{"unit": "alpha", "outcome": "delivered", "reason": None, "stage": None, "dollars": 1.0,
                   "pages": 1, "documents": 1, "folder_id": "f", "files": [], "proof": {"readback": "confirmed", "files": [{"name": "x.docx", "file_id": "f1", "size": 10, "sha256": "a" * 64}], "review": "passed", "review_cents": 0}}]))
"""
    d, broker = _daemon(tmp_path, script=script)
    _fail_task(d, broker)
    marker = {"task_id": "01A", "reason": "condense fixed", "redo": ["condense", "audit"]}
    (d.queue / ".resume-01A.json").write_text(json.dumps(marker))
    assert d.tick() == "delivered"
    argv = json.loads((d.tasks / "01A" / "argv.json").read_text())
    assert "--redo" in argv and "condense,audit" in argv
    # One request buys ONE attempt: a task that fails again parks again.
    assert d._daemon_state("01A")["resume_redo"] == []


# ---- the verdict is a file, not a line on stdout (ss#2906) ----
# "the runner exited N without a verdict" is the largest single failure class in
# this seat's ledger: 4 of the 15 real attempts across three matters. Each one
# had to be cleared by hand, because `failed` is terminal.

_DELIVERED = (
    '[{"unit": "alpha", "outcome": "delivered", "reason": null, "stage": null, '
    '"dollars": 5.0, "pages": 7, "documents": 2, "folder_id": "f", "files": [], '
    '"proof": {"readback": "confirmed", "rows": 1, "review": "passed", "review_cents": 0}}]'
)

BANNER_RUNNER = f"""
import pathlib, sys
jd = pathlib.Path(sys.argv[1])
payload = {_DELIVERED!r}
(jd / 'verdict.json').write_text(payload)
print("MuPDF error: cannot find builtin ICC profile")   # a library, not us
print(payload)
"""

_FIRST_FAILURE = (
    '[{"unit": "alpha", "outcome": "failed", "reason": "FIRST ATTEMPT REASON", '
    '"stage": "merge", "dollars": 1.0, "pages": 1, "documents": 1}]'
)

VERDICT_THEN_DIE = f"""
import pathlib, sys
jd = pathlib.Path(sys.argv[1])
marker = jd / 'ran'
n = int(marker.read_text()) + 1 if marker.exists() else 1
marker.write_text(str(n))
if n == 1:
    (jd / 'verdict.json').write_text({_FIRST_FAILURE!r})
    sys.exit(1)
sys.exit(9)                                             # killed: no stdout, no file
"""


def test_a_library_banner_on_stdout_no_longer_costs_the_run_its_verdict(tmp_path):
    """Routing the driver's own progress to stderr fixed the lines we emit. It
    could not fix a line emitted by something we import, and one of those turned
    a handled outcome into a terminal `failed`."""
    d, broker = _daemon(tmp_path, script=BANNER_RUNNER)
    _submit(d, broker, "01A")
    assert d.tick() == "delivered"
    state, fields = broker.records[-1][1], broker.records[-1][2]
    assert state == "delivered" and "without a verdict" not in str(fields.get("reason"))
    # The falsifier: the same stdout, parsed the old way, is not JSON at all.
    with pytest.raises(ValueError):
        json.loads("MuPDF error: cannot find builtin ICC profile\n" + _DELIVERED)


def test_a_stale_verdict_is_never_read_as_this_attempts_outcome(tmp_path):
    """Since ss#2903 a failed task resumes IN PLACE, so the file the first
    attempt wrote is sitting in the task dir when the second one starts. A second
    attempt that dies without writing must report ITS death, not repeat the
    first attempt's verdict."""
    d, broker = _daemon(tmp_path, script=VERDICT_THEN_DIE)
    _submit(d, broker, "01A")
    assert d.tick() == "failed"
    assert "FIRST ATTEMPT REASON" in broker.records[-1][2]["reason"]
    assert (d.tasks / "01A" / "verdict.json").is_file()  # the stale file is really there
    (d.queue / ".resume-01A.json").write_text(json.dumps({"task_id": "01A", "reason": "retry", "redo": []}))
    assert d.tick() == "failed"
    reason = broker.records[-1][2]["reason"]
    assert "exited 9 without a verdict" in reason
    assert "FIRST ATTEMPT REASON" not in reason


def test_a_runner_that_writes_no_file_still_reports_through_stdout(tmp_path):
    """The fallback is not decoration: every seat runs a runner and a daemon that
    are deployed separately, so an older runner must keep working."""
    d, broker = _daemon(tmp_path)  # OK_RUNNER prints its verdict and writes no file
    _submit(d, broker, "01A")
    assert d.tick() == "delivered"
    assert not (d.tasks / "01A" / "verdict.json").exists()


def test_daemon_defers_when_the_broker_is_down_and_child_env_is_allow_listed(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "never")
    script = """
import json, os, sys
assert os.environ.get("ANTHROPIC_API_KEY") == "sk-test"
assert "R2_SECRET_ACCESS_KEY" not in os.environ
print(json.dumps([{"unit": "alpha", "outcome": "refused", "reason": "cap", "dollars": 0.0, "pages": 5,
                   "documents": 3}]))
"""
    d, broker = _daemon(tmp_path, script)
    _submit(d, broker, "01A")
    broker.down = True
    assert d.tick() is None and not broker.records  # cannot even claim
    broker.down = False
    assert d.tick() == "held"
    assert broker.records[-1][1] == "held" and broker.records[-1][2]["reason"] == "refused: cap"
    # A runner-held task is PARKED, not retried (live-caught 2026-08-31: a
    # cap-refused task re-ran every tick, one RUNNING/HELD audit pair per
    # cycle). Only the sticky-stop pause hold resumes by itself.
    before = len(broker.records)
    assert d.tick() is None and d.tick() is None
    assert len(broker.records) == before


def test_memory_cap_mode_detects_v2_v1_and_none(tmp_path):
    assert memory_cap_mode(tmp_path) == "none"
    # The Fly hybrid layout: no root cgroup.controllers, memory on the v1 mount.
    (tmp_path / "memory").mkdir()
    (tmp_path / "memory" / "cgroup.procs").write_text("")
    assert memory_cap_mode(tmp_path) == "cgroup1"
    (tmp_path / "cgroup.controllers").write_text("cpuset cpu io memory pids\n")
    assert memory_cap_mode(tmp_path) == "cgroup2"


def test_cgroup1_preexec_writes_the_v1_limit(tmp_path):
    d, broker = _daemon(tmp_path)
    (d.cgroup_root / "memory").mkdir(parents=True)
    (d.cgroup_root / "memory" / "cgroup.procs").write_text("")
    assert d._cgroup_preexec() is not None
    assert (d.cgroup_root / "memory" / "medchron" / "memory.limit_in_bytes").read_text() == str(d.memory_max)
    _submit(d, broker, "01A")
    d.tick()
    assert json.loads((d.run_dir / "heartbeat.json").read_text())["memory_cap"] == "cgroup1"


def test_daemon_heartbeat_is_world_readable(tmp_path):
    d, _ = _daemon(tmp_path)
    d.heartbeat(running=None)
    assert stat.S_IMODE((d.run_dir / "heartbeat.json").stat().st_mode) == 0o644


# ---- the deliver wake (ss#2616) -----------------------------------------------


class _FakeGate:
    """A local HTTP gate the daemon POSTs its wake to."""

    def __init__(self, status=202, body=b'{"accepted": true}'):
        import http.server
        import threading

        self.requests: list[dict] = []
        self.status, self.body = status, body
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.requests.append(
                    {"path": self.path, "auth": self.headers.get("Authorization"), "body": json.loads(raw)}
                )
                self.send_response(outer.status)
                self.send_header("Content-Length", str(len(outer.body)))
                self.end_headers()
                self.wfile.write(outer.body)

            def log_message(self, *a):
                pass

        self._srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self._srv.server_address[1]}"
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()

    def close(self):
        self._srv.shutdown()


def _wake_daemon(tmp_path, gate_url, script=OK_RUNNER):
    d, broker = _daemon(tmp_path, script)
    d.wake_secret = "shh-wake"
    d.gate_url = gate_url
    return d, broker


def test_wake_failures_retry_then_write_the_loud_loss(tmp_path):
    gate = _FakeGate(status=404, body=b'{"error": "unknown route"}')
    d, broker = _wake_daemon(tmp_path, gate.url)
    _submit(d, broker, "01A")
    d.tick()
    for _ in range(6):
        d.tick()
    gate.close()
    wake = d._daemon_state("01A")["wake"]
    assert wake["pending"] is False and wake["outcome"].startswith("failed")
    assert d.wakes_failed == 1
    # The loss is an audit artifact: a same-state record carrying wake metadata.
    assert broker.records[-1][1] == "delivered" and broker.records[-1][2]["wake"]["wake_failed"] is True


def test_a_paused_seat_never_consumes_wake_attempts(tmp_path):
    gate = _FakeGate(status=503, body=b'{"error": "operator paused"}')
    d, broker = _wake_daemon(tmp_path, gate.url)
    _submit(d, broker, "01A")
    d.tick()
    for _ in range(8):
        d.tick()
    gate.close()
    wake = d._daemon_state("01A")["wake"]
    assert wake["pending"] is True and int(wake.get("attempts", 0)) == 0


# ---- a gateway that is not up yet (2026-10-15) ----------------------------------
# A wake pending across a deploy met a gateway that was gone, or still starting
# (about four minutes at 1 GB), and spent its five attempts in under two
# minutes: proof:wake_lost, a page for our own deploy.
def _clocked(d):
    now = [1_000_000.0]
    d.clock = lambda: now[0]
    return now


def test_an_unreachable_gateway_spends_no_attempt_inside_the_grace(tmp_path):
    d, broker = _wake_daemon(tmp_path, "http://127.0.0.1:1")  # nothing listens
    now = _clocked(d)
    _submit(d, broker, "01A")
    d.tick()
    for _ in range(8):
        now[0] += 60
        d.tick()
    wake = d._daemon_state("01A")["wake"]
    assert wake["pending"] is True and int(wake.get("attempts", 0)) == 0 and d.wakes_failed == 0


def test_past_the_grace_an_unreachable_gateway_is_still_a_loud_loss(tmp_path):
    d, broker = _wake_daemon(tmp_path, "http://127.0.0.1:1")
    now = _clocked(d)
    _submit(d, broker, "01A")
    d.tick()
    d.tick()  # the first refusal starts this process's grace
    now[0] += wake_grace.WAKE_UNREACHABLE_GRACE_SECONDS + 1
    for _ in range(daemon_mod.WAKE_MAX_ATTEMPTS + 1):
        d.tick()
    wake = d._daemon_state("01A")["wake"]
    assert wake["pending"] is False and wake["outcome"].startswith("failed: unreachable") and d.wakes_failed == 1


def test_the_grace_is_this_processs_own_never_carried_across_a_boot(tmp_path):
    """FALSIFIER: a grace stamped on the volume would be spent by the downtime
    and the first refusals of the next boot would page. A new daemon starts
    its own grace."""
    d, broker = _wake_daemon(tmp_path, "http://127.0.0.1:1")
    now = _clocked(d)
    _submit(d, broker, "01A")
    d.tick()
    d.tick()
    assert "unreachable" not in json.dumps(d._daemon_state("01A"))
    now[0] += 3600  # the Machine was down an hour
    d2 = MedchronWorkKind(run_dir=d.run_dir, broker=broker, runner_cmd=d.runner_cmd, customer_slug=d.customer_slug)
    d2.wake_secret, d2.gate_url, d2.clock = d.wake_secret, d.gate_url, d.clock
    for _ in range(3):
        now[0] += 60
        d2.tick()
    wake = d2._daemon_state("01A")["wake"]
    assert wake["pending"] is True and int(wake.get("attempts", 0)) == 0


def test_a_gateway_that_answers_clears_the_grace(tmp_path):
    gate = _FakeGate(status=404, body=b'{"error": "unknown route"}')
    d, broker = _wake_daemon(tmp_path, "http://127.0.0.1:1")
    now = _clocked(d)
    _submit(d, broker, "01A")
    d.tick()
    d.tick()
    assert "01A" in d._unreachable_since
    d.gate_url = gate.url
    now[0] += 60
    d.tick()
    gate.close()
    assert "01A" not in d._unreachable_since and int(d._daemon_state("01A")["wake"]["attempts"]) == 1


def test_a_pause_between_two_outages_starts_a_fresh_grace(tmp_path):
    """FALSIFIER (review of #3256): only a failure reset the grace, so an answer
    in between (a pause here) left the first outage's clock running."""
    gate = _FakeGate(status=503, body=b'{"error": "operator paused"}')
    d, broker = _wake_daemon(tmp_path, "http://127.0.0.1:1")
    now = _clocked(d)
    _submit(d, broker, "01A")
    d.tick()
    d.tick()  # outage one starts the grace
    d.gate_url = gate.url
    now[0] += wake_grace.WAKE_UNREACHABLE_GRACE_SECONDS - 60
    d.tick()  # paused: an answer
    gate.close()
    d.gate_url = "http://127.0.0.1:1"
    now[0] += 120  # past the FIRST outage's grace, inside a fresh one
    d.tick()
    assert int(d._daemon_state("01A")["wake"].get("attempts", 0)) == 0


# A decision hold's reason quotes the matter: the files it could not place.
HELD_RUNNER = """
import json, sys
print(json.dumps([{"unit": "alpha", "outcome": "held", "stage": "decide_orphans",
                   "reason": "1 pulled file(s) owned by no unit and matching no exclusion class: "
                             "['Alpha Example - Example Clinic records 2026.pdf']",
                   "dollars": 0.0, "pages": 5, "documents": 3}]))
"""


def test_a_held_chronology_writes_no_wake_and_its_task_would_never_carry_the_reason(tmp_path):
    """2026-10-24: a held chronology gets no wake (the firm hears only on
    delivery). The task the composer would write for a held task (the rerouted
    RUN still wakes) names WHERE the run stopped in the DAG's own vocabulary
    and nothing the tenant authored: no file name, no client name, no reason."""
    d, broker = _wake_daemon(tmp_path, "http://127.0.0.1:1", script=HELD_RUNNER)  # nothing listens
    _submit(d, broker, "01B")
    assert d.tick() == "held"
    # The ledger keeps the full reason for a person reading their own tenant.
    assert broker.records[-1][1] == "held" and "Example Clinic records 2026.pdf" in broker.records[-1][2]["reason"]
    assert "wake" not in d._daemon_state("01B")
    task = d._compose_wake("01B", "held", broker.records[-1][2], stage="decide_orphans")
    assert "Held at: decide_orphans." in task and "rehearsal" in task
    assert "Example Clinic" not in task and "Alpha" not in task and ".pdf" not in task and "Reason:" not in task


def test_a_runner_with_no_verdict_pages_smd_and_wakes_nothing(tmp_path):
    """2026-11-06: a failed chronology gets no wake (its turn could only send
    nothing); SMD gets one ``task_stopped`` page (test_chronology_stops.py)."""
    d, broker = _wake_daemon(tmp_path, "http://127.0.0.1:1", script="import sys\nsys.exit(3)\n")
    _submit(d, broker, "01C")
    assert d.tick() == "failed"
    assert "wake" not in d._daemon_state("01C")
    assert [r["code"] for r in broker.proof_requests if r["action"] == "delivery_proof_alert"] == ["task_stopped"]
    task = d._compose_wake("01C", "failed", broker.records[-1][2])
    assert "Outcome: failed." in task and "Held at: runner (no verdict)." in task and "exited 3" not in task


# ---- the month's state, read fresh per run (2026-09-09) -----------------------
def test_a_task_defers_when_the_allowance_read_fails(tmp_path):
    """Deferred, not failed: the task stays claimed, nothing is recorded, and
    the next tick tries again."""
    d, broker = _daemon(tmp_path)
    _submit(d, broker, "01A")
    assert d.claim_next() == "01A"
    broker.down = True
    assert d.run_task("01A") == "deferred"
    assert broker.records == []
    broker.down = False
    assert d.tick() == "delivered"


LIMIT_HELD_RUNNER = """
import json
print(json.dumps([{"unit": "alpha", "outcome": "held", "stage": "vision", "dollars": 0.0, "pages": 3312,
                   "documents": 0,
                   "reason": "chronology_package_page_allowance_per_month: the matter's file is 3,312 pages "
                             "and 500 pages remain in this cycle's allowance; the package was not started"}]))
"""


def test_a_limit_hold_is_recorded_as_a_hold_and_never_prefixed_refused(tmp_path):
    """A contract hold is the product working. `refused:` is the daemon's
    prefix for the runner's REFUSED vocabulary (an unexplained file, a broken
    artifact) and must not be stamped on a limit the firm itself authored."""
    d, broker = _daemon(tmp_path, LIMIT_HELD_RUNNER)
    _submit(d, broker, "01A")
    assert d.tick() == "held"
    task_id, state, fields = broker.records[-1]
    assert state == "held" and fields["pages"] == 3312
    assert fields["reason"].startswith("chronology_package_page_allowance_per_month: ")
    assert not fields["reason"].startswith("refused: ")
    assert "wake" not in d._daemon_state("01A")  # a held chronology tells the firm nothing
