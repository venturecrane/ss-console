"""A release pauses a records job and a case file job at a safe point, and the
resume pays for nothing twice and files nothing twice (``release_drain.py``).

The pause is the Machine stop's ``.stop-request`` (``stop_request.py``); these
tests drop it where a release would find the job, and run the resumed job as
the next boot does (a fresh run object, the file cleared as ``resume.start_run``
clears it). Every paid call is counted across both attempts and compared with
an uninterrupted job's.

The safe points:

* records: before each stage (``RunBase.CHECKPOINT_STAGES``), and between two
  (record, file) pairs of ``locate``, each pair's end state kept
  (``records/search.py`` ``TRIED``);
* case file: before each stage up to the filing, and before a matter starts
  (``litigation/workers.in_parallel``: the matters already reading finish
  first); none from the filing on.

Every name here is invented.
"""

from __future__ import annotations

import datetime as dt
import json
import threading
import time
from pathlib import Path
from typing import Any, Iterator

import pytest

import casefile_testkit as kit
import test_casefile_lane as casefile_t
import test_records_lane as records_t
import test_release_drain as drain_t
from jobs import daemon as daemon_mod, job_lanes, proof_mode, quiesce, release_drain, stop_request
from jobs.casefile import matter as matter_mod
from jobs.casefile.run import CHECKPOINT_STAGES as CF_CHECKPOINTS, STAGES as CF_STAGES, CasefileRun
from jobs.limits import LimitHold
from jobs.litigation import workers
from jobs.records import search
from jobs.records.run import STAGES as RECORDS_STAGES, RecordsRun
from records_testkit import FakeFinderModel, FakeParseClient, FakeSmokeball, job_dir, pdf, setup_env
from test_records_end_states import XRAY, Calls, _rec, by_sections
from test_records_lane import seat  # noqa: F401 - the records lane's seat fixture
from test_release_drain import _fingerprints  # noqa: F401 - autouse: this seat's own fingerprints


@pytest.fixture(autouse=True)
def _disarmed(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A run here arms the stop the way the CLI does; nothing stays armed after."""
    monkeypatch.delenv(proof_mode.PROOF_ENV, raising=False)
    yield
    stop_request.arm(None)


def _drop(jd: Path) -> None:
    (jd / stop_request.NAME).write_text("1\n")


def _clear(jd: Path) -> None:
    """What ``resume.start_run`` does before the next attempt."""
    (jd / stop_request.NAME).unlink(missing_ok=True)


# ---- records -------------------------------------------------------------------------------


class _RecordsJob:
    """One records job on its own fake seat: the same model and parse client
    across attempts, so every paid call of the whole job is counted."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch, model: FakeFinderModel, sb: FakeSmokeball,
                 records: list[dict[str, Any]], request: str) -> None:  # fmt: skip
        root.mkdir(parents=True, exist_ok=True)
        self.env = setup_env(root, monkeypatch, model)
        self.jd = job_dir(root, request_text=request)
        self.model, self.sb = model, sb
        self.parse = FakeParseClient({"items": records})

    def attempt(self) -> dict[str, Any]:
        stop_request.arm(self.jd)
        r = RecordsRun(
            self.jd,
            inputs_dir=str(self.env["inputs"]),
            pricing=str(self.env["pricing"]),
            state_dir=self.env["state"],
            client=self.sb,
            model_client=self.parse,
            log=lambda _m: None,
        )
        return json.loads(r.run().to_json())

    def paid(self) -> tuple[int, int, int]:
        return self.parse.calls, self.model.index_calls(), self.model.match_calls()

    def stage_state(self) -> dict[str, Any]:
        p = self.jd / "data" / "state.json"
        return json.loads(p.read_text()) if p.is_file() else {}


def _two_records(root: Path, monkeypatch: pytest.MonkeyPatch) -> _RecordsJob:
    model = FakeFinderModel(match_fn=by_sections)
    sb = FakeSmokeball()
    sb.add(1, "Northside Clinic records.pdf", pdf(10))
    visit, discharge = "the 3/3/2021 Northside Clinic visit", "the discharge summary"
    return _RecordsJob(
        root, monkeypatch, model, sb, [_rec(visit), _rec(discharge)], f"Please send {visit} and {discharge}."
    )


def _ending(v: dict[str, Any]) -> tuple[Any, ...]:
    return v["verdict"], v.get("reason"), v["items"], [(c["file_id"], c["pages"]) for c in v.get("cuts") or []]


#: The stage that runs just before each checkpoint the test stops at.
_BEFORE = {"resolve": "_parse", "preflight": "_resolve", "locate": "_preflight", "cut": "_locate"}


@pytest.mark.parametrize("stage", ["parse", "resolve", "preflight", "locate", "cut"])
def test_a_records_job_pauses_before_each_stage_and_the_resume_pays_for_nothing_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    base = _two_records(tmp_path / "base", monkeypatch)
    want = _ending(base.attempt())
    assert want[0] == "delivered"

    job = _two_records(tmp_path / "paused", monkeypatch)
    if stage == "parse":
        _drop(job.jd)
    else:
        real = getattr(RecordsRun, _BEFORE[stage])
        once = {"left": 1}

        def then_stop(self: RecordsRun) -> None:
            real(self)
            if once["left"]:  # the release finds the job here once
                once["left"] = 0
                _drop(self.job.job_dir)

        monkeypatch.setattr(RecordsRun, _BEFORE[stage], then_stop)
    with pytest.raises(stop_request.StopRequested):
        job.attempt()
    done = [s for s in RECORDS_STAGES if job.stage_state().get(s, {}).get("status") == "done"]
    assert done == list(RECORDS_STAGES[: RECORDS_STAGES.index(stage)])  # stopped exactly at this checkpoint
    assert not (job.jd / "verdict.json").exists()

    _clear(job.jd)  # the resumed attempt: a fresh run object on the same job dir
    assert _ending(job.attempt()) == want
    assert job.paid() == base.paid()


def test_a_records_job_pauses_between_two_pairs_and_never_asks_an_unsaved_match_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first file's match does not answer (end state H, never saved). The
    stop lands before the second file. FALSIFIER: without ``tried.json`` the
    resume asks the first file's match again: three match calls, not two."""

    def setup(root: Path, stop_after_first: bool) -> tuple[_RecordsJob, Calls]:
        state = {"asked": 0}

        def flaky(what: str, secs: str) -> Any:
            state["asked"] += 1
            if stop_after_first and state["asked"] == 1:
                _drop(job.jd)
            return None if what == XRAY else by_sections(what, secs)

        model = FakeFinderModel(match_fn=flaky)
        sb = FakeSmokeball()
        sb.add(1, "Northside Clinic records.pdf", pdf(10))
        sb.add(2, "Northside Clinic chart.pdf", pdf(4))
        job = _RecordsJob(root, monkeypatch, model, sb, [_rec(XRAY)], f"Please send {XRAY}.")
        return job, Calls(monkeypatch)

    base, base_calls = setup(tmp_path / "base", stop_after_first=False)
    want = _ending(base.attempt())
    assert want[0] == "held" and str(want[1]).startswith("match_unsettled")
    assert sum(base_calls.matches.values()) == 2

    job, calls = setup(tmp_path / "paused", stop_after_first=True)
    with pytest.raises(stop_request.StopRequested):
        job.attempt()
    tried = json.loads((job.jd / "data" / search.TRIED).read_text())
    assert [len(v) for v in tried.values()] == [1] and next(iter(tried["1"].values()))[0] == "unsettled"
    assert not search.locate_path(SimpleRun(job.jd), 1, next(iter(tried["1"]))).exists()  # nothing saved for it

    _clear(job.jd)
    assert _ending(job.attempt()) == want
    assert sum(calls.matches.values()) == 2 and job.paid() == base.paid()
    assert not (job.jd / "data" / search.TRIED).exists()  # a pass that ends forgets the pairs


class SimpleRun:
    """What ``search.locate_path`` reads of a run."""

    def __init__(self, jd: Path) -> None:
        self.data = jd / "data"


def test_reopening_locate_forgets_the_kept_pairs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    job = _two_records(tmp_path, monkeypatch)
    job.attempt()
    (job.jd / "data" / search.TRIED).write_text(json.dumps({"1": {"f": ["unsettled", "x"]}}))
    r = RecordsRun(job.jd, inputs_dir=str(job.env["inputs"]), pricing=str(job.env["pricing"]),
                   state_dir=job.env["state"], client=job.sb, model_client=job.parse, log=lambda _m: None)  # fmt: skip
    r.reopen(["cut"])
    assert (job.jd / "data" / search.TRIED).exists()  # a later stage reopened: locate stands
    r.reopen(["locate"])
    assert not (job.jd / "data" / search.TRIED).exists()


def test_a_held_locate_forgets_its_pairs_so_a_later_resume_decides_afresh(tmp_path: Path) -> None:
    class Run:
        data = tmp_path

        def _json(self, name: str) -> Any:
            raise LimitHold("per_job_cap_usd", "stopped")

    (tmp_path / search.TRIED).write_text("{}")
    with pytest.raises(LimitHold):
        search.locate(Run(), None, RuntimeError)
    assert not (tmp_path / search.TRIED).exists()


# ---- case file: the paid stage's workers ---------------------------------------------------


class _R:
    """What ``in_parallel`` reads of a run."""

    def __init__(self) -> None:
        self._seat: Any = object()
        self._halt: Any = None

    @property
    def seat(self) -> Any:
        return self._seat


class _Matters:
    """Each matter: one paid call, a pause, a second paid call, then its review
    saved. ``started``/``saved`` count across attempts, as the matters' files do."""

    def __init__(self, r: _R, n: int) -> None:
        self.r, self.ids = r, [f"m{i}" for i in range(n)]
        self.started: list[str] = []
        self.saved: list[str] = []
        self.calls = 0
        self._lock = threading.Lock()
        self.on_start: Any = None
        #: Seconds a matter reads between its two paid calls (default 0.1).
        self.slow: dict[str, float] = {}

    def paid_call(self) -> None:
        if self.r._halt is not None:
            self.r._halt.check()
        with self._lock:
            self.calls += 1

    def process(self, mid: str) -> None:
        if mid in self.saved:
            return  # its review is on disk: a resume skips it
        with self._lock:
            self.started.append(mid)
        if self.on_start is not None:
            self.on_start(mid)
        self.paid_call()
        time.sleep(self.slow.get(mid, 0.1))
        self.paid_call()
        with self._lock:
            self.saved.append(mid)


def test_a_pause_between_matters_lets_the_matters_reading_finish_and_the_resume_reads_each_once() -> None:
    """FALSIFIER: tripping the halt on the pause ends the sibling at its second
    paid call; its first is paid again on the resume (calls > 2 per matter)."""
    r = _R()
    ms = _Matters(r, 5)
    ms.slow["m1"] = 0.5  # still reading when m0 finishes and the release arrives
    asked = {"n": 0}

    def checkpoint() -> None:
        asked["n"] += 1
        if asked["n"] == 3:  # two matters reading, a release is waiting
            raise stop_request.StopRequested("stop requested at casefile")

    items = [(m,) for m in ms.ids]
    with pytest.raises(stop_request.StopRequested):
        workers.in_parallel(r, items, ms.process, 2, checkpoint=checkpoint)
    assert sorted(ms.saved) == ["m0", "m1"] and ms.started == ms.saved and ms.calls == 4

    workers.in_parallel(r, items, ms.process, 2, checkpoint=lambda: None)  # the resume
    assert sorted(ms.saved) == ms.ids and sorted(ms.started) == ms.ids  # each matter read once
    assert ms.calls == 2 * len(ms.ids)


def test_a_worker_meeting_the_pause_itself_parks_too() -> None:
    """The case file's yield wait checks the stop inside a worker."""
    r = _R()
    ms = _Matters(r, 4)

    def on_start(mid: str) -> None:
        if mid == "m1":
            raise stop_request.StopRequested("stop requested at casefile")

    ms.on_start = on_start
    with pytest.raises(stop_request.StopRequested):
        workers.in_parallel(r, [(m,) for m in ms.ids], ms.process, 2)
    assert ms.saved == ["m0"] and ms.calls == 2  # the sibling finished; nothing new started


@pytest.mark.parametrize(
    "stop",
    [stop_request.SmdStopRequested("stopped by SMD"), LimitHold("per_job_cap_usd", "reached")],
    ids=["smd_stop", "limit"],
)
def test_smds_stop_and_a_limit_still_halt_the_siblings_at_their_next_paid_call(stop: BaseException) -> None:
    r = _R()
    ms = _Matters(r, 4)

    def on_start(mid: str) -> None:
        if mid == "m1":
            time.sleep(0.02)  # m0 has made its first paid call
            raise stop

    ms.on_start = on_start
    with pytest.raises(type(stop)):
        workers.in_parallel(r, [(m,) for m in ms.ids], ms.process, 2)
    assert ms.saved == [] and ms.calls == 1


# ---- case file: the whole job ---------------------------------------------------------------


@pytest.fixture
def cf_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pricing_path: Path) -> dict[str, Any]:
    for k, v in kit.environ(tmp_path).items():
        monkeypatch.setenv(k, v)
    return {"tmp": tmp_path, "pricing": str(pricing_path)}


class _CasefileJob:
    def __init__(self, env: dict[str, Any], name: str) -> None:
        root = env["tmp"] / name
        self.inputs = kit.make_inputs(root / "inputs")
        self.state = root / "state"
        self.jd = kit.make_job(root / "job")
        self.seat, self.model, self.pricing = kit.CfSeat(), kit.Scripted(), env["pricing"]

    def attempt(self) -> dict[str, Any]:
        stop_request.arm(self.jd)
        r = CasefileRun(
            self.jd,
            inputs_dir=str(self.inputs),
            pricing=self.pricing,
            state_dir=self.state,
            seat_factory=lambda: self.seat,
            client=self.model,
            log=lambda _m: None,
            today=lambda: dt.date(2026, 10, 26),
            readback_pause=0,
        )
        return json.loads(r.run().to_json())

    def done(self) -> list[str]:
        st = json.loads((self.jd / "data" / "state.json").read_text())
        return [s for s in CF_STAGES if st.get(s, {}).get("status") == "done"]

    def filed(self) -> list[str]:
        return sorted(f["name"] for rows in self.seat.files.values() for f in rows if f["id"].startswith("up-"))


def _cf_ending(v: dict[str, Any]) -> tuple[Any, ...]:
    return v["verdict"], v.get("reason"), sorted(f["role"] for f in v.get("files") or []), len(v.get("lines") or [])


def test_the_case_file_safe_points_end_at_the_filing() -> None:
    assert CF_CHECKPOINTS == frozenset(CF_STAGES[: CF_STAGES.index("file") + 1])
    assert not CF_CHECKPOINTS & {"workbook", "deliver", "report"}


_CF_BEFORE = {
    "screen": "_inventory",
    "matters": "_screen",
    "rank": "_paid",
    "propose": "_rank",
    "book": "_propose",
    "file": "_book",
}


@pytest.mark.parametrize("stage", ["inventory", *_CF_BEFORE])
def test_a_case_file_job_pauses_before_each_stage_to_the_filing_and_resumes_paying_and_filing_once(
    cf_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    base = _CasefileJob(cf_env, "base")
    want = _cf_ending(base.attempt())
    assert want[0] == "delivered"

    job = _CasefileJob(cf_env, "paused")
    if stage == "inventory":
        _drop(job.jd)
    else:
        real = getattr(CasefileRun, _CF_BEFORE[stage])
        once = {"left": 1}

        def then_stop(self: CasefileRun) -> Any:
            out = real(self)
            if once["left"]:
                once["left"] = 0
                _drop(self.job.job_dir)
            return out

        monkeypatch.setattr(CasefileRun, _CF_BEFORE[stage], then_stop)
    with pytest.raises(stop_request.StopRequested):
        job.attempt()
    assert job.done() == list(CF_STAGES[: CF_STAGES.index(stage)])
    assert job.filed() == []  # nothing reached the firm's matters

    _clear(job.jd)
    assert _cf_ending(job.attempt()) == want
    assert len(job.model.calls) == len(base.model.calls)  # no read or audit paid twice
    assert job.filed() == base.filed()  # every File Status and the workbook filed once


def test_a_case_file_job_pauses_between_two_matters_and_reads_each_once(
    cf_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    base = _CasefileJob(cf_env, "base")
    want = _cf_ending(base.attempt())

    job = _CasefileJob(cf_env, "paused")
    real = matter_mod.process
    read: list[str] = []

    def then_stop(run: Any, m: dict[str, Any], plan: dict[str, Any]) -> None:
        reviewed = run._mfile(m["id"], matter_mod.REVIEW).is_file()
        real(run, m, plan)
        if reviewed:
            return  # its review is on disk: skipped, nothing read
        read.append(m["id"])
        if len(read) == 1:
            _drop(run.job.job_dir)

    monkeypatch.setattr(matter_mod, "process", then_stop)
    with pytest.raises(stop_request.StopRequested):
        job.attempt()
    assert len(read) == 1 and "matters" not in job.done()
    calls_before = len(job.model.calls)
    assert 0 < calls_before < len(base.model.calls)

    _clear(job.jd)
    assert _cf_ending(job.attempt()) == want
    assert len(job.model.calls) == len(base.model.calls) and job.filed() == base.filed()
    assert len(read) == 2  # the second matter read on the resume, the first never again


def test_from_the_filing_on_a_stop_request_does_not_stop_the_case_file_job(
    cf_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No safe point between a File Status filed and the delivery recorded:
    the job runs to its end, and a release waits for it."""
    base = _CasefileJob(cf_env, "base")
    want = _cf_ending(base.attempt())

    job = _CasefileJob(cf_env, "paused")
    real = CasefileRun._file

    def then_stop(self: CasefileRun) -> Any:
        out = real(self)
        _drop(self.job.job_dir)
        return out

    monkeypatch.setattr(CasefileRun, "_file", then_stop)
    assert _cf_ending(job.attempt()) == want
    assert job.filed() == base.filed()


# ---- the lane, end to end, with a real child -------------------------------------------------


def _records_lane(tmp_path: Path, seat: dict[str, Path]) -> tuple[Any, Any, Any]:
    lane, client, _chowns = records_t._lane(tmp_path, seat)
    return lane, client, lambda: records_t._submit(lane, client)


def _casefile_lane(tmp_path: Path, seat: dict[str, Path]) -> tuple[Any, Any, Any]:
    lane, client = casefile_t._lane(tmp_path)
    return lane, client, lambda: casefile_t._submit(lane, client)


def _endings(client: Any) -> int:
    """Records that end the job: a state past running, or a verdict (a records
    job's ending is its verdict on a running row, the reply an SMD review row)."""
    n = 0
    for r in client.records:
        state, fields = (r.get("state"), r) if isinstance(r, dict) else (r[1], r[2])
        n += (state not in (None, "running")) or bool(fields.get("verdict"))
    return n


@pytest.mark.parametrize("make", [_records_lane, _casefile_lane], ids=["records", "casefile"])
def test_the_lane_pauses_its_job_for_a_release_and_resumes_it_to_one_ending(
    tmp_path: Path, seat: dict[str, Path], make: Any
) -> None:
    """The release's marker names this lane's fingerprint: the child stops at
    its checkpoint (exit 76), the job stays claimed with no ending written, the
    heartbeat lists it, nothing runs while the marker stands, and once it goes
    the job runs to exactly one ending (one reply, never two)."""
    lane, client, submit = make(tmp_path, seat)
    assert lane.DRAINS_FOR_RELEASE is True
    submit()
    own = drain_t._with(lane, tmp_path, "checkpoint")
    lane.stopping = lambda: False
    real = lane.poll_requests
    armed = {"done": False}

    def poll() -> None:
        if not armed["done"] and (lane.run_dir / job_lanes.LANE_CHILD_PID[lane.LANE]).exists():
            armed["done"] = True
            drain_t._marker(lane, {lane.LANE: drain_t.FP})
        real()

    lane.poll_requests = poll
    assert lane.tick() == "interrupted"
    lane.poll_requests = real
    jid = next(d.name for d in lane.jobs.iterdir() if (d / "daemon.json").is_file())
    st = lane._daemon_state(jid)
    assert st.get("claimed") and st.get("state") not in daemon_mod.TERMINAL
    assert st[release_drain.FIELD]["lane"] == lane.LANE
    assert _endings(client) == 0  # no ending written
    assert lane.tick() is None  # nothing runs while the release's marker stands
    assert drain_t._hb(lane)["paused_for_release"] == [{"job_id": jid, "lane": lane.LANE, "fingerprint": drain_t.FP}]

    (lane.run_dir / quiesce.NAME).unlink()
    lane.runner_cmd = own
    assert lane.tick() not in (None, "interrupted")
    assert _endings(client) == 1, client.records
    assert not lane._daemon_state(jid).get(release_drain.FIELD)
    if lane.LANE == "records":  # its reply is one SMD review row, which the gateway sends once
        assert len(records_t._rows(seat)) == 1
