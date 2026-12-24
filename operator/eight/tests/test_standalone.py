"""The standalone route end to end: taken by take.py, stand-ins for the agents, and both of its doors real
(``plumbing.seat.RealSeat`` and today's ``seat_calls.RealSeat``) over one fake wire to one fake seat. Every value is
invented."""

from __future__ import annotations

import json
import shlex
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from records_contract import first_copy

from workrunner_adapters import prepare_reads, result_bar, result_check, revision_base, row_tools, seat_calls
from workrunner_adapters.tests import test_result_bar as bar

from eight import agents, coordinator, finish, standalone, tool
from eight.plumbing import CASE_FILES, LISTING, cost, files, ready_made, take, thread
from eight.plumbing import seat as plumbing_seat
from eight.record import Place, Record
from eight.tests.plumbing.fake_seat import MATTER, ROW, FakeSeat, sha

REPO, APP = Path(__file__).resolve().parents[3], "hermes-one"
#: The broker's verb -> the call it is, and its words in order.
VERBS = {"row": ("handover_row", "owed_id"), "mail": ("handover_mail", "owed_id"),
         "answered": ("handover_answered", "owed_id reclaim"), "stage": ("handover_stage", "owed_id"),
         "end": ("handover_end", "owed_id code"), "answers": ("answer_thread", "request_ref since")}  # fmt: skip
SUBPROCESS_RUN = subprocess.run


class Wire:
    """``fly ssh console`` to the fake seat: a real command line in, the broker's one line of answer out."""

    def __init__(self, seat: FakeSeat) -> None:
        self.seat, self.placed, self.verbs = seat, dict[str, bytes](), list[str]()

    def run(self, argv: list[str], **kw: Any) -> subprocess.CompletedProcess[Any]:
        assert argv[:5] == ["fly", "ssh", "console", "-a", APP], f"nothing but the seat may be reached: {argv[:5]}"
        words = shlex.split(argv[-1])
        if "umask 077" in argv[-1]:
            path = next(w for w in shlex.split(words[-1].replace(";", " ")) if w.startswith("/tmp/"))
            self.placed[path] = kw["input"]
        elif "rm" in words:
            self.placed.pop(words[-1])
        else:
            return subprocess.CompletedProcess(argv, 0, b"@@SEAT@@" + json.dumps(self._ask(words)).encode(), b"")
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    def _ask(self, words: list[str]) -> dict[str, Any]:
        verb, *given = words[words.index("jobs.handover_seat") + 1 :]
        self.verbs.append(verb)
        if verb == "deliver":
            return self.seat.call("handover_deliver", record=json.loads(self.placed[given[0]]))
        op, takes = VERBS[verb]
        return self.seat.call(op, **{k: v == "reclaim" or v for k, v in zip(takes.split(), given, strict=False)})


class Stand:
    """One request on a workspace whose switch says ``standalone``, or true: the route before it."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch, switch: str | bool = take.STANDALONE) -> None:
        self.seat, self.home, self.repo = FakeSeat(), root / "home", root / "repo"
        for d in ("inbox", "outbox", "logs", f"workrunner/{ROW}"):
            (self.home / d).mkdir(parents=True)
        self.row_home = self.home / "workrunner" / ROW
        (self.home / "inbox" / f"task-monitor-20260105T100000-{ROW}.md").write_text("A request.\n")
        layout = Path("operator") / "templates" / "_seat-layout.generated.sh"
        (self.repo / layout).parent.mkdir(parents=True)
        shutil.copy(REPO / layout, self.repo / layout)
        spaces = self.repo / "operator" / "ops-machine" / "workspaces.json"
        spaces.parent.mkdir(parents=True)
        monitor = {"lead": True, "model": "model-x", "eight": switch}
        spaces.write_text(json.dumps({"workspaces": {"x": {"seat_app": APP, "monitor": monitor}}}))
        monkeypatch.setenv("HOME", str(self.home))
        monkeypatch.setenv("OPS_WORKSPACE_SLUG", "x")
        monkeypatch.setenv("FLY_API_TOKEN", "invented")
        for name in ("OPS_HC_URL", "OPS_REHEARSAL_CASE"):
            monkeypatch.delenv(name, raising=False)
        self.wire = Wire(self.seat)
        monkeypatch.setattr(subprocess, "run", self.wire.run)
        monkeypatch.setattr(agents, "launch", self.launch)
        self.settings = {"repo": str(self.repo), "seat_app": APP, "ready_made": [], "limit_usd": 50.0}
        monkeypatch.setattr(standalone.cost, "settings", lambda _repo, _app: self.settings)
        self.place = Place(self.repo, APP, "model-x", self.home)
        door = plumbing_seat.open_seat(APP, self.repo, self.row_home)
        if switch is True:
            (self.row_home / cost.LIMIT).write_text("50.00\n")
        else:
            assert take.take(door, self.row_home, self.settings) == take.TAKEN
        self.does: dict[str, Callable[[], None]] = {}
        self.ran: list[tuple[str, str]] = []

    @property
    def rec(self) -> Record:
        return Record(self.place, ROW)

    def launch(self, _place: Place, settings: Path, message: str, _usd: float, _sid: str, out: Path, *_a: Any) -> None:
        assert settings == coordinator.route_of(self.rec.route).agent_settings(self.repo)
        step = self.rec.state["step"]
        self.ran.append((step, message))
        page = next(p for p in ("lead", "worker", "checker") if f"pages/{p}.md" in message)
        if step in self.does:
            self.does[step]()
        said = {"lead": "1. Do it.\nLEAD: PLAN", "worker": "Done.", "checker": "Good.\nVERDICT: RIGHT"}[page]
        out.write_text(json.dumps({"total_cost_usd": 0.01, "result": said, "is_error": False}) + "\n")

    def back(self, form: str, message: str, *made: dict[str, Any]) -> None:
        (self.rec.work / "result.json").write_text(json.dumps({"form": form, "message": message, "files": [*made]}))

    def go(self) -> str:
        """The Coordinator as its command starts it: the route from the record, its seat opened by the route."""
        rec = self.rec
        assert rec.take()
        try:
            seat = coordinator.route_of(rec.route).open_seat(rec)
            return coordinator.Coordinator(rec, seat, sleep=lambda _s: None).run()
        finally:
            rec.drop()

    def fetch(self, fid: str) -> Path:
        """An agent's ``fetch``, its download left out: the bytes come from the fake seat itself."""
        if not self.rec.route:
            assert row_tools.fetch(self.seat, self.row_home, {"matter_id": MATTER}, [fid]) == "1 failed 0"
            (path,) = (self.row_home / CASE_FILES).glob(f"{fid} *")
            return path
        row = thread.still_ours(self.seat, self.row_home)
        assert not isinstance(row, str) and files.fetch(self.seat, self.row_home, row, [fid], lambda _line: None)
        path = files.fetched(self.row_home, fid)
        assert path is not None
        return path


@pytest.fixture
def stand(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Stand:
    return Stand(tmp_path, monkeypatch)


# -- a reply with no document ------------------------------------------------------------------------------------------


def test_a_reply_with_no_document_goes_out_once_through_both_real_doors(stand: Stand) -> None:
    laid = stand.row_home / "inputs" / "request"
    stand.does["lead"] = lambda: laid.stat() and None  # laid out by code before the Lead starts
    stand.does["worker"] = lambda: stand.back("answer", "The answer is four.")
    route = coordinator.route_of(stand.rec.route)
    assert route is standalone.Route
    reads, call = route.open_seat(stand.rec)
    assert type(reads) is plumbing_seat.RealSeat and type(call) is seat_calls.RealSeat

    assert stand.go() == "filed"

    assert [step for step, _m in stand.ran] == ["lead", "worker", "checker"]
    assert all("-m eight.tool" in m and "workrunner_adapters.row_tools" not in m for _s, m in stand.ran)
    assert stand.wire.verbs.count("deliver") == 1 and len(stand.seat.deliveries) == 1
    assert [r["message"] for r in stand.seat.replies] == ["The answer is four."]
    assert not list((stand.home / "inbox").glob("task-*")) and not stand.wire.placed
    assert not list((stand.home / "inbox").glob("pending-*"))
    assert stand.row_home.name not in stand.place.open_rows()  # closed: the next look finds nothing to do


def test_an_email_after_the_lead_read_sends_it_back_to_the_lead_before_the_one_reply(stand: Stand) -> None:
    def works() -> None:
        stand.back("answer", "The answer is four.")
        if len(stand.seat.mail["conv-1"]) == 1:
            stand.seat.mail["conv-1"].append(stand.seat.message("late", "And five?", "2026-01-05T11:30:00.000Z"))

    stand.does["worker"] = works
    stand.does["worker again"] = lambda: stand.back("answer", "Four, and five.")
    assert stand.go() == "filed"
    assert "lead again" in [step for step, _m in stand.ran]
    assert [r["message"] for r in stand.seat.replies] == ["Four, and five."]


# -- the money ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("unread", [False, True])
def test_a_request_may_cost_what_its_conversation_has_left_as_on_the_route_before(stand: Stand, unread: bool) -> None:
    """An earlier request of the conversation spent 120 of its 200."""
    earlier = stand.home / "workrunner" / f"{ROW[:-1]}2"
    lead = prepare_reads._lead(stand.row_home)
    (earlier / cost.RUNS).mkdir(parents=True)
    (earlier / cost.RUNS / "recipe-1.json").write_text('{"total_cost_usd": 120}')
    lead.mkdir(parents=True)
    (lead / "cap").write_text("200")
    (lead / "homes").write_text(str(earlier))
    if unread:
        (lead / "spend-unread").touch()
    (stand.row_home / cost.LIMIT).write_text("200.00\n")
    had = prepare_reads.conversation_left(stand.row_home)  # what the route before it halves
    got = standalone.Route(stand.rec, (stand.seat, finish.Route.open_seat(stand.rec))).reserve(agents.LEAST_USD)
    assert had == (0 if unread else 80) and float((stand.row_home / cost.LIMIT).read_text()) == had
    assert got is None if unread else got is not None and got[1] == 40
    assert cost.left(stand.row_home) == had / 2  # what a ready-made run may then take its share of


# -- a ready-made run's work -------------------------------------------------------------------------------------------

#: The run's stand-in: told it was given its money, as today's own program asks it, it leaves what a finished one does.
PROGRAM = """import json, os, shutil, sys
from pathlib import Path
from workrunner_adapters import side_run
home = Path(sys.argv[1]) / sys.argv[2]
assert side_run.given(home, "recipe")
shutil.copytree(sys.argv[3], home / "recipe")
run = os.environ["OPS_SIDE_RUN"].split()[1]
(home / "worker-runs" / (run + ".json")).write_text(json.dumps({"total_cost_usd": 1.0}))
print("done")
"""


def test_a_ready_made_runs_measured_work_passes_the_bar_at_the_save_and_work_without_one_does_not(
    stand: Stand, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = bar.chronology(bar.MEASURED)
    bar.recipe(tmp_path / "made", 1, "", made)
    entry = {"name": "recipe", "describe": "An invented run.", "share_of_limit": 0.5, "work_waits": True}
    entry["start"] = ["{python}", "-c", PROGRAM, "{home_root}", "{row}", str(tmp_path / "made" / "recipe")]
    settings = {**stand.settings, "repo": str(REPO), "ready_made": [entry]}
    home, said = stand.row_home, list[str]()
    row = {**bar.row(), "id": ROW, "matter_id": MATTER, "document_class": result_bar.CHRONOLOGY_KIND}
    result = bar.staged(tmp_path, made)
    monkeypatch.setattr(subprocess, "run", SUBPROCESS_RUN)

    assert not bar.save(home, row, result).ok  # FALSIFIER: the same work with no run behind it is not saved
    assert ready_made.ready(home, ["recipe", "start"], settings, said.append, prepare_reads.side_ceiling), said
    stop = time.monotonic() + 60
    while ready_made.running(home) and time.monotonic() < stop:
        time.sleep(0.05)
    assert ready_made.ready(home, ["recipe", "status"], settings, said.append, prepare_reads.side_ceiling), said
    assert bar.save(home, row, result).ok and bar.bar_findings(home) == []


@pytest.mark.parametrize("lead_had, gets", [(None, 50), (30, 15)])
def test_a_ready_made_run_is_given_no_more_than_the_route_before_gave_a_run_beside_its_lead(
    stand: Stand, lead_had: int | None, gets: int
) -> None:
    """A new request of 200, half of it the work's own, in a conversation whose lead was last given ``lead_had``."""
    home, lead = stand.row_home, prepare_reads._lead(stand.row_home)
    (lead / "runs").mkdir(parents=True)
    (lead / "cap").write_text("200")
    (lead / "homes").write_text(str(home))
    if lead_had is not None:
        (lead / "runs" / "1.given").write_text(str(lead_had))
        (lead / "runs" / "1.since").write_text("2026-01-02T03:04:05Z")
    (home / cost.LIMIT).write_text("200.00\n")
    assert cost.reserve(home, "eight", 0.5) is not None
    today = prepare_reads.side_ceiling(home)
    entry = {"name": "recipe", "describe": "An invented run.", "share_of_limit": 0.5, "work_waits": True}
    settings = {**stand.settings, "repo": str(REPO), "ready_made": [{**entry, "start": ["/usr/bin/true"]}]}
    said = list[str]()
    assert tool.run("ready", stand.seat, home, ["recipe", "start"], said.append, settings=settings), said
    assert float((home / cost.RUNS / "recipe-1.given").read_text()) == gets <= today


# -- a new version of the client's file --------------------------------------------------------------------------------


@pytest.fixture(params=[take.STANDALONE, True])
def revised(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> tuple[Stand, str]:
    """On each of the two routes: both save over the same rule (result_check ``resolve``)."""
    stand = Stand(tmp_path, monkeypatch, request.param)
    fid = stand.seat.add_file("Draft.txt", b"their words")
    held = stand.seat.matters[MATTER]["files"]
    # The client's system itself, which the fake wire does not carry: a file's sha256 now, and a new version of it.
    now = lambda _self, matter_id, file_id: {"ok": bool(matter_id), "sha256": sha(held[file_id]["data"])}  # noqa: E731 - one line of a fake seat's file read, bound as a method below

    def version(_self: Any, matter_id: str, file_id: str, base_sha256: str, path: str) -> dict[str, Any]:
        f, data = held[file_id], Path(path).read_bytes()
        if sha(f["data"]) != base_sha256:
            return {"ok": False, "error": "delivered_file_changed"}
        f["data"], f["version"] = data, f["version"] + 1
        told = {"folder_id": f["folder"], "file_id": file_id, "name": f["name"], "bytes": len(data)}
        return {"ok": bool(matter_id), "sha256": sha(data), **told}

    monkeypatch.setattr(seat_calls.RealSeat, "op_read_sha", now)
    monkeypatch.setattr(seat_calls.RealSeat, "op_file_version", version)
    return stand, fid


@pytest.mark.parametrize("fetched_again", [True, False])
def test_a_file_the_client_changed_is_never_saved_over_and_the_worker_goes_back_once(
    revised: tuple[Stand, str], fetched_again: bool
) -> None:
    """FALSIFIER: leave ``begun_from`` out and the first case is saved over the client's words, its base the new copy."""
    stand, fid = revised

    def hand_back(**more: Any) -> None:
        (stand.rec.work / "Draft.txt").write_text("their words and ours")
        stand.back(
            "revision", "Draft.txt is changed.", {"path": str(stand.rec.work / "Draft.txt"), "file_id": fid} | more
        )

    def works() -> None:
        first = sha(stand.fetch(fid).read_bytes())
        stand.seat.matters[MATTER]["files"][fid]["data"] = b"their newer words"
        hand_back(base_sha256=sha(stand.fetch(fid).read_bytes()) if fetched_again else first)

    def works_again() -> None:
        assert files.fetched(stand.row_home, fid) is None and first_copy.sha(stand.row_home, fid) == ""
        hand_back()  # it never fetched it again, so this is refused too, and goes to SMD

    stand.does |= {"worker": works, "fix refused": works_again}
    assert stand.go().startswith("person:")
    steps = [step for step, _m in stand.ran]
    assert steps.count("fix refused") == 1
    assert finish.FETCH_AGAIN in next(m for s, m in stand.ran if s == "fix refused")
    assert stand.seat.matters[MATTER]["files"][fid]["data"] == b"their newer words"
    assert not stand.seat.replies and not stand.seat.deliveries


def test_a_worker_sent_back_to_a_changed_file_saves_once_on_the_clients_own_newer_words(
    revised: tuple[Stand, str],
) -> None:
    stand, fid = revised
    draft, held = stand.rec.work / "Draft.txt", stand.seat.matters[MATTER]["files"][fid]

    def works() -> None:
        draft.write_bytes(stand.fetch(fid).read_bytes() + b" and ours")
        stand.back("revision", "Draft.txt is changed.", {"path": str(draft), "file_id": fid})
        if len(stand.ran) == 2:  # the lead, and this first try: the client changes it only once
            held["data"] = b"their newer words"

    stand.does |= {"worker": works, "fix refused": works}
    assert stand.go() == "filed"
    assert held["data"] == b"their newer words and ours" and held["version"] == 2
    assert len(stand.seat.replies) == len(stand.seat.deliveries) == 1


def test_the_client_changes_it_after_the_hand_back_and_the_checker_fetches_the_newer_copy(
    revised: tuple[Stand, str],
) -> None:
    """The Worker fetched once and says nothing of a base: the copy on disk is now one its work never saw."""
    stand, fid = revised
    draft, held = stand.rec.work / "Draft.txt", stand.seat.matters[MATTER]["files"][fid]

    def works() -> None:
        draft.write_bytes(stand.fetch(fid).read_bytes() + b" and ours")
        stand.back("revision", "Draft.txt is changed.", {"path": str(draft), "file_id": fid})

    def checks() -> None:
        held["data"] = b"their newer words"
        assert stand.fetch(fid).read_bytes() == b"their newer words"

    stand.does |= {"worker": works, "checker": checks, "fix refused": works}
    assert stand.go() == "filed"
    assert [step for step, _m in stand.ran].count("fix refused") == 1
    assert held["data"] == b"their newer words and ours" and held["version"] == 2
    assert len(stand.seat.replies) == len(stand.seat.deliveries) == 1


def test_a_version_of_an_unchanged_file_is_saved_at_the_first_try_however_often_it_is_fetched(
    revised: tuple[Stand, str],
) -> None:
    stand, fid = revised
    draft, held = stand.rec.work / "Draft.txt", stand.seat.matters[MATTER]["files"][fid]

    def works() -> None:
        draft.write_bytes(stand.fetch(fid).read_bytes() + b" and ours")
        stand.back("revision", "Draft.txt is changed.", {"path": str(draft), "file_id": fid})

    stand.does |= {"worker": works, "checker": lambda: stand.fetch(fid) and None}
    assert stand.go() == "filed" and [step for step, _m in stand.ran] == ["lead", "worker", "checker"]
    assert held["data"] == b"their words and ours" and held["version"] == 2
    assert len(stand.seat.replies) == len(stand.seat.deliveries) == 1


def test_work_begun_from_the_copy_laid_out_with_the_request_is_not_based_on_a_later_fetch(tmp_path: Path) -> None:
    """The route before lays the files already delivered out itself: the first fetch may be the Checker's."""
    seat, row = FakeSeat(), {"id": ROW, "matter_id": MATTER}
    fid = seat.add_file("Draft.txt", b"their newer words")
    row["delivered"] = [{"file_id": fid, "name": "Draft.txt"}]
    laid = tmp_path / "inputs" / "delivered" / "Draft.txt"
    laid.parent.mkdir(parents=True)
    laid.write_bytes(b"their words")
    (tmp_path / "made.txt").write_text("their words and ours")
    result = {"form": "revision", "files": [{"path": str(tmp_path / "made.txt"), "file_id": fid}]}
    for fetches, code in ((1, ["base_not_live"]), (0, ["base_not_live"]), (1, [])):  # refused, not fetched again, done
        if fetches:
            assert row_tools.fetch(seat, tmp_path, row, [fid]) == "1 failed 0"
        _files, found = result_check.resolve(tmp_path, row, result, None, ROW)
        revision_base.start_over(tmp_path, result, result_check._live(tmp_path, row, None), found)
        assert [f["code"] for f in found] == code


def test_a_copy_with_no_record_of_its_first_fetch_is_never_a_base(revised: tuple[Stand, str]) -> None:
    """FALSIFIER: write the empty base and it is saved, on a copy nobody can say the work was made from."""
    stand, fid = revised
    held, draft = stand.seat.matters[MATTER]["files"][fid], stand.rec.work / "Draft.txt"
    refused: list[str] = []

    def works() -> None:
        stand.fetch(fid)
        first_copy.path(stand.row_home, fid).unlink()
        draft.write_text("ours")
        stand.back("revision", "Draft.txt is changed.", {"path": str(draft), "file_id": fid})

    def works_again() -> None:
        refused.extend(f["code"] for f in json.loads((stand.row_home / "check.json").read_text())["findings"])
        stand.back("revision", "Draft.txt is changed.", {"path": str(draft), "file_id": fid})

    stand.does |= {"worker": works, "fix refused": works_again}
    assert stand.go().startswith("person:")
    assert refused == ["base_not_live"] and held["data"] == b"their words" and held["version"] == 1
    assert not stand.seat.replies


def test_a_version_named_by_the_file_it_revises_is_held_to_the_first_copy_too(revised: tuple[Stand, str]) -> None:
    stand, fid = revised
    name = stand.fetch(fid).name.partition(" ")[2]
    made, row = stand.row_home / "made.txt", {"id": ROW, "matter_id": MATTER}
    made.write_text("ours")
    result = {"form": "revision", "files": [{"path": str(made), "revises": name}]}
    (one,), none = result_check.resolve(stand.row_home, row, result, None, ROW)
    assert not none and one.base_sha256 == sha(b"their words")
    other = {**result, "files": [result["files"][0] | {"base_sha256": "0" * 64}]}
    none, found = result_check.resolve(stand.row_home, row, other, None, ROW)
    assert not none and [f["code"] for f in found] == ["base_not_live"]  # the hand-back's own word is held to it too
    stand.seat.matters[MATTER]["files"][fid]["data"] = b"their newer words"
    stand.fetch(fid)
    files_, found = result_check.resolve(stand.row_home, row, result, None, ROW)
    assert not files_ and [f["code"] for f in found] == ["base_not_live"]
    assert files.fetched(stand.row_home, fid)  # looking alone removes nothing
    revision_base.start_over(stand.row_home, result, result_check._live(stand.row_home, row, None), found)
    assert files.fetched(stand.row_home, fid) is None


# -- the name of a fetched file ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(("name", "ext"), [
    ("Draft.docx", ".docx"),  # its ending twice
    ("Draft", "docx"),  # an ending with no dot
    ("Draft 1/2", ".docx"),
    ("é" * 150, ".docx"),
    ("Draft", ".docx"),
    ("Draft", ""),
    (None, ".pdf"),
])  # fmt: skip
def test_a_fetched_file_has_the_name_todays_fetch_gives_it(tmp_path: Path, name: str | None, ext: str) -> None:
    (tmp_path / LISTING).parent.mkdir(parents=True)
    (tmp_path / LISTING).write_text(json.dumps([{"id": "f-1", "name": name, "ext": ext}]))
    asked: list[dict[str, str]] = []

    def seat(_op: str, args: dict[str, Any]) -> dict[str, Any]:
        asked.append(args["files"])
        return {"ok": True, "sha256": {}, "failed": {}}

    row_tools.fetch(seat, tmp_path, {"matter_id": MATTER}, ["f-1"])
    assert asked == [{"f-1": files._shown(tmp_path, "f-1")}] and (tmp_path / CASE_FILES).is_dir()
