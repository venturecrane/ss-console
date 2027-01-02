"""The litigation task on the firm's workspace, end to end at $0 (document_deliverables/support/litigation_sitting.py with
the seat's side, tasks/litigation/workspace_task.py, against the REAL broker and the REAL kind report).

The rehearsal: a list waiting on the seat under its kind-hold note is taken, its inputs read, its task run by the
task runner's own ``tasks litigate`` command (its stages, gates, filing and read-back), and its verdict recorded
by the kind's own report, which writes the DELIVER wake. Only two doors are stood in for, each in-process: the
firm's Smokeball (``LitSeat``, the litigation testkit's tenant) and the model (``ScriptedLit``). The workspace
seat's own transport is proven below on its own (a fake seat-probe and a fake ``fly``).

The class the route exists for (2026-12-03, the firm's spec): one value the file does not support never holds
the whole list; it prints "Not in file" and the list is delivered. Every name, id and value here is invented."""

from __future__ import annotations

import io
import json
import os
import stat
import sys
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from litigation_testkit import LIBRARY, M1, LitSeat, ScriptedLit, good_result, matter_docs
from workspace_broker.tests import test_litigation_verbs as lv
from test_litigation_workspace import KEY, _record, seat, _waiting  # noqa: F401 - pytest finds the imported fixture by name

from tasks import workspace_take
from tasks import paid as _paid  # noqa: F401 - the package, so its session module is importable below
from tasks import budget
from document_deliverables.seat.wire import seat as seat_mod
from tasks.litigation import manifest
from tasks.work_kind_proof import HOLD_PREFIX
from tasks.litigation import workspace_task as wj
from tasks.paid import session as paid_session
from document_deliverables.seat.wire.workspace_seat import RemoteApiError, WorkspaceSeat
from document_deliverables.support import litigation_sitting as ls
from document_deliverables.seat.calls.seat_litigation import inputs_known


class _SeatOps:
    """The workspace's seat calls, answered by the seat's own commands in-process (seat_litigation.py runs the
    same functions as root on the seat)."""

    def __init__(self, work_kind: Any) -> None:
        self.work_kind, self.calls = work_kind, []
        self.probe = "/nonexistent/seat-probe.sh"

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(op)
        task, by = args.get("task", ""), "workrunner"
        try:
            if op == "litigation_take":
                return {**workspace_take.take(self.work_kind, task, by=by, b=wj.BINDING), "ok": True}
            if op == "litigation_inputs":
                return inputs_known(wj.inputs(self.work_kind, task, by=by, with_state=bool(args.get("with_state"))))
            if op == "litigation_allowance":
                return wj.allowance(self.work_kind, task, by=by)
            if op == "litigation_progress":
                return wj.progress(self.work_kind, task, by=by, marker=args["marker"])
            if op == "litigation_deliver":
                path = Path(self.work_kind.run_dir) / f"verdict-{task}.json"
                path.write_text(json.dumps(args["verdict"]))
                return wj.deliver(self.work_kind, task, str(path), by=by)
            if op == "litigation_state":
                return wj.state(self.work_kind, task, by=by)
            if op == "litigation_textcache":
                with open(args["dest"], "wb") as out:
                    return {"ok": True, "files": wj.textcache(self.work_kind, task, by=by, out=out)}
            if op == "measures":
                return {"ok": True}
        except wj.Already as exc:
            return {"ok": True, "already": True, "why": str(exc)}
        except wj.Refused as exc:
            return {"ok": False, "error": "refused", "why": str(exc)}
        raise AssertionError(op)


def _tenant() -> LitSeat:
    """The testkit's tenant, whose library matter answers to the broker test's library id (the task files there)."""
    t = LitSeat({M1: matter_docs()})
    real = t.list_files
    t.list_files = lambda mid: real(LIBRARY if mid == lv.LIBRARY else mid)  # type: ignore[method-assign]
    return t


def _in_process(tenant: LitSeat, model: ScriptedLit, pricing: Path, monkeypatch) -> Any:
    """``run`` for the driver: ``tasks litigate`` run in this process under the child's environment, its
    Smokeball and its model the two stand-ins."""
    from tasks import __main__ as tasks_main

    def run(argv: list[str], **kw: Any) -> Any:
        env = dict(kw["env"])
        assert env[seat_mod.SEAT_ENV] == "workspace" and env[paid_session.CLIENT_ENV] == "wrapper"
        env[budget.PRICING_ENV] = str(pricing)  # the test card, priced for the testkit's model names
        for k in (seat_mod.SEAT_ENV, paid_session.CLIENT_ENV, budget.PRICING_ENV, manifest.DATA_ENV):
            monkeypatch.setenv(k, env[k])
        monkeypatch.setattr(seat_mod, "open_seat", lambda _slug: tenant)
        monkeypatch.setattr(paid_session, "env_client", lambda: model)
        assert argv[1:4] == ["-m", "tasks", "litigate"]
        out = io.StringIO()
        with redirect_stdout(out):
            code = tasks_main.main(argv[3:])
        return SimpleNamespace(stdout=out.getvalue(), returncode=code)

    return run


@pytest.fixture(autouse=True)
def _quick_readback(monkeypatch) -> None:
    from tasks.proof import readback

    monkeypatch.setattr(readback, "READBACK_PAUSE_SECONDS", 0.0)


def _sit(seat, tmp_path, monkeypatch, pricing_path, result_fn=good_result) -> tuple[str, Any, _SeatOps, str]:
    _broker, work_kind, _db = seat
    jid = _waiting(seat)
    env = json.loads((work_kind.queue / f"{jid}.json").read_text())
    ops = _SeatOps(work_kind)
    tenant = _tenant()
    run = _in_process(tenant, ScriptedLit(result_fn=result_fn), pricing_path, monkeypatch)
    home = tmp_path / "workrunner" / jid
    end = ls.run_litigation(
        jid, home=home, seat=ops, make_worker=lambda: None, cap_usd=30.0, envelope=env, run=run,
        deadline=__import__("time").monotonic() + 3600,
    )  # fmt: skip
    return jid, home, ops, end


def test_an_unsupported_value_prints_not_in_file_and_the_list_is_delivered_by_the_workspace(
    seat, tmp_path, monkeypatch, pricing_path
) -> None:
    """The variation the seat's own test did not use: a complaint date in the future (that test used an answer
    date with no source). The gate's refusal clears the value; the list goes out with "Not in file"."""

    def future(n):
        res = good_result(n)
        res["complaint_filed"] = {"date": "2099-01-05", "doc": n["f-c1"], "doc_date": "2099-01-05"}
        return res

    broker, work_kind, db = seat
    jid, home, ops, end = _sit(seat, tmp_path, monkeypatch, pricing_path, result_fn=future)
    assert end == "delivered", end
    data = home / ls.TASK / "data"
    [m] = json.loads((data / "final.json").read_text())
    assert m["complaint_filed"]["date"] is None  # prints "Not in file"
    g = json.loads((data / "gates.json").read_text())
    assert g["passed"] is True and any("future date" in r["rules"] for r in g["not_in_file"])
    row = broker.litigation._db.read(jid)
    assert row["state"] == "delivered" and not row["reason"]
    st = work_kind._daemon_state(jid)
    assert st["wake"]["pending"] is True and "Outcome: delivered." in st["wake"]["task"]  # the reply to the firm
    assert ops.calls[:4] == ["litigation_take", "litigation_inputs", "litigation_textcache", "litigation_progress"]
    assert (home / ls.DELIVERED).is_file()
    # A second sitting of the same task delivers nothing twice.
    assert ls.run_litigation(jid, home=home, seat=ops, make_worker=lambda: None, cap_usd=30.0) == "already_delivered"


def test_a_list_the_gates_still_hold_is_recorded_held_on_the_seat_and_ends_could_not(
    seat, tmp_path, monkeypatch, pricing_path
) -> None:
    """What still holds the whole list holds it on this route too (a matter never read), as before."""
    broker, work_kind, _db = seat
    jid = _waiting(seat)
    env = json.loads((work_kind.queue / f"{jid}.json").read_text())
    run = _in_process(_tenant(), ScriptedLit(never_finish=True), pricing_path, monkeypatch)
    end = ls.run_litigation(
        jid, home=tmp_path / "wr" / jid, seat=_SeatOps(work_kind), make_worker=lambda: None, cap_usd=30.0,
        envelope=env, run=run, deadline=__import__("time").monotonic() + 3600,
    )  # fmt: skip
    assert end == "could_not:gates"
    assert broker.litigation._db.read(jid)["state"] == "held"


def test_the_work_kinds_state_comes_from_the_seat_once_and_is_kept_here_after(
    seat, tmp_path, monkeypatch, pricing_path
):
    _broker, work_kind, _db = seat
    jid, home, ops, end = _sit(seat, tmp_path, monkeypatch, pricing_path)
    assert end == "delivered"
    sd = ls.state_dir(home)
    assert (sd / ls.SEEDED).is_file() and (sd / "m" / "prior.json").read_text() == '{"number": "EX-1"}'
    tc = ls.textcache_dir(home)  # the seat's paid text came too, once, into the one store the child reads
    assert (tc / ls.SEEDED).is_file() and (tc / "pages" / "ab" / "1.json").read_text() == '{"text": "invented page"}'
    # The next task on this workspace does not ask for it again.
    got = {}
    ops2 = _SeatOps(work_kind)
    real = ops2.__call__

    def spy(op, args):
        got.setdefault(op, args)
        return real(op, args)

    jid2 = _waiting(seat, 2)
    env2 = json.loads((work_kind.queue / f"{jid2}.json").read_text())
    run = _in_process(_tenant(), ScriptedLit(), pricing_path, monkeypatch)
    ls.run_litigation(jid2, home=tmp_path / "workrunner" / jid2, seat=spy, make_worker=lambda: None,
                      cap_usd=30.0, envelope=env2, run=run, deadline=__import__("time").monotonic() + 3600)  # fmt: skip
    assert got["litigation_inputs"]["with_state"] is False
    assert "litigation_textcache" not in got  # nor the paid text


def test_a_store_member_that_leaves_its_folder_or_is_a_link_is_never_written(tmp_path) -> None:
    import tarfile

    tar = tmp_path / "store.tar.gz"
    with tarfile.open(tar, "w:gz") as t:
        good = tmp_path / "good.json"
        good.write_text("{}")
        t.add(good, arcname="pages/aa/1.json")
        link = tarfile.TarInfo("pages/aa/link")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        t.addfile(link)
    assert ls.unpack(tar, tmp_path / "store") == 1
    assert not (tmp_path / "store" / "pages" / "aa" / "link").exists()
    with tarfile.open(tar, "w:gz") as t:
        t.add(good, arcname="../outside.json")
    with pytest.raises(tarfile.TarError):
        ls.unpack(tar, tmp_path / "store")
    assert not (tmp_path / "outside.json").exists()
    planted = tmp_path / "planted" / "abs.json"  # an absolute path outside the store
    with tarfile.open(tar, "w:gz") as t:
        info = tarfile.TarInfo(str(planted))  # added by hand: ``add`` would strip the leading slash
        info.size = 2
        t.addfile(info, io.BytesIO(b"{}"))
    with tarfile.open(tar, "r:gz") as t:
        assert t.getnames() == [str(planted)]  # the plant is really absolute
    with pytest.raises(tarfile.TarError):
        ls.unpack(tar, tmp_path / "store")
    assert not planted.exists()
    assert sorted(p.name for p in (tmp_path / "store").rglob("*") if p.is_file()) == ["1.json"]


def test_a_list_past_the_cycles_allowance_is_held_on_the_seat_before_anything_runs(seat, tmp_path, monkeypatch):
    _broker, work_kind, _db = seat
    jid = _waiting(seat)
    env = json.loads((work_kind.queue / f"{jid}.json").read_text())
    monkeypatch.setattr(type(work_kind), "_allowance_reason", lambda self, j: "list_allowance: 2 of the 2 status lists")

    def never(*_a, **_k):
        raise AssertionError("nothing runs past the allowance")

    end = ls.run_litigation(jid, home=tmp_path / "wr" / jid, seat=_SeatOps(work_kind), make_worker=lambda: None,
                            cap_usd=30.0, envelope=env, run=never)  # fmt: skip
    assert end == "could_not:list_allowance"
    assert work_kind.broker.status(jid)["state"] == "held"


def test_a_run_the_wall_stops_goes_on_at_the_next_sitting(seat, tmp_path) -> None:
    _broker, work_kind, _db = seat
    jid = _waiting(seat)
    env = json.loads((work_kind.queue / f"{jid}.json").read_text())

    def wall(*_a, **_k):
        raise __import__("subprocess").TimeoutExpired("jobs", 1)

    end = ls.run_litigation(jid, home=tmp_path / "wr" / jid, seat=_SeatOps(work_kind), make_worker=lambda: None,
                            cap_usd=30.0, envelope=env, run=wall, deadline=0.0)  # fmt: skip
    assert end == "continue:stages_0"
    assert work_kind.broker.status(jid)["state"] == "running"  # still the workspace's: nothing recorded as an ending


def test_the_model_door_is_the_wrapper_and_an_unknown_one_is_refused(monkeypatch) -> None:
    from document_deliverables.support.wrapper_api import WrapperClient

    monkeypatch.delenv(paid_session.CLIENT_ENV, raising=False)
    assert paid_session.env_client() is None
    monkeypatch.setenv(paid_session.CLIENT_ENV, "wrapper")
    assert isinstance(paid_session.env_client(), WrapperClient)
    monkeypatch.setenv(paid_session.CLIENT_ENV, "a-key-here")
    with pytest.raises(ValueError):
        paid_session.env_client()


# -- the workspace seat's own transport (seat/wire/workspace_seat.py) ---------------------------------------------

_FAKE_CONNECTOR = """
import json, os
class SmokeballApiError(RuntimeError):
    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.status = status
class _C:
    def request(self, method, path, params=None, json=None):
        if path.endswith("/stages"):
            raise SmokeballApiError(404)
        return {"method": method, "path": path, "params": params, "json": json}
    def create_folder(self, mid, name):
        return {"id": "folder-" + name}
    def add_file(self, mid, name, data, folder_id=None):
        open(os.environ["FAKE_SENT"], "a").write(f"{mid}|{folder_id}|{name}|{len(data)}\\n")
        return {"id": "up-1"}
def build_client_from_env():
    return _C()
"""

#: The seat-probe stand-in: ``<slug> <python> -c <code>`` run here, with the fake connector on the path.
_PROBE = """#!/bin/sh
shift
shift
exec "$FAKE_PY" "$@"
"""

#: ``fly ssh console -a <app> --pty=false -C "env -i PATH=... sh -c '<script>'"``: the script run here, its stdin
#: the bytes; ``chown`` a no-op (no hermes user here).
_FLY = """#!/bin/sh
cmd=$(printf '%s' "$7" | sed 's/^env -i PATH=[^ ]* //')
PATH="$FAKE_BIN:$PATH" exec sh -c "$cmd"
"""


def _exe(path: Path, text: str) -> str:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def test_the_workspace_seat_runs_the_connector_on_the_seat_and_places_a_files_bytes_first(tmp_path, monkeypatch):
    pkg = tmp_path / "py" / "smokeball_connector"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "client.py").write_text(_FAKE_CONNECTOR)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _exe(fake_bin / "chown", "#!/bin/sh\nexit 0\n")
    _exe(fake_bin / "fly", _FLY)
    monkeypatch.setenv("PATH", f"{fake_bin}:{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_BIN", str(fake_bin))
    monkeypatch.setenv("FAKE_PY", sys.executable)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "py"))
    monkeypatch.setenv("FAKE_SENT", str(tmp_path / "sent.txt"))
    seat = WorkspaceSeat("example", probe=_exe(tmp_path / "seat-probe.sh", _PROBE))
    got = seat.client.get("/matters", Status="Open", Offset=0)
    assert got == {"method": "GET", "path": "/matters", "params": {"Status": "Open", "Offset": 0}, "json": None}
    assert seat.client.request("PATCH", "/matters/x", json={"a": 1})["json"] == {"a": 1}
    with pytest.raises(RemoteApiError) as caught:
        seat.client.get("/matters/x/stages")
    assert caught.value.status == 404  # stage.read reads the status, as from the connector's own error
    assert seat.create_folder("m-1", "Litigation Status")["id"] == "folder-Litigation Status"
    monkeypatch.chdir(tmp_path)
    assert seat.add_file("m-1", "folder-1", "list.xlsx", b"invented bytes")["id"] == "up-1"
    assert (tmp_path / "sent.txt").read_text() == "m-1|folder-1|list.xlsx|14\n"
    assert not list(
        Path("/tmp").glob("smd-workspace-" + __import__("hashlib").sha256(b"invented bytes").hexdigest()[:16])
    )
    assert seat_mod.open_seat.__doc__ and "workspace" in seat_mod.open_seat.__doc__


def test_a_key_held_on_the_seat_names_the_kind_the_workspace_claims(seat) -> None:
    _broker, work_kind, _db = seat
    jid = _waiting(seat)
    row = work_kind.broker.status(jid)
    assert row["reason"] == f"{HOLD_PREFIX}{KEY}"


# -- the seed before the first list, and never a list from empty state (2026-12-12) ---------------------------


def _never(*_a: Any, **_k: Any) -> Any:
    raise AssertionError("no list runs from empty state")


class _BrokenInputs(_SeatOps):
    """The seat's inputs as a copy that went wrong would give them: ``partial``, two state files lost on the
    way while the seat still counts them all; ``missing``, no state at all; ``empty``, an empty state with no
    count (a seat a release behind, or a reply cut short); ``empty_counted``, an empty state the seat counts."""

    def __init__(self, work_kind: Any, how: str) -> None:
        super().__init__(work_kind)
        self.how = how

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        got = super().__call__(op, args)
        if op != "litigation_inputs" or "state" not in got:
            return got
        if self.how == "partial":
            return {**got, "state": dict(list(got["state"].items())[:-2])}
        if self.how == "missing":
            return {k: v for k, v in got.items() if k not in ("state", "state_count")}
        if self.how == "empty":
            return {**{k: v for k, v in got.items() if k != "state_count"}, "state": {}}
        return {**got, "state": {}}


def _seat_with_state(work_kind: Any, n: int) -> None:
    for i in range(n):
        (Path(work_kind.state_dir) / f"m{i}").mkdir(parents=True, exist_ok=True)
        (Path(work_kind.state_dir) / f"m{i}" / "prior.json").write_text('{"number": "EX-%d"}' % i)


@pytest.mark.parametrize("how", ["failed", "partial", "missing", "empty", "empty_counted"])
def test_a_list_whose_state_did_not_come_over_whole_is_held_and_never_run_from_empty_state(
    seat, tmp_path, monkeypatch, how: str
) -> None:
    broker, work_kind, _db = seat
    _seat_with_state(work_kind, 3)
    jid = _waiting(seat)
    env = json.loads((work_kind.queue / f"{jid}.json").read_text())
    if how == "failed":
        ops: _SeatOps = _SeatOps(work_kind)

        real_lay = ls.lay_files

        def broken(root: Path, files: dict[str, str]) -> None:
            if root.name == "state":  # the state's copy dies part way (a full disk); the settings still lay
                raise OSError(28, "No space left on device")
            real_lay(root, files)

        monkeypatch.setattr(ls, "lay_files", broken)
    else:
        ops = _BrokenInputs(work_kind, how)
    home = tmp_path / "workrunner" / jid
    end = ls.run_litigation(jid, home=home, seat=ops, make_worker=lambda: None, cap_usd=30.0, envelope=env, run=_never)
    assert end == "could_not:state"
    row = broker.litigation._db.read(jid)
    assert row["state"] == "held" and row["reason"].startswith(ls.STATE_NOT_SEEDED)
    st = work_kind._daemon_state(jid)
    assert st["wake"]["pending"] is True and "Outcome: held." in st["wake"]["task"]  # the reply wakes held
    assert "Hold class: smd_finishing." in st["wake"]["task"]  # SMD's to finish, and paged
    assert not (ls.state_dir(home) / ls.SEEDED).exists()  # never taken for the kind's state
    assert "litigation_textcache" not in ops.calls  # nothing else fetched for a list that does not run


def test_the_seed_lays_state_and_paid_text_with_no_task_and_the_first_list_then_asks_for_neither(
    seat, tmp_path, monkeypatch, pricing_path
) -> None:
    _broker, work_kind, _db = seat
    _seat_with_state(work_kind, 2)
    root = tmp_path / "workrunner"
    code, counts = ls.seed(_SeatOps(work_kind), root)
    assert code == 0
    assert counts == {"state_files": 3, "cache": {"files": 1, "pages": 1}}  # m/prior.json, m0, m1; one page
    assert ls.seed(_SeatOps(work_kind), root) == (0, {"state_files": 3, "cache": "already"})
    jid = _waiting(seat)
    env = json.loads((work_kind.queue / f"{jid}.json").read_text())
    ops = _SeatOps(work_kind)
    run = _in_process(_tenant(), ScriptedLit(), pricing_path, monkeypatch)
    end = ls.run_litigation(jid, home=root / jid, seat=ops, make_worker=lambda: None, cap_usd=30.0, envelope=env,
                            run=run, deadline=__import__("time").monotonic() + 3600)  # fmt: skip
    assert end == "delivered"
    assert "litigation_textcache" not in ops.calls and "litigation_state" not in ops.calls


def test_a_seed_whose_state_copy_fails_exits_nonzero_and_marks_nothing(seat, tmp_path) -> None:
    _broker, work_kind, _db = seat

    class _NoState(_SeatOps):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            return {"ok": False, "error": "state_3"} if op == "litigation_state" else super().__call__(op, args)

    code, counts = ls.seed(_NoState(work_kind), tmp_path / "workrunner")
    assert code == 1 and counts["state_files"] is None
    assert not (ls.state_dir(tmp_path / "workrunner" / "seed") / ls.SEEDED).exists()


def test_the_seats_no_task_reads_are_the_workspaces_only(seat) -> None:
    _broker, work_kind, _db = seat
    assert wj.state(work_kind, wj.SEED, by="workrunner")["state_count"] == 1
    with pytest.raises(wj.Refused):
        wj.state(work_kind, wj.SEED, by="someone-else")


def test_every_seat_call_the_workspace_makes_is_a_verb_the_seat_answers(tmp_path, monkeypatch) -> None:
    """The class #4581 missed: a seat call the workspace built with a verb its kind binding did not list raised
    inside the real seat (seat_calls ``RealSeat``) and was swallowed, while the tests' stand-in seat called the
    seat's functions directly. Each op here builds its command line through the binding itself."""
    import contextlib

    from tasks import workspace_take
    from document_deliverables.seat.calls import seat_litigation as sl

    assert set(sl.LITIGATION.verbs) == set(workspace_take.VERBS) | set(wj.EXTRA_VERBS)
    argvs: list[list[str]] = []

    class _Seat(sl.LitigationOps):
        layout = {"TASKS_PYTHON": "/py", "LITIGATION_QUEUE": "/q", "TASKS_RUN": "/run"}
        app = "hermes-example"

        def _root(self, argv: list[str], stdin: bytes = b"") -> Any:
            argvs.append(argv)
            return SimpleNamespace(returncode=0, stdout=b'{"ok": true, "state": {}, "state_count": 0}\n')

        @contextlib.contextmanager
        def _placed(self, path: str, data: bytes, owner: str = "") -> Any:
            yield True

    def fly(argv: list[str], **kw: Any) -> Any:
        argvs.append(argv)
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(sl.subprocess, "run", fly)
    s, task = _Seat(), "01KTJ0BX0000000000000000AA"
    results = [
        s.op_litigation_take(task),
        s.op_litigation_progress(task, "running_1"),
        s.op_litigation_release(task),
        s.op_litigation_end(task, "an_invented_code"),
        s.op_litigation_inputs(task, with_state=True),
        s.op_litigation_allowance(task),
        s.op_litigation_deliver(task, {"verdict": "held"}),
        s.op_litigation_state(),
        s.op_litigation_textcache("seed", str(tmp_path / "store.tar.gz")),
    ]
    assert all(r.get("ok") for r in results), results
    verbs = [a[a.index(sl.LITIGATION.module) + 1] for a in argvs[:-1]]
    assert verbs == ["take", "progress", "release", "end", "inputs", "allowance", "deliver", "state"]
    assert "tasks.litigation.workspace_task textcache seed --by workrunner" in argvs[-1][-1]
