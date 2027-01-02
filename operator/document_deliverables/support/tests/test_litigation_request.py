"""A litigation list a request asked for, made by the workspace's roles: ``litigation_sitting build`` (the ready-made
run), ``litigation_accept`` (asked on every save) and ``commit`` (the task's closing step, once it is saved). The
runner's own task is stood in for by ``Job``; its real one is run through ``build`` in
runners/tasks/tests/test_litigation_handed_build.py. Every name, id and value here is invented."""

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

from document_deliverables.coordinator import ready_made
from document_deliverables.tests.plumbing.fake_seat import MATTER, ROW
from document_deliverables.tests.stand import Stand, stand
from document_deliverables.support import litigation_accept, litigation_sitting as ls
from document_deliverables.seat.calls import seat_calls

__all__ = ["stand"]  # the fixture
OPERATOR = Path(__file__).resolve().parents[3]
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
            task = {**(args.get("envelope") or ASK), "task_id": args["task"], "kind": "litigation", "slug": "example"}
            return {"ok": True, "task": task, "firm": {}, "allowance": None, "state": {}, "state_count": 0}
        if op == "litigation_textcache":
            tarfile.open(args["dest"], "w:gz").close()
        if op not in ("litigation_progress", "litigation_textcache", "measures", "litigation_take"):
            raise AssertionError(f"a handed request's build never asks the seat for {op}")
        return {"ok": True}

    def told(self) -> list[dict[str, Any]]:
        return [args for op, args in self.calls if op == "litigation_progress"]


class Task:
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
            made = names(jd.name)
            for n in made:
                (jd / "data" / "out" / n).write_bytes(book(n) if n.endswith("xlsx") else b"%PDF-1.4 " + n.encode())
            end = {**end, "files": [{"name": n} for n in made]}
        (jd / "verdict.json").write_text(json.dumps(end))
        return SimpleNamespace(stdout="", returncode=0)


GOOD = {"verdict": "dry_run", "matters_total": 12, "matters_reread": 3, "flags_new": 2, "cents": 700}
HELD = {"verdict": "held", "stage": "gates", "reason": "gates: 1 case was never read", "cents": 400}
WALL = subprocess.TimeoutExpired("jobs", 1)


def build(home: Path, *ends: Any, seat: Seat | None = None) -> tuple[int, str]:
    return ls.build(block(home.name), home=home, seat=seat or Seat(), run=Task(*ends))


def block(*ids: str, **over: Any) -> list[dict[str, Any]]:
    return [task(i, **over) for i in ids]


def task(
    name: str, work_kind: str = "litigation", matter: str = MATTER, envelope: Any = None, **over: Any
) -> dict[str, Any]:
    env = {**ASK, **over} if envelope is None else envelope
    return {"id": name, "work_kind": work_kind, "matter_id": matter, "envelope": env}


def kept(home: Path, name: str = "") -> dict[str, Any]:
    return json.loads((home / ls.BUILT).read_text())[name or home.name]


def handed(home: Path) -> list[dict[str, Any]]:
    """What a Worker that does as it is told hands back."""
    return [{"path": f["path"], "folder_name": f["folder_name"]} for f in kept(home)["files"]]


def judged(
    home: Path, files: list[dict[str, Any]], envelope: Any = None, matter: str = MATTER, **more: Any
) -> tuple[int, str]:
    """On a request kept as one piece of work, where ``envelope`` holds no tasks."""
    row = {"matter_id": matter, "envelope": {"submitted": block(home.name)} if envelope is None else envelope}
    return litigation_accept.judge(home, row, {"form": "new_document", "message": "Here.", "files": files, **more})


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "workrunner" / ROW


# -- the run -----------------------------------------------------------------------------------------------------------


def test_a_build_makes_the_files_says_each_one_and_neither_files_nor_marks(home: Path) -> None:
    seat, task = Seat(), Task(GOOD)
    code, line = ls.build(block(ROW), home=home, seat=seat, run=task)
    assert code == 0 and "\n" not in line
    for f in kept(home)["files"]:
        assert all(str(f[k]) in line for k in ("path", "folder_name", "sha256")) and f["folder_name"] == "Lists"
        assert f["sha256"] == ls.sha256(Path(f["path"]))
    assert [f["name"] for f in kept(home)["files"]] == names()
    assert "matters_total 12" in line and "flags_new 2" in line
    assert task.seen[0]["TASKS_PROOF_RUN"] == "1"  # the task's own stop before it files
    (asked,) = [a for op, a in seat.calls if op == "litigation_inputs"]
    assert asked["dry"] is True and asked["envelope"] == ASK and asked["task"] == ROW
    first, copied, last = seat.told()
    asked_at = [op for op, _a in seat.calls]
    assert asked_at.index("litigation_textcache") < asked_at.index("litigation_progress", 1) and "cents" not in copied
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
    last = seat.told()[-1]  # whatever stopped it: it holds no place in the month's allowance
    assert (last["marker"], last.get("cents"), "counts" in last) == ("stopped", cents, False)
    made = home / "work.xlsx"
    made.write_bytes(book("by hand"))
    for files in ([{"path": str(made), "folder_name": "Lists"}], []):
        assert judged(home, files) == (3, f"The list was not made. {line}")


def test_a_list_past_the_allowance_starts_nothing_and_says_the_seats_words(home: Path) -> None:
    got = Seat()("litigation_inputs", {"task": ROW})
    seat = Seat(litigation_inputs={**got, "allowance": "list_allowance: 5 of the 5 status lists"})
    code, line = build(home, seat=seat)  # a start of the task would find no ending to give
    assert code == 1 and "5 of the 5" in line and judged(home, [])[0] == 3


def test_a_seat_state_that_did_not_come_whole_is_never_taken_for_none(home: Path) -> None:
    got = Seat()("litigation_inputs", {"task": ROW})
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
    assert [t["marker"] for t in seat.told()] == [
        "running_0",
        "running_0",
        "stopped",
        "running_2",
        "running_2",
        "built",
    ]
    assert [t["cents"] for t in seat.told() if "cents" in t] == [500, 1200]
    own = [json.loads((home / "worker-runs" / f"litigation-{n}.json").read_text()) for n in (0, 1)]
    assert own == [{"total_cost_usd": 5.0}, {"total_cost_usd": 7.0}]  # the request pays for each start once


def test_a_verdict_an_earlier_start_left_is_never_this_ones(home: Path) -> None:
    assert build(home, HELD)[0] == 1

    def silent(*_a: Any, **_k: Any) -> Any:
        return SimpleNamespace(stdout="", returncode=9)

    _code, line = ls.build(block(ROW), home=home, seat=Seat(), run=silent)
    assert "no_verdict" in line and "never read" not in line


@pytest.mark.parametrize("first", ["build", "queued"])
def test_two_litigation_runs_never_go_at_once_whoever_started_them(tmp_path: Path, first: str) -> None:
    """FALSIFIER: no lock, or one ``build`` alone takes, and both write the kind's state."""
    root, going, went = tmp_path / "workrunner", threading.Event(), list[str]()

    def task(argv: list[str], **kw: Any) -> Any:
        name = next(p.name for p in Path(argv[4]).parents if p.parent == root)
        went.append(f"{name} begins")
        going.set()
        time.sleep(0.3)
        went.append(f"{name} ends")
        return Task(GOOD if name != "queued" else HELD)(argv, **kw)

    def start(name: str) -> None:
        if name == "queued":
            seat = Seat(litigation_deliver={"ok": True, "state": "held"})
            ls.run_litigation(name, home=root / name, seat=seat, make_worker=lambda: None, cap_usd=1.0,  # type: ignore[arg-type,return-value]
                              envelope=ASK, run=task, deadline=time.monotonic() + 60)  # fmt: skip
        else:
            ls.build(block(name), home=root / name, seat=Seat(), run=task)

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
                      envelope=ASK, run=Task(GOOD), deadline=time.monotonic() + 60)  # fmt: skip
    (told,) = [a["verdict"] for op, a in seat.calls if op == "litigation_deliver"]
    assert told["verdict"] == "failed" and "no_verdict" in told["reason"]


# -- what may be saved -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("held", "ok"), [("submitted", (0, "{}")), ("tasks", (0, json.dumps({"built": [ROW]})))])
def test_only_the_runs_own_files_all_of_them_and_as_they_are_may_be_saved(home: Path, held: str, ok: Any) -> None:
    assert build(home, GOOD)[0] == 0
    good, env = handed(home), {held: block(ROW)}
    assert judged(home, good, env) == ok and judged(home, good[::-1], env) == ok
    copy = home / "work" / Path(good[0]["path"]).name
    copy.parent.mkdir()
    copy.write_bytes(Path(good[0]["path"]).read_bytes())
    assert judged(home, [{**good[0], "path": str(copy)}, *good[1:]], env) == ok  # the same bytes from its own folder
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
        code, said = judged(home, wrong, env)
        assert code == 1 and said.startswith("WRONG: not saved") and good[0]["path"] in said


def test_with_no_run_started_nothing_goes_out_for_it(home: Path) -> None:
    home.mkdir(parents=True)
    made = home / "mine.xlsx"
    made.write_bytes(book("by hand"))
    for files in ([], [{"path": str(made), "folder_name": "Lists"}]):
        code, said = judged(home, files)
        assert code == 1 and "its ready-made run: start it" in said


TWO = "01HZZZZZZZZZZZZZZZZZTWOROW"


def two(home: Path, *ends: Any, seat: Seat | None = None) -> tuple[int, str, dict[str, Any]]:
    """One email that asked for two lists, in two folders."""
    asked = [*block(ROW), *block(TWO, folder_name="Dates")]
    code, line = ls.build(asked, home=home, seat=seat or Seat(), run=Task(*ends))
    return code, line, {"work_kind": "litigation", "tasks": asked}


def both(home: Path) -> list[dict[str, Any]]:
    keys = ("path", "folder_name", "task")
    return [{k: f[k] for k in keys} for i in (ROW, TWO) for f in kept(home, i)["files"]]


def test_each_list_of_one_email_is_built_once_and_tells_its_own_cost_and_counts(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: build the first alone, or tell one row the cost of both."""
    monkeypatch.setenv("OPS_SIDE_RUN", f"{ROW} litigation-1")
    (home / "worker-runs").mkdir(parents=True)
    seat = Seat()
    code, line, _env = two(home, GOOD, {**GOOD, "cents": 90, "matters_total": 4}, seat=seat)
    assert code == 0 and "\n" not in line and all(f["path"] in line for f in both(home)) and len(both(home)) == 6
    told = [(t["task"], t["cents"], t["counts"]["matters_total"]) for t in seat.told() if "cents" in t]
    assert told == [(ROW, 700, 12), (TWO, 90, 4)]
    asked = [(a["task"], a["envelope"]["folder_name"]) for op, a in seat.calls if op == "litigation_inputs"]
    assert asked == [(ROW, "Lists"), (TWO, "Dates")]
    own = json.loads((home / "worker-runs" / "litigation-1.json").read_text())
    assert own == {"total_cost_usd": 7.9}  # the request pays for both


def memo_for(home: Path, task: str = "MEMO") -> dict[str, Any]:
    path = home / "memo.docx"
    path.write_bytes(b"a memo asked for in the same email")
    return {"path": str(path), "folder_name": "Memos", "task": task}


def beside_a_memo(*lists: dict[str, Any]) -> dict[str, Any]:
    return {"work_kind": "", "tasks": [task("MEMO", "", "matter-2", {}), *lists]}


def test_a_request_kept_as_one_piece_of_work_is_its_lists_and_nothing_else(home: Path) -> None:
    """FALSIFIER: judge the first list alone, and the second is never missed; or let a memo through, onto the matter the
    lists are kept on."""
    env = {"work_kind": "litigation", "submitted": two(home, GOOD, GOOD)[2]["tasks"]}
    files, memo = both(home), memo_for(home)
    assert judged(home, files, env) == (0, "{}")
    for wrong in (files[:3], files[3:], [memo], [], files[:5], [*files, memo]):
        code, said = judged(home, wrong, env)
        assert code == 1 and all(f["path"] in said for f in files)
    assert judged(home, files, {"submitted": [*env["submitted"], *block("UNBUILT")]})[0] == 1  # one never built
    for matter in ("matter-2", ""):
        code, said = judged(home, files, env, matter=matter)
        assert code == 3 and "another matter" in said


@pytest.mark.parametrize("ends", [(HELD, GOOD), (GOOD, HELD), (HELD, HELD)])
def test_there_one_list_that_stopped_is_smds_whatever_is_handed_back(home: Path, ends: tuple[Any, Any]) -> None:
    """The seat keeps no word of which list was made, so nobody would be told of the other. FALSIFIER: pass the list that
    finished, or a paper beside the one that stopped."""
    env = {"work_kind": "litigation", "submitted": two(home, *ends)[2]["tasks"]}
    paper = {"attach": [{"file_id": "f-1", "task": ROW}]}
    for files, more in ((both(home), {}), ([], {}), ([], paper), (both(home), paper), ([memo_for(home)], {})):
        code, said = judged(home, files, env, **more)
        assert code == 3 and "never read" in said and "Built and checked" not in said


def test_every_list_asked_for_is_handed_back_and_other_work_beside_it_is_not_judged_here(home: Path) -> None:
    """FALSIFIER: judge the first list alone, and the second is never missed; or refuse the memo beside them."""
    _code, _line, env = two(home, GOOD, GOOD)
    files = both(home)
    ok = (0, json.dumps({"built": [ROW, TWO]}))
    assert judged(home, files, env) == ok
    for wrong in (files[:3], files[3:], [], files[:5], [*files, {**files[0], "task": TWO}]):
        assert judged(home, wrong, env)[0] == 1
    env = beside_a_memo(*env["tasks"])
    memo = memo_for(home)
    assert judged(home, [memo, *files], env) == ok and judged(home, [*files, memo], env, matter="matter-2") == ok
    for wrong in ([memo], [memo, *files[:5]], [{**memo, "task": TWO}, *files]):  # a list left out, short, or added to
        code, said = judged(home, wrong, env)
        assert code == 1 and files[3]["path"] in said
    env["tasks"].append(task("UNBUILT"))
    assert "start it" in judged(home, [memo, *files], env)[1]  # one never built


@pytest.mark.parametrize("ends", [(HELD, GOOD), (GOOD, HELD)])
def test_a_list_that_stopped_holds_back_no_other_work_and_nothing_goes_out_as_it(
    home: Path, ends: tuple[Any, Any]
) -> None:
    code, line, env = two(home, *ends)
    good, held = (TWO, ROW) if ends[0] is HELD else (ROW, TWO)
    assert code == 1 and "never read" in line and len(both(home)) == 3
    for files, envelope in ((both(home), env), ([memo_for(home), *both(home)], beside_a_memo(*env["tasks"]))):
        assert judged(home, files, envelope) == (0, json.dumps({"built": [good]}))
        code, said = judged(home, [*files, {**both(home)[0], "task": held}], envelope)
        assert code == 1 and f"Task {held}: Stopped" in said
    alone = beside_a_memo(*(t for t in env["tasks"] if t["id"] == held))
    for files in ([memo_for(home)], []):  # the memo, or a reply in words, which says the list was not made
        assert judged(home, files, alone) == (0, json.dumps({"built": []}))


@pytest.mark.parametrize("ends", [(HELD, GOOD), (GOOD, GOOD), (HELD, HELD)])
def test_a_paper_never_stands_for_a_list(home: Path, ends: tuple[Any, Any]) -> None:
    """FALSIFIER: look at files alone, and the seat takes a paper named for a stopped list as the list."""
    env, files = beside_a_memo(*two(home, *ends)[2]["tasks"]), both(home)
    for named in (ROW, TWO):
        code, said = judged(home, files, env, attach=[{"file_id": "f-1", "task": named}])
        assert code == 1 and "a paper is never a litigation list" in said
    assert judged(home, files, env, attach=[{"file_id": "f-1", "task": "MEMO"}])[0] == 0


@pytest.mark.parametrize("more", [{}, {"attach": [{"file_id": "f-1"}]}, {"form": "answer"}])
def test_a_request_for_lists_alone_that_all_stopped_is_smds(home: Path, more: dict[str, Any]) -> None:
    env = two(home, HELD, HELD)[2]
    code, said = judged(home, [], env, **more)
    assert code == 3 and said.count("never read") == 2
    code, said = judged(home, [], {"tasks": env["tasks"][:1]}, **more)
    assert code == 3 and said.count("never read") == 1


def test_each_list_of_one_email_is_marked_and_one_that_failed_is_tried_again_alone(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marked: list[str] = []

    def mark(_home: Path, jd: Path) -> None:
        marked.append(jd.name)
        if marked == [ROW]:
            raise OSError("no room")

    monkeypatch.setattr(ls, "_mark", mark)
    two(home, GOOD, GOOD)
    (home / ls.DELIVERED).write_text("{}")
    for _ in range(3):
        ls.commit(home.parent)
    assert marked == [ROW, TWO, ROW]


def test_a_list_the_seat_never_settled_is_smds_whatever_is_handed_back(home: Path) -> None:
    """FALSIFIER: pass it as another kind's, and a list made by hand goes out unchecked."""
    for files in ([], [{"path": "/nowhere/list.xlsx", "folder_name": "Lists"}]):
        code, said = judged(home, files, {"work_kind": "litigation"})
        assert code == 3 and "settled none" in said and "\n" not in said


@pytest.mark.parametrize("envelope", [{}, {"work_kind": "letters"}, {"work_kind": "letters", "submitted": []}])
def test_another_kinds_request_is_not_this_runs_to_judge(home: Path, envelope: dict[str, Any]) -> None:
    assert judged(home, [{"path": "/nowhere/letter.docx", "folder_name": "Letters"}], envelope) == (0, "{}")


# -- the closing step --------------------------------------------------------------------------------------------------


def test_a_list_is_marked_once_and_only_after_the_roles_saved_it(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: mark at the build, and a list nobody got is what the next one is compared with."""
    marked: list[str] = []
    monkeypatch.setattr(ls, "_mark", lambda h, _jd: marked.append(h.name))
    root, second = home.parent, home.parent / "second"
    assert build(second, GOOD)[0] == 0 and build(home, GOOD)[0] == 0
    ls.commit(root)
    assert marked == []
    for h in (home, second):
        (h / ls.DELIVERED).write_text("{}")
    assert ls.main(["commit", "--seat-app", "x", "--repo", ".", "--home", str(root)]) == 0
    assert marked == ["second", ROW]  # in the order they were built
    assert build(root / "third", GOOD)[0] == 0 and marked == ["second", ROW]


@pytest.mark.parametrize(
    ("files", "marks"),
    [([{"task": ROW}], [ROW]), ([{"task": "MEMO"}], []), ([], []), ([{"task": "MEMO"}, {"task": TWO}], [TWO]),
     ([{"name": "saved before files named their task"}], [ROW, TWO])],
)  # fmt: skip
def test_a_list_built_and_not_handed_back_is_not_what_the_next_one_is_compared_with(
    home: Path, monkeypatch: pytest.MonkeyPatch, files: list[dict[str, Any]], marks: list[str]
) -> None:
    """FALSIFIER: mark every finished list of a request that was delivered."""
    marked: list[str] = []
    monkeypatch.setattr(ls, "_mark", lambda _home, jd: marked.append(jd.name))
    assert two(home, GOOD, GOOD)[0] == 0
    (home / ls.save.SENT).parent.mkdir(parents=True, exist_ok=True)
    (home / ls.save.SENT).write_text(json.dumps({"owed_id": ROW, "files": files}))
    (home / ls.DELIVERED).write_text("{}")
    ls.commit(home.parent)
    assert marked == marks


def test_one_that_cannot_be_marked_stops_no_list_and_is_tried_again_at_the_next(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tries: list[str] = []

    def mark(h: Path, _jd: Path) -> None:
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


@pytest.mark.parametrize(
    "envelope", [{"submitted": block(ROW, "B")}, {"tasks": block(ROW, "B")}, {"work_kind": "letters"}, None]
)
def test_the_command_builds_from_the_envelopes_the_seat_settled_and_from_nothing_else(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], envelope: Any
) -> None:
    given: list[Any] = []

    def built(blocks: list[Any], *, home: Path, seat: Any) -> tuple[int, str]:
        given.append((blocks, home))
        return 0, "made"

    monkeypatch.setattr(ls, "build", built)
    monkeypatch.setattr(
        seat_calls.RealSeat, "__call__", lambda _s, op, args: {"ok": True, "row": {"envelope": envelope}}
    )
    words = entry("litigation")["start"][3:]
    fill = {"row": ROW, "seat_app": "hermes-example", "repo": str(OPERATOR.parent), "home_root": str(home.parent)}
    code = ls.main([w.format(**fill) for w in words])
    if asked := (envelope or {}).get("tasks") or (envelope or {}).get("submitted"):
        assert code == 0 and given == [(asked, home)] and capsys.readouterr().out == "made\n"
    else:
        assert code == 1 and not given and "Nothing was started" in capsys.readouterr().out


# -- a whole request, by the settings' own entry -----------------------------------------------------------------------


def asked_for(stand: Stand) -> None:
    path = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}  # what the workspace has installed
    stand.patch.setattr(ready_made, "_there", lambda _settings, **more: {"env": path | more, "cwd": OPERATOR})
    stand.settings["ready_made"] = [entry("litigation")]
    stand.seat.rows[ROW]["envelope"] = {"work_kind": "litigation", "submitted": block(ROW)}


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
