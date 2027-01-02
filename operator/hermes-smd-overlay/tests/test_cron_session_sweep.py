"""The skipped-cron session sweep, against the pinned Hermes store (captain-mark 2026-11-10; v1.0.1 port).

Every store here is a REAL Hermes ``state.db`` opened through
``persistence_assembly`` from HERMES_AGENT_SRC, so the deletes, the retirement
fence, the policy and routing cleanup and the admission tombstones are Hermes'
own code, not a model of it. What the fixture writes by hand is only what a
skipped cron fire leaves on a seat at v1.0.1: an ENDED ``source='cron'`` row
with end reason ``cron_suppressed`` and no messages (the scheduler ends it
itself, ``cron/scheduler_session_cleanup.py``), its
``gateway.local_policy.v1:<id>`` record, the ``gateway_routing`` row pointing at
it and one terminal admission.

The gateway side (owner loop, ``retire_live_sessions``, ``track_mutation``) is
stubbed: those need a running gateway runner, and what is pinned there is the
call shape and the threading, not Hermes' bookkeeping.
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
import threading
import time
import types
from pathlib import Path

import pytest
from core.scheduler import skipped_sessions as sweep

from .guard_needs import HERMES_PROVIDE, require

POLICY = "gateway.local_policy.v1:"
HOUR = 3600.0
MEDIA = "/nonexistent-media-root"


@pytest.fixture
def hermes(monkeypatch, tmp_path):
    src = os.environ.get("HERMES_AGENT_SRC")
    if src:
        monkeypatch.syspath_prepend(src)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    try:
        import persistence_assembly
    except ImportError:
        persistence_assembly = None
    require(
        persistence_assembly, "Hermes core (persistence_assembly) is not importable", HERMES_PROVIDE
    )
    return persistence_assembly


class Store:
    """A real Hermes store plus the writes a skipped cron fire leaves behind."""

    def __init__(self, assembly, home: Path) -> None:
        self.handle = assembly.open_persistence(assembly.profile_scope(home=home), eager=True)
        self.path = home / "state.db"
        self.removed: list[list[str]] = []
        self._n = 0

    def sql(self, statement: str, *args):
        con = sqlite3.connect(self.path)
        try:
            rows = con.execute(statement, args).fetchall()
            con.commit()
            return rows
        finally:
            con.close()

    def cron_fire(
        self,
        *,
        age_s: float = 2 * HOUR,
        source: str = "cron",
        status: str = "terminal",
        end_reason: str | None = sweep.SUPPRESSED_END_REASON,
        messages: int = 0,
    ) -> str:
        """One fire as the gateway leaves it: the row, its policy, routing, one admission."""
        self._n += 1
        sid = f"local-{self._n:064x}"
        started = time.time() - age_s
        payload = {
            "id": sid,
            "source": source,
            "started_at": started,
            "ended_at": started + 1 if end_reason else None,
            "end_reason": end_reason,
            "model": None,
            "messages": [
                {"role": "user", "content": "a real run", "timestamp": started + i}
                for i in range(messages)
            ],
        }
        assert self.handle.maintenance.import_sessions([payload]).ok
        receipt = {
            "session_id": sid,
            "request_id": f"cron:job{self._n}:exec{self._n}",
            "route": f"agent:main:local:dm:{sid}",
            "entry": {"session_id": sid, "session_key": f"agent:main:local:dm:{sid}"},
            "policy": {
                "source": source,
                "request_json": json.dumps({"cron_job": {"prompt": "x" * 4000}}),
            },
        }
        self.sql("INSERT INTO state_meta(key,value) VALUES(?,?)", POLICY + sid, json.dumps(receipt))
        self.sql(
            "INSERT INTO gateway_routing(scope,session_key,entry_json,updated_at) VALUES('',?,?,?)",
            receipt["route"],
            json.dumps(receipt["entry"]),
            started,
        )
        self.sql(
            "INSERT INTO session_admissions(admission_id,request_id,principal_id,target_session_id,"
            "lineage_json,payload_json,payload_digest,intent,status,outcome,owner_epoch,generation) "
            "VALUES(?,?,?,?,'[]','{\"text\":\"\"}','d','queue',?,?,?,?)",
            f"adm{self._n}",
            receipt["request_id"],
            "cron-principal",
            sid,
            status,
            "completed" if status == "terminal" else None,
            1,
            1,
        )
        return sid

    def footprint(self, sid: str) -> dict[str, int]:
        """Every place one fire lives."""
        routing = sum(
            1
            for (raw,) in self.sql("SELECT entry_json FROM gateway_routing")
            if json.loads(raw).get("session_id") == sid
        )
        return {
            "session": len(self.sql("SELECT 1 FROM sessions WHERE id=?", sid)),
            "policy": len(self.sql("SELECT 1 FROM state_meta WHERE key=?", POLICY + sid)),
            "routing": routing,
            "admission": len(
                self.sql("SELECT 1 FROM session_admissions WHERE target_session_id=?", sid)
            ),
        }

    def sweep(self, **kw) -> sweep.SweepResult:
        return sweep.sweep_store(
            self.handle,
            media_root=MEDIA,
            after_removed=lambda _s, _home, ids, **_kw: self.removed.append(list(ids)),
            **kw,
        )


GONE = {"session": 0, "policy": 0, "routing": 0, "admission": 0}
WHOLE = {"session": 1, "policy": 1, "routing": 1, "admission": 1}


def assert_removed(store: Store, sid: str) -> None:
    assert store.footprint(sid) == GONE, f"{sid} still has {store.footprint(sid)}"


@pytest.fixture
def store(hermes, tmp_path):
    s = Store(hermes, tmp_path)
    yield s
    s.handle.close()


def test_a_skipped_fire_goes_with_its_policy_routing_and_admission(store):
    sids = [store.cron_fire() for _ in range(3)]
    assert all(store.footprint(s) == WHOLE for s in sids)

    result = store.sweep()

    assert result.deleted == 3
    assert sorted(result.deleted_ids) == sorted(sids)
    assert [sorted(ids) for ids in store.removed] == [sorted(sids)]  # post-commit work ran once
    for sid in sids:
        assert_removed(store, sid)


def test_a_row_a_v0_22_sweep_ended_but_could_not_delete_goes_too(store):
    legacy = store.cron_fire(end_reason=sweep.LEGACY_END_REASON)
    result = store.sweep()
    assert result.deleted_ids == [legacy]
    assert_removed(store, legacy)


def test_the_admission_leaves_only_a_compacted_tombstone_hermes_reclaims(store):
    from persistence.sqlite.conversation._store.terminal import ADMISSION_PREFIX
    from persistence.sqlite.housekeeping._retirement import prune_retired_tombstones

    store.cron_fire()
    store.sweep()
    (raw,) = store.sql("SELECT value FROM state_meta WHERE key=?", ADMISSION_PREFIX + "adm1")[0]
    assert json.loads(raw)["payload_json"] == "{}"  # compacted: no copy of the fire's input

    con = sqlite3.connect(store.path)
    try:
        prune_retired_tombstones(con, older_than=-1)
        con.commit()
    finally:
        con.close()
    assert store.sql("SELECT count(*) FROM state_meta WHERE key LIKE ?", "%adm1%") == [(0,)]


def test_everything_that_is_not_a_skipped_old_cron_fire_is_kept(store):
    gone = store.cron_fire()
    with_messages = store.cron_fire(messages=1)
    not_cron = store.cron_fire(source="telegram")
    too_young = store.cron_fire(age_s=10 * 60)
    still_open = store.cron_fire(end_reason=None)
    completed = store.cron_fire(end_reason="cron_complete")
    live_admission = store.cron_fire(status="queued")

    result = store.sweep()

    assert result.deleted_ids == [gone]
    assert_removed(store, gone)
    for sid in (with_messages, not_cron, too_young, still_open, completed, live_admission):
        footprint = store.footprint(sid)
        assert footprint["session"] == footprint["policy"] == footprint["routing"] == 1, sid


def test_negative_control_without_the_delete_the_removal_check_fails(store, monkeypatch):
    """The assertion the positive test relies on can fail: remove the delete and it does."""
    sid = store.cron_fire()
    maintenance = types.SimpleNamespace(
        prune_sessions=lambda *_a, **_kw: types.SimpleNamespace(count=0, deleted_ids=())
    )
    fake = types.SimpleNamespace(maintenance=maintenance, scope=store.handle.scope)
    sweep.sweep_store(fake, media_root=MEDIA, after_removed=lambda *a, **k: None)
    with pytest.raises(AssertionError):
        assert_removed(store, sid)


# -- a prune that fails partway (upstream gateway/session_prune.py at 3c5ed6d1) --


class _PartialFailure(RuntimeError):
    pass


def _failing_prunes(store: Store, plan: dict[str, object]) -> types.SimpleNamespace:
    """A store whose prune answers per end reason: ids deleted, or an exception to raise."""

    def prune_sessions(*_a, criteria, **_kw):
        step = plan[criteria.end_reason]
        if isinstance(step, BaseException):
            raise step
        return types.SimpleNamespace(count=len(step), deleted_ids=tuple(step))

    return types.SimpleNamespace(
        maintenance=types.SimpleNamespace(prune_sessions=prune_sessions), scope=store.handle.scope
    )


def _raised(ids: tuple[str, ...]) -> _PartialFailure:
    exc = _PartialFailure("fault after commit")
    if ids:
        exc.__dict__["committed_ids"] = ids
    return exc


def test_a_prune_that_raises_after_its_commit_still_gets_its_cleanup(store):
    fake = _failing_prunes(
        store, {sweep.SUPPRESSED_END_REASON: _raised(("a", "b")), sweep.LEGACY_END_REASON: []}
    )
    removed: list[list[str]] = []
    with pytest.raises(_PartialFailure) as caught:
        sweep.sweep_store(
            fake, media_root=MEDIA, after_removed=lambda _s, _h, ids, **_k: removed.append(ids)
        )
    assert removed == [["a", "b"]]
    assert caught.value.committed_ids == ("a", "b")


def test_falsifier_a_raise_with_nothing_committed_cleans_nothing(store):
    fake = _failing_prunes(store, {sweep.SUPPRESSED_END_REASON: _raised(())})
    removed: list[list[str]] = []
    with pytest.raises(_PartialFailure) as caught:
        sweep.sweep_store(
            fake, media_root=MEDIA, after_removed=lambda _s, _h, ids, **_k: removed.append(ids)
        )
    assert removed == []
    assert caught.value.committed_ids == ()


def test_a_second_reason_failure_still_carries_the_first_reasons_ids(store):
    fake = _failing_prunes(
        store, {sweep.SUPPRESSED_END_REASON: ["a"], sweep.LEGACY_END_REASON: _raised(("b",))}
    )
    removed: list[list[str]] = []
    with pytest.raises(_PartialFailure) as caught:
        sweep.sweep_store(
            fake, media_root=MEDIA, after_removed=lambda _s, _h, ids, **_k: removed.append(ids)
        )
    assert removed == [["a"], ["b"]]
    assert caught.value.committed_ids == ("a", "b")


def test_a_pass_that_deletes_nothing_still_runs_the_post_commit_work_once(store):
    """Upstream runs after_sessions_removed on every prune, so retired media an
    earlier pass left is collected even when this one removes nothing."""
    kept = store.cron_fire(messages=1)
    result = store.sweep()
    assert result.deleted_ids == []
    assert store.removed == [[]]
    assert store.footprint(kept) == WHOLE


def test_the_real_post_commit_work_accepts_an_empty_pass(store, tmp_path):
    """Hermes' own after_sessions_removed, not a stub: an empty pass is a valid call."""
    result = sweep.sweep_store(store.handle, media_root=MEDIA, sessions_dir=tmp_path / "sessions")
    assert result.deleted == 0


def test_a_pass_that_deletes_runs_the_post_commit_work_only_for_what_it_deleted(store):
    sid = store.cron_fire()
    store.sweep()
    assert store.removed == [[sid]]  # no extra empty call when something was removed


def test_a_failing_cleanup_still_carries_every_committed_id(store):
    fake = _failing_prunes(
        store, {sweep.SUPPRESSED_END_REASON: ["a"], sweep.LEGACY_END_REASON: ["b"]}
    )

    def cleanup(_s, _h, ids, **_k):
        if ids == ["b"]:
            raise _PartialFailure("transcript unlink failed")

    with pytest.raises(_PartialFailure) as caught:
        sweep.sweep_store(fake, media_root=MEDIA, after_removed=cleanup)
    assert caught.value.committed_ids == ("a", "b")


# -- the gateway side ----------------------------------------------------------


@pytest.fixture
def gateway_stubs(monkeypatch):
    retired: list[list[str]] = []
    tracked: list[object] = []
    mutations = types.ModuleType("gateway.session_mutations")
    mutations.retire_live_sessions = lambda authority, ids: retired.append(list(ids))
    workers = types.ModuleType("gateway.session_runtime_workers")
    media = types.ModuleType("gateway.session_ingress_media")
    media.native_inputs_root = lambda: Path(MEDIA)

    def track_mutation(authority, operation):
        task = asyncio.ensure_future(operation)
        tracked.append(task)
        return task

    workers.track_mutation = track_mutation
    monkeypatch.setitem(sys.modules, "gateway", types.ModuleType("gateway"))
    monkeypatch.setitem(sys.modules, "gateway.session_mutations", mutations)
    monkeypatch.setitem(sys.modules, "gateway.session_runtime_workers", workers)
    monkeypatch.setitem(sys.modules, "gateway.session_ingress_media", media)
    return types.SimpleNamespace(retired=retired, tracked=tracked)


class _Authority:
    def __init__(self, store: Store, draining: bool = False) -> None:
        self.persistence = store.handle
        self.draining = draining

    def _require_admission_open(self) -> None:
        if self.draining:
            raise RuntimeError("runtime_draining")


def _loop_in_thread():
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    return loop, thread


def test_run_pass_sweeps_on_the_owner_loop_and_retires_live_state(
    store, gateway_stubs, monkeypatch
):
    sids = [store.cron_fire() for _ in range(2)]
    loop, thread = _loop_in_thread()
    db_threads: list[int] = []
    real = sweep.sweep_store

    def spy(*a, **kw):
        db_threads.append(threading.get_ident())
        kw.setdefault("after_removed", lambda *_a, **_k: None)
        return real(*a, **kw)

    monkeypatch.setattr(sweep, "sweep_store", spy)
    try:
        home = store.path.parent
        results = sweep.run_pass(
            homes=[home], owner_for_home=lambda h: (_Authority(store), loop) if h == home else None
        )
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(5)
    assert results[str(home)].deleted == 2
    assert [sorted(ids) for ids in gateway_stubs.retired] == [sorted(sids)]
    assert len(gateway_stubs.tracked) == 1  # a tracked mutation, so a drain waits for it
    assert db_threads and db_threads[0] not in (thread.ident, threading.get_ident())  # off the loop
    for sid in sids:
        assert_removed(store, sid)


def test_a_draining_owner_and_a_foreign_store_are_left_alone(store, gateway_stubs):
    sid = store.cron_fire()
    loop, thread = _loop_in_thread()
    try:
        home = store.path.parent
        drained = sweep.run_pass(
            homes=[home], owner_for_home=lambda h: (_Authority(store, True), loop)
        )
        foreign = sweep.run_pass(homes=[home], owner_for_home=lambda h: None)
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(5)
    assert drained == {} and foreign == {}
    assert store.footprint(sid) == WHOLE


def test_profile_homes_finds_the_root_and_each_profile_store(tmp_path):
    (tmp_path / "state.db").write_bytes(b"")
    for name in ("captain-mark", "empty"):
        (tmp_path / "profiles" / name).mkdir(parents=True)
    (tmp_path / "profiles" / "captain-mark" / "state.db").write_bytes(b"")
    assert sweep.profile_homes(str(tmp_path)) == [tmp_path, tmp_path / "profiles" / "captain-mark"]


def test_the_thread_starts_only_in_the_gateway_process(monkeypatch):
    monkeypatch.setattr(sweep, "_started", False)
    monkeypatch.setenv("SMD_GATEWAY_PID", str(os.getpid() + 1))
    assert sweep.start_sweeper_thread(stop_event=threading.Event()) is False
    stop = threading.Event()
    stop.set()
    monkeypatch.setenv("SMD_GATEWAY_PID", str(os.getpid()))
    assert sweep.start_sweeper_thread(stop_event=stop) is True
    assert sweep.start_sweeper_thread(stop_event=stop) is False  # idempotent


def test_owner_pass_retires_the_first_reasons_ids_when_the_second_reason_fails(
    store, gateway_stubs, monkeypatch
):
    real = sweep.sweep_store

    def failing(_store, **kw):
        fake = _failing_prunes(
            store, {sweep.SUPPRESSED_END_REASON: ["a"], sweep.LEGACY_END_REASON: _raised(("b",))}
        )
        kw["after_removed"] = lambda *_a, **_k: None
        return real(fake, **kw)

    monkeypatch.setattr(sweep, "sweep_store", failing)

    async def go():
        return await sweep.owner_pass(_Authority(store))

    with pytest.raises(_PartialFailure):
        asyncio.run(go())
    assert gateway_stubs.retired == [["a", "b"]]


def test_falsifier_owner_pass_retires_nothing_when_nothing_was_committed(
    store, gateway_stubs, monkeypatch
):
    def failing(_store, **_kw):
        raise _raised(())

    monkeypatch.setattr(sweep, "sweep_store", failing)

    async def go():
        return await sweep.owner_pass(_Authority(store))

    with pytest.raises(_PartialFailure):
        asyncio.run(go())
    assert gateway_stubs.retired == []
