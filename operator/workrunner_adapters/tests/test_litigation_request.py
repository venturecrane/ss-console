"""A litigation list a request asked for, made by the workspace's roles: ``litigation_sitting build`` (the ready-made
run), ``litigation_accept`` (asked on every save) and ``commit`` (the job's closing step, once it is saved). The jobs
runner's own job is stood in for by ``Job``; its real one is run through ``build`` in
runners/jobs/tests/test_litigation_handed_build.py. Every name, id and value here is invented."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tarfile
import threading
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from eight.plumbing import ready_made
from eight.tests.plumbing.fake_seat import MATTER, ROW
from eight.tests.stand import Stand, stand
from workrunner_adapters import litigation_accept, litigation_sitting as ls, seat_calls

__all__ = ["stand"]  # the fixture
OPERATOR = Path(__file__).resolve().parents[2]
ASK = {
    "trigger": "request", "requester": "robin@example.test", "message_ref": "<ask-1@example.test>",
    "request_text": "Litigation list please.", "scope": {"all": True}, "file_to_matter_id": MATTER,
    "file_to_matter_number": "1001", "folder_name": "Lists",
}  # fmt: skip
NAMES = ("Status {day} (Operator {tail}).xlsx", "Status {day} (Operator {tail}) per case.xlsx",
         "Status {day} (Operator {tail}) print.pdf")  # fmt: skip


def names(row: str = ROW, day: str = "2026-01-05") -> list[str]:
    return [n.format(day=day, tail=row[-6:]) for n in NAMES]


def book(words: str) -> bytes:
    """A workbook with hidden data in it, as a real one has: the save takes it out, so the saved bytes differ."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("xl/sharedStrings.xml", f"<sst><si><t>{words}</t></si></sst>")
        z.writestr("docProps/core.xml", "<cp:coreProperties><dc:creator>somebody</dc:creator></cp:coreProperties>")
    return out.getvalue()


class Killed(BaseException):
    """The run's process died here."""


class Seat:
    """The seat's side of a build, each call kept."""

    probe = "/nonexistent/seat-probe.sh"

    def __init__(self, **over: Any) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.over = over  # an op -> what it answers in place of its good answer

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((op, args))
        if op in self.over:
            return self.over[op]
        if op == "litigation_inputs":
            job = {**(args.get("envelope") or ASK), "job_id": args["job"], "kind": "litigation", "slug": "example"}
            return {"ok": True, "job": job, "firm": {}, "allowance": None, "state": {}, "state_count": 0}
        if op == "litigation_textcache":
            tarfile.open(args["dest"], "w:gz").close()
        if op not in ("litigation_progress", "litigation_textcache", "measures", "litigation_take"):
            raise AssertionError(f"a handed request's build never asks the seat for {op}")
        return {"ok": True}

    def told(self) -> list[dict[str, Any]]:
        return [args for op, args in self.calls if op == "litigation_progress"]


class Job:
    """``jobs litigate``'s stand-in: each start ends the next way in ``ends``."""

    def __init__(self, *ends: Any) -> None:
        self.ends, self.seen = list(ends), list[dict[str, str]]()

    def __call__(self, argv: list[str], **kw: Any) -> Any:
        jd = Path(argv[4])
        self.seen.append(kw["env"])
        end = self.ends.pop(0)
        if isinstance(end, BaseException):
            (jd / "data" / "state.json").write_text('{"fetch": {"status": "done"}, "read": {"status": "done"}}')
            raise end
        if end.get("verdict") == "dry_run":
            (jd / "data" / "out").mkdir(exist_ok=True)
            made = names(jd.parent.name)
            for n in made:
                (jd / "data" / "out" / n).write_bytes(book(n) if n.endswith("xlsx") else b"%PDF-1.4 " + n.encode())
            end = {**end, "files": [{"name": n} for n in made]}
        (jd / "verdict.json").write_text(json.dumps(end))
        return SimpleNamespace(stdout="", returncode=0)


GOOD = {"verdict": "dry_run", "matters_total": 12, "matters_reread": 3, "flags_new": 2, "cents": 700}
HELD = {"verdict": "held", "stage": "gates", "reason": "gates: 1 case was never read", "cents": 400}
WALL = subprocess.TimeoutExpired("jobs", 1)


def build(home: Path, *ends: Any, seat: Seat | None = None) -> tuple[int, str]:
    return ls.build(home.name, ASK, home=home, seat=seat or Seat(), run=Job(*ends))


def kept(home: Path) -> dict[str, Any]:
    return json.loads((home / ls.BUILT).read_text())


def handed(home: Path) -> list[dict[str, Any]]:
    """What a Worker that does as it is told hands back."""
    return [{"path": f["path"], "folder_name": f["folder_name"]} for f in kept(home)["files"]]


def judged(home: Path, files: list[dict[str, Any]], envelope: Any = None) -> tuple[int, str]:
    row = {"envelope": {"submitted": ASK} if envelope is None else envelope}
    return litigation_accept.judge(home, row, {"form": "new_document", "message": "Here.", "files": files})


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "workrunner" / ROW


# -- the run -----------------------------------------------------------------------------------------------------------


def test_a_build_makes_the_files_says_each_one_and_neither_files_nor_marks(home: Path) -> None:
    seat, job = Seat(), Job(GOOD)
    code, line = ls.build(ROW, ASK, home=home, seat=seat, run=job)
    assert code == 0 and "\n" not in line
    for f in kept(home)["files"]:
        assert all(str(f[k]) in line for k in ("path", "folder_name", "sha256")) and f["folder_name"] == "Lists"
        assert f["sha256"] == ls.sha256(Path(f["path"]))
    assert [f["name"] for f in kept(home)["files"]] == names()
    assert "matters_total 12" in line and "flags_new 2" in line
    assert job.seen[0]["JOBS_PROOF_RUN"] == "1"  # the job's own stop before it files
    (asked,) = [a for op, a in seat.calls if op == "litigation_inputs"]
    assert asked["dry"] is True and asked["envelope"] == ASK and asked["job"] == ROW
    first, last = seat.told()
    assert seat.calls[0][0] == "litigation_progress" and "cents" not in first  # it opens the list's record
    assert (last["marker"], last["cents"]) == ("built", 700)
    assert last["counts"] == {"matters_total": 12, "matters_reread": 3, "flags_new": 2, "counts": {}}
    assert not (home / ls.DELIVERED).exists() and "marked" not in kept(home)


@pytest.mark.parametrize(
    ("ends", "over", "said", "cents"),
    [
        ([HELD], {}, "1 case was never read", 400),
        ([{"verdict": "failed", "reason": "limit: the cap", "cents": 900}], {}, "limit: the cap", 900),
        ([WALL], {}, "ended without a word", 0),
        ([], {"litigation_inputs": {"ok": False, "error": "inputs_refused"}}, "inputs_refused", None),
        ([], {"litigation_progress": {"ok": False, "error": "x"}}, "did not open", None),
    ],
)
def test_a_build_that_stops_says_why_is_told_to_the_seat_with_its_cost_and_lets_nothing_be_saved(
    home: Path, ends: list[Any], over: dict[str, Any], said: str, cents: int | None
) -> None:
    """FALSIFIER: tell the cost only of a finished build, and the month never counts this one."""
    seat = Seat(**over)
    code, line = build(home, *ends, seat=seat)
    assert code == 1 and said in line and kept(home)["ended"] == "stopped" and kept(home)["files"] == []
    ended = [t for t in seat.told() if "cents" in t]
    assert [(t["marker"], t["cents"], "counts" in t) for t in ended] == ([("stopped", cents, False)] if ends else [])
    made = home / "work.xlsx"
    made.write_bytes(book("by hand"))
    for files in ([{"path": str(made), "folder_name": "Lists"}], []):
        assert judged(home, files) == (3, f"The list was not made. {line}")


def test_a_list_past_the_allowance_starts_nothing_and_says_the_seats_words(home: Path) -> None:
    got = Seat()("litigation_inputs", {"job": ROW})
    seat = Seat(litigation_inputs={**got, "allowance": "list_allowance: 5 of the 5 status lists"})
    code, line = build(home, seat=seat)  # a start of the job would find no ending to give
    assert code == 1 and "5 of the 5" in line and judged(home, [])[0] == 3


def test_a_seat_state_that_did_not_come_whole_is_never_taken_for_none(home: Path) -> None:
    got = Seat()("litigation_inputs", {"job": ROW})
    code, line = build(home, seat=Seat(litigation_inputs={**got, "state_count": 4}))
    assert code == 1 and ls.STATE_NOT_SEEDED in line


def test_a_cost_the_seat_did_not_hear_of_stops_a_list_that_was_made(home: Path) -> None:
    class Deaf(Seat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            return super().__call__(op, args) if "cents" not in args else {"ok": False, "error": "progress_refused"}

    code, line = build(home, GOOD, seat=Deaf())
    assert code == 1 and "what the run cost" in line and judged(home, [])[0] == 3


def test_a_build_killed_as_it_ran_leaves_no_earlier_builds_files_to_hand_back(home: Path) -> None:
    """FALSIFIER: write how a build ended only at its end, and the one before it is saved in its place."""
    assert build(home, GOOD)[0] == 0
    files = handed(home)
    with pytest.raises(Killed):
        build(home, Killed())
    assert judged(home, files)[0] == 3


def test_a_run_cut_short_goes_on_from_its_own_state_and_its_whole_cost_is_told(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: tell the seat what this start added, and a list built in two starts costs the month the last one."""
    spent = iter([0, 500, 500, 1200])
    monkeypatch.setattr(ls, "_cents", lambda _jd, _reported: next(spent))
    seat = Seat()
    (home / "worker-runs").mkdir(parents=True)  # as the run's own money was laid there before its start
    for n, (end, code) in enumerate(((WALL, 1), (GOOD, 0))):
        monkeypatch.setenv("OPS_SIDE_RUN", f"{ROW} litigation-{n}")
        assert build(home, end, seat=seat)[0] == code
    assert [t["marker"] for t in seat.told()] == ["running_0", "stopped", "running_2", "built"]
    assert [t["cents"] for t in seat.told() if "cents" in t] == [500, 1200]
    own = [json.loads((home / "worker-runs" / f"litigation-{n}.json").read_text()) for n in (0, 1)]
    assert own == [{"total_cost_usd": 5.0}, {"total_cost_usd": 7.0}]  # the request pays for each start once


def test_a_verdict_an_earlier_start_left_is_never_this_ones(home: Path) -> None:
    assert build(home, HELD)[0] == 1

    def silent(*_a: Any, **_k: Any) -> Any:
        return SimpleNamespace(stdout="", returncode=9)

    _code, line = ls.build(ROW, ASK, home=home, seat=Seat(), run=silent)
    assert "no_verdict" in line and "never read" not in line


@pytest.mark.parametrize("first", ["build", "queued"])
def test_two_litigation_runs_never_go_at_once_whoever_started_them(tmp_path: Path, first: str) -> None:
    """FALSIFIER: no lock, or one ``build`` alone takes, and both write the lane's state."""
    root, going, went = tmp_path / "workrunner", threading.Event(), list[str]()

    def job(argv: list[str], **kw: Any) -> Any:
        name = Path(argv[4]).parent.name
        went.append(f"{name} begins")
        going.set()
        time.sleep(0.3)
        went.append(f"{name} ends")
        return Job(GOOD if name != "queued" else HELD)(argv, **kw)

    def start(name: str) -> None:
        if name == "queued":
            seat = Seat(litigation_deliver={"ok": True, "state": "held"})
            ls.run_litigation(name, home=root / name, seat=seat, make_worker=lambda: None, cap_usd=1.0,  # type: ignore[arg-type,return-value]
                              envelope=ASK, run=job, deadline=time.monotonic() + 60)  # fmt: skip
        else:
            ls.build(name, ASK, home=root / name, seat=Seat(), run=job)

    one = threading.Thread(target=start, args=(first,))
    one.start()
    assert going.wait(20)
    start("second")
    one.join()
    assert went == [f"{first} begins", f"{first} ends", "second begins", "second ends"]


def test_the_stop_before_filing_is_no_ending_of_a_run_the_seat_queued(tmp_path: Path) -> None:
    """Such a run files for itself: one that stopped before it did is a failure, never a list delivered."""
    seat = Seat(litigation_deliver={"ok": True, "state": "failed"})
    ls.run_litigation("queued", home=tmp_path / "w" / "queued", seat=seat, make_worker=lambda: None, cap_usd=1.0,  # type: ignore[arg-type,return-value]
                      envelope=ASK, run=Job(GOOD), deadline=time.monotonic() + 60)  # fmt: skip
    (told,) = [a["verdict"] for op, a in seat.calls if op == "litigation_deliver"]
    assert told["verdict"] == "failed" and "no_verdict" in told["reason"]


# -- what may be saved -------------------------------------------------------------------------------------------------


def test_only_the_runs_own_files_all_of_them_and_as_they_are_may_be_saved(home: Path) -> None:
    assert build(home, GOOD)[0] == 0
    good = handed(home)
    assert judged(home, good) == (0, "{}") and judged(home, good[::-1]) == (0, "{}")
    copy = home / "work" / Path(good[0]["path"]).name
    copy.parent.mkdir()
    copy.write_bytes(Path(good[0]["path"]).read_bytes())
    assert judged(home, [{**good[0], "path": str(copy)}, *good[1:]]) == (0, "{}")  # the same bytes from its own folder
    copy.write_bytes(book("one cell changed"))
    for wrong in (
        [{**good[0], "path": str(copy)}, *good[1:]],  # edited
        good[:2],  # one short
        [*good, good[0]],  # one too many
        [],  # an answer in its place
        [{**good[0], "folder_name": "Elsewhere"}, *good[1:]],
        [{**good[0], "name": "Mine.xlsx"}, *good[1:]],
        [{**good[0], "file_id": "f-1"}, *good[1:]],  # over a file of the client's
    ):
        code, said = judged(home, wrong)
        assert code == 1 and said.startswith("WRONG: not saved") and good[0]["path"] in said


def test_with_no_run_started_an_answer_may_go_and_a_document_may_not(home: Path) -> None:
    home.mkdir(parents=True)
    made = home / "mine.xlsx"
    made.write_bytes(book("by hand"))
    assert judged(home, []) == (0, "{}")
    code, said = judged(home, [{"path": str(made), "folder_name": "Lists"}])
    assert code == 1 and "none was started" in said


@pytest.mark.parametrize("envelope", [{}, {"lane": "letters"}, {"submitted": None}])
def test_another_kinds_request_is_not_this_runs_to_judge(home: Path, envelope: dict[str, Any]) -> None:
    assert judged(home, [{"path": "/nowhere/letter.docx", "folder_name": "Letters"}], envelope) == (0, "{}")


# -- the closing step --------------------------------------------------------------------------------------------------


def test_a_list_is_marked_once_and_only_after_the_roles_saved_it(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: mark at the build, and a list nobody got is what the next one is compared with."""
    marked: list[str] = []
    monkeypatch.setattr(ls, "_mark", lambda h: marked.append(h.name))
    root, second = home.parent, home.parent / "second"
    assert build(second, GOOD)[0] == 0 and build(home, GOOD)[0] == 0
    ls.commit(root)
    assert marked == []
    for h in (home, second):
        (h / ls.DELIVERED).write_text("{}")
    assert ls.main(["commit", "--seat-app", "x", "--repo", ".", "--home", str(root)]) == 0
    assert marked == ["second", ROW]  # in the order they were built
    assert build(root / "third", GOOD)[0] == 0 and marked == ["second", ROW]


def test_one_that_cannot_be_marked_stops_no_list_and_is_tried_again_at_the_next(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tries: list[str] = []

    def mark(h: Path) -> None:
        tries.append(h.name)
        if len(tries) == 1:
            raise OSError("no room")

    monkeypatch.setattr(ls, "_mark", mark)
    assert build(home, GOOD)[0] == 0
    (home / ls.DELIVERED).write_text("{}")
    for n in (2, 3, 4):
        assert build(home.parent / f"list-{n}", GOOD)[0] == 0
    assert tries == [ROW, ROW] and "not marked: OSError" in capsys.readouterr().err


# -- the command and its settings --------------------------------------------------------------------------------------


def entry(name: str) -> dict[str, Any]:
    spaces = json.loads((OPERATOR / "ops-machine" / "workspaces.json").read_text())["workspaces"].values()
    (got,) = [e for w in spaces for e in w.get("eight", {}).get("ready_made", []) if e["name"] == name]
    return got


@pytest.mark.parametrize("envelope", [{"submitted": ASK}, {"lane": "letters"}, None])
def test_the_command_builds_from_the_envelope_the_seat_settled_and_from_nothing_else(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], envelope: Any
) -> None:
    given: list[Any] = []

    def built(row: str, env: dict[str, Any], *, home: Path, seat: Any) -> tuple[int, str]:
        given.append((row, env, home))
        return 0, "made"

    monkeypatch.setattr(ls, "build", built)
    monkeypatch.setattr(
        seat_calls.RealSeat, "__call__", lambda _s, op, args: {"ok": True, "row": {"envelope": envelope}}
    )
    words = entry("litigation")["start"][3:]
    fill = {"row": ROW, "seat_app": "hermes-example", "repo": str(OPERATOR.parent), "home_root": str(home.parent)}
    code = ls.main([w.format(**fill) for w in words])
    if envelope == {"submitted": ASK}:
        assert code == 0 and given == [(ROW, ASK, home)] and capsys.readouterr().out == "made\n"
    else:
        assert code == 1 and not given and "Nothing was started" in capsys.readouterr().out


# -- a whole request, by the settings' own entry -----------------------------------------------------------------------


def asked_for(stand: Stand) -> None:
    path = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}  # what the workspace has installed
    stand.patch.setattr(ready_made, "_env", lambda _settings: path)
    stand.settings["ready_made"] = [entry("litigation")]
    stand.seat.rows[ROW]["envelope"] = {"lane": "litigation", "submitted": ASK}


def test_the_three_files_are_saved_once_beside_last_weeks_and_one_reply_goes(stand: Stand) -> None:
    """Their names differ from last week's by a date and a row alone. FALSIFIER: read them as later drafts, and this
    week's list is a new version of last week's."""
    asked_for(stand)
    stand.seat.matters[MATTER]["folders"]["lists"] = {"name": "Lists", "parent": ""}
    old = names("01HZZZZZZZZZZZZZZZZZOLDROW", "2025-12-29")
    for n in old:
        stand.seat.add_file(n, book(n), folder="lists")
    before = stand.seat.files()

    def works() -> None:
        assert build(stand.row_home, GOOD)[0] == 0
        stand.back("new_document", "The list is in the Lists folder.", *handed(stand.row_home))

    stand.does["worker"] = works
    assert stand.go() == "filed" and stand.sent() == ["send_file"] * 3
    assert stand.replies() == ["The list is in the Lists folder."]
    now = stand.seat.files()
    assert now[:3] == before and [(f["name"], f["folder"]) for f in now[3:]] == [(n, "lists") for n in names()]
    assert stand.go() == "filed" and len(stand.replies()) == 1 and len(stand.sent()) == 3


def test_a_changed_file_is_put_back_by_the_worker_and_one_that_stays_changed_is_smds(stand: Stand) -> None:
    asked_for(stand)

    def works(edited: bool) -> Any:
        def run() -> None:
            if not (stand.row_home / ls.BUILT).exists():
                assert build(stand.row_home, GOOD)[0] == 0
            files = handed(stand.row_home)
            if edited:
                files[0]["path"] = stand.work("Status.xlsx")
            stand.back("new_document", "Here.", *files)

        return run

    stand.does |= {"worker": works(True), "fix refused": works(True)}
    how = stand.smds()
    assert "not_accepted_by_litigation" in how and stand.sent() == []
    assert "not what the run made" in stand.given("fix refused")


def test_a_list_the_checks_refused_goes_to_smd_once_and_the_client_is_told_nothing(stand: Stand) -> None:
    asked_for(stand)

    def works() -> None:
        for _ in range(2):  # started once more, as the run's description says
            assert build(stand.row_home, HELD)[0] == 1
        path = stand.work("Status.xlsx")
        stand.back("new_document", "Here.", {"path": path, "folder_name": "Lists"})

    stand.does["worker"] = works
    assert "not_accepted_by_litigation" in stand.smds()
    assert stand.sent() == [] and "1 case was never read" in stand.told() and "fix refused" not in stand.steps()
