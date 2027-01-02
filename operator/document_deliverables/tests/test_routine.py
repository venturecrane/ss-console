"""A scheduled run, from its claim to its close: the Coordinator starts its program, the Supervisor starts a stopped one
again, and the seat says when it is over. The program and its ``status`` are stand-ins, really run. All of it invented."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from bin.lib import work_health
from bin.lib import work_health_workspace_eight as health

from document_deliverables import record, supervisor
from document_deliverables.coordinator import coordinator
from document_deliverables.plumbing import ready_made, take
from document_deliverables.seat.reads import ROSTER
from document_deliverables.record import Record
from document_deliverables.tests.plumbing.fake_seat import REQUESTER, ROW, SIGNER, WORDING, Killed
from document_deliverables.tests.stand import APP, Wire, Stand, stand

__all__ = ["stand"]  # the fixture
SLOT, NAME = ROW[:-1] + "S", "watcher"
#: Says it began, waits for the file "go", and then does what "go" says: "exit" leaves the seat's word as it was, any
#: other word becomes it. It leaves the file a finished task's program leaves in its home.
PROGRAM = """import os, pathlib, sys, time
at, home = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
with (at / "began").open("a") as f: f.write(f"{os.getpid()}\\n")
while not (at / "go").exists(): time.sleep(0.01)
print("a word of error", file=sys.stderr)
if (word := (at / "go").read_text()) == "exit": sys.exit(1)
(home / "delivered.json").write_text("{}")
(at / "says").write_text(word)
"""
#: The seat's word for the run, or an exit that says it could not be asked.
STATUS = """import pathlib, sys
at = pathlib.Path(sys.argv[1])
with (at / "asked").open("a") as f: f.write("x")
word = (at / "says").read_text()
print(word)
sys.exit(word == "unreachable")
"""


class Slot:
    """One scheduled run on the stand's workspace, claimed as bin/ops-coordinator-run claims it."""

    def __init__(self, stand: Stand, patch: pytest.MonkeyPatch) -> None:
        self.stand, self.at, self.home = stand, stand.root / "slot", stand.home / "workrunner" / SLOT
        self.at.mkdir()
        self.says("queued")
        stand.settings["ready_made"] = [
            {"name": NAME, "routine": "an_invented_kind",
             "start": ["{python}", "-c", PROGRAM, str(self.at), "{home_root}/{row}"],
             "status": ["{python}", "-c", STATUS, str(self.at)]}
        ]  # fmt: skip
        real = subprocess.run

        def run(argv: list[str], **kw: Any) -> Any:
            if argv[0].endswith("seat-probe.sh"):  # what was kept for its kind of work
                return Wire(stand.seat).run(argv, **kw)
            assert argv[0] == sys.executable, f"a scheduled run asks the seat nothing else itself: {argv[:3]}"
            return real(argv, **kw)

        patch.setattr(subprocess, "run", run)
        patch.setattr(coordinator, "WAIT_S", 0.02)
        patch.setattr(supervisor, "start", lambda _place, row: self.started.append(row))
        patch.setattr(supervisor, "orders", self.orders)
        self.started: list[str] = []
        self.shown: list[str] = []
        argv = [SLOT, "--seat-app", APP, "--repo", str(stand.repo), "--home", str(self.home.parent)]
        assert take.main([*argv, "--routine", NAME]) == 0
        (stand.home / "inbox" / f"task-monitor-20260105T110000-{SLOT}.md").write_text("A scheduled run.\n")
        (stand.home / "inbox" / f"task-monitor-20260105T100000-{ROW}.md").unlink()  # the stand's own request

    def orders(self, _place: Any, lines: list[str]) -> dict[str, tuple[str, str]]:
        self.shown += lines
        return {}

    def says(self, word: str) -> None:
        (self.at / "says").write_text(word)

    def go(self, word: str) -> None:
        (self.at / "go").write_text(word)

    @property
    def rec(self) -> Record:
        return Record(self.stand.place, SLOT)

    def began(self) -> list[int]:
        """The process of every start of the program."""
        at = self.at / "began"
        return [int(x) for x in at.read_text().split()] if at.exists() else []

    def coordinate(self, capsys: pytest.CaptureFixture[str]) -> str:
        """The Coordinator's own command, over the real seat's door."""
        capsys.readouterr()
        argv = [SLOT, "--seat-app", APP, "--repo", str(self.stand.repo), "--model", "model-x"]
        assert coordinator.main(argv) == 0
        return capsys.readouterr().out.split()[-1]

    def dies(self) -> None:
        """A Coordinator killed as it waits for the program, which goes on by itself."""

        def sleep(_s: float) -> None:
            until(lambda: bool(self.began()))
            raise Killed

        rec = self.rec
        assert rec.take()
        with pytest.raises(Killed):
            coordinator.Coordinator(rec, self.stand.seat, sleep=sleep).run()
        rec.drop()

    def told(self) -> list[Path]:
        return list((self.stand.home / "inbox").glob("pending-*"))

    def untouched(self) -> None:
        """No agent was started, no request's row was asked for and nothing was sent."""
        assert self.stand.ran == [] and self.shown == [] and not self.stand.seat.replies
        assert [c.op for c in self.stand.seat.calls] == ["handover_row"]  # the stand's own request, as it was taken


def until(done: Any) -> None:
    end = time.monotonic() + 20
    while not done():
        assert time.monotonic() < end, "it never happened"
        time.sleep(0.01)


@pytest.fixture
def slot(stand: Stand, monkeypatch: pytest.MonkeyPatch) -> Any:
    made = Slot(stand, monkeypatch)
    yield made
    made.go("exit")  # no stand-in outlives its test
    until(lambda: not ready_made.running(made.home))


@pytest.mark.parametrize(("word", "how"), [("delivered", "closed:routine_done"), ("failed", "closed:routine_failed")])
def test_a_run_the_seat_calls_over_is_done_with_no_agent_no_reply_and_smd_not_told(
    slot: Slot, capsys: pytest.CaptureFixture[str], word: str, how: str
) -> None:
    """Its record says which. FALSIFIER: go by the program's exit or the file it leaves, and a failed one is SMD's, or is called filed."""
    slot.go(word)
    assert supervisor.look(slot.stand.place) and slot.started == [SLOT]
    assert slot.coordinate(capsys) == how and len(slot.began()) == 1
    assert slot.stand.place.open_rows() == [] and slot.told() == []
    assert slot.rec.state["ended"] == how and not (slot.home / "worker-runs").exists()
    assert "a word of error" in next((slot.home / "ready").glob("*.out")).read_text()
    slot.untouched()


def test_a_routine_with_no_kind_of_work_asks_for_nothing(slot: Slot, capsys: pytest.CaptureFixture[str]) -> None:
    slot.go("delivered")
    assert slot.coordinate(capsys) == "closed:routine_done"
    assert "knowledge_for" not in [c.op for c in slot.stand.seat.calls] and not list(slot.home.rglob("person.txt"))


KEPT = [
    {"rule_id": "a1", "text": "Keep the list to one page.", "doc_kinds": ["stock_list"]},
    {"rule_id": "a2", "text": "Newest first.", "doc_kinds": ["stock_list"], "person": REQUESTER, "attorney": SIGNER},
    {"rule_id": "a3", "text": "Oldest first.", "doc_kinds": ["stock_list"], "attorney": "Blair Example"},
]


@pytest.mark.parametrize("to", [[REQUESTER], [REQUESTER, REQUESTER.upper()], [], [REQUESTER, "blair@example.test"],
                                ["blair@example.test", REQUESTER, "sam@example.test"]],
                         ids=["one person", "one, named twice", "nobody named", "two people", "three"])  # fmt: skip
def test_a_routine_is_given_the_clients_rules_for_its_kind_before_its_program_starts(
    slot: Slot, capsys: pytest.CaptureFixture[str], to: list[str]
) -> None:
    """FALSIFIER: "send the list shorter" is kept, and the scheduled list never hears of it; or one person's own way is
    laid for what goes to two, or left out with nothing on the page saying why."""
    slot.stand.settings["ready_made"][0]["work_kind"] = "stock_list"
    seat = slot.stand.seat
    seat.firm_files |= {WORDING: json.dumps({"rules": KEPT})}
    seat.firm_files[ROSTER] = json.dumps({"attorneys": [{"name": SIGNER, "emails": [REQUESTER]}]})
    seat.writes_to, seat.ways[REQUESTER] = to, [["stated", "2026-01-02", "Short.", None]]
    alone = to in ([REQUESTER], [REQUESTER, REQUESTER.upper()])
    slot.go("delivered")
    assert slot.coordinate(capsys) == "closed:routine_done" and len(slot.began()) == 1
    laid = slot.home / "library/stock_list"
    text = (laid / "rules.txt").read_text()
    assert "(wording, stated on no date): Keep the list to one page." in text and "Oldest" not in text
    assert (f"(wording, {SIGNER}'s own, stated on no date): Newest first." in text) is alone
    several = f"This goes to {len(to)} people: only the whole client's rules are here."
    assert (several in text) is (len(to) > 1 and not alone) and ("This goes to" in text) is (several in text)
    assert (laid / "person.txt").exists() is alone and (not alone or "] Short." in (laid / "person.txt").read_text())


@pytest.mark.parametrize(
    "said", ["Send me the list at 6 on Mondays.", "Copy Blake on it.", "Five lists a month at most."]
)
@pytest.mark.parametrize("about", ["act_or_limit", "their_work"])
def test_a_time_a_recipient_or_a_limit_is_never_among_what_a_routine_is_given(
    said: str, about: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reading of what a person asked for gives one to SMD, so none is ever kept for a routine to be handed."""
    from shared import own_reply, person_notes

    kept: list[Any] = []
    monkeypatch.setattr(person_notes, "KEEP", lambda *a, **k: kept.append((a, k)))
    item: dict[str, Any] = {"claim": "set", "about": about, "lines": [1], "rule": said, "ends": []}
    if about == "their_work":
        item |= {"rule_about": "something_else", "kinds": [], "whose": "sender", "reader": None, "matter": None}
    [read] = own_reply.checked(json.dumps({"items": [item]}), 1, [])
    mail = {"sender": REQUESTER, "vendor_message_id": "m-1"}
    told = own_reply._Email(mail, said, [], lambda r: kept.append(r)).act(read)
    assert "limit, a time or an act" in str(told) and kept == []


def test_rules_that_cannot_be_read_are_said_and_never_stop_a_routine(
    slot: Slot, capsys: pytest.CaptureFixture[str]
) -> None:
    slot.stand.settings["ready_made"][0]["work_kind"] = "stock_list"
    slot.stand.seat.fail(error="no_payload", op="knowledge_for", times=9)
    slot.go("delivered")
    assert slot.coordinate(capsys) == "closed:routine_done" and len(slot.began()) == 1
    assert "COULD BE READ (wording and layout)" in (slot.home / "library/stock_list/rules.txt").read_text()


def test_one_already_over_is_closed_and_its_program_is_not_started(
    slot: Slot, capsys: pytest.CaptureFixture[str]
) -> None:
    """The Coordinator died after the program's end and before the close. FALSIFIER: look for delivered.json first."""
    slot.says("delivered")
    slot.home.mkdir(parents=True, exist_ok=True)
    (slot.home / "delivered.json").write_text("{}")
    assert slot.coordinate(capsys) == "closed:routine_done" and slot.began() == []


def test_a_program_still_alive_is_never_started_a_second_time(slot: Slot, capsys: pytest.CaptureFixture[str]) -> None:
    """FALSIFIER: ask the seat before looking at the program, and it is started beside itself or given up on."""
    slot.dies()
    slot.says("running")
    assert ready_made.running(slot.home) and supervisor.look(slot.stand.place) and slot.started == [SLOT]
    asked = (slot.at / "asked").read_text()
    assert ready_made.start_routine(slot.home, NAME, slot.stand.settings) is False
    slot.dies()  # the second one waits as well, and asks nothing while the program is alive
    assert (slot.at / "asked").read_text() == asked and len(slot.began()) == 1
    slot.go("delivered")
    assert slot.coordinate(capsys) == "closed:routine_done" and len(slot.began()) == 1 and slot.told() == []


def test_a_program_killed_as_it_ran_is_started_again_and_finishes_once(
    slot: Slot, capsys: pytest.CaptureFixture[str]
) -> None:
    slot.dies()
    slot.says("running")
    os.killpg(os.getpgid(slot.began()[0]), signal.SIGKILL)
    until(lambda: not ready_made.running(slot.home))
    assert supervisor.look(slot.stand.place) and slot.started == [SLOT] and slot.rec.state["restarts"] == 1
    slot.go("delivered")
    assert slot.coordinate(capsys) == "closed:routine_done" and len(slot.began()) == 2 and slot.told() == []
    slot.untouched()


def test_three_stops_tell_smd_once_and_close(slot: Slot, capsys: pytest.CaptureFixture[str]) -> None:
    """A run paused by its own clock ends its program and stays running on the seat: it is what the starts are for."""
    slot.says("running")
    slot.go("exit")
    assert supervisor.look(slot.stand.place)
    for n in (1, 2, 3):
        assert slot.told() == [] and slot.coordinate(capsys) == "stopped:routine_still_running"
        assert len(slot.began()) == n and supervisor.look(slot.stand.place)
    assert slot.started == [SLOT] * 3 and slot.stand.place.open_rows() == []
    (told,) = slot.told()
    assert (
        f"\nThe scheduled {NAME} run {SLOT} did not finish after 3 starts (routine_still_running). The seat's record "
        "of that run says where it stands.\n"
    ) in told.read_text()
    assert supervisor.look(slot.stand.place) and slot.told() == [told]
    assert slot.rec.state["ended"] == "person:routine_unfinished"
    slot.untouched()


def test_killed_as_it_closes_smd_is_still_told_once(slot: Slot, monkeypatch: pytest.MonkeyPatch) -> None:
    pages: list[str] = []
    monkeypatch.setattr(record, "page", pages.append)
    slot.rec.save(restarts=2, stopped="invented")
    with monkeypatch.context() as m, pytest.raises(Killed):
        m.setattr(Record, "close", lambda *_a: (_ for _ in ()).throw(Killed))
        supervisor.look(slot.stand.place)
    assert len(slot.told()) == 1 and slot.stand.place.open_rows() == [SLOT]
    assert supervisor.look(slot.stand.place) and len(slot.told()) == 1 and slot.stand.place.open_rows() == []
    assert pages == [f"monitor {SLOT} routine_unfinished"]


def test_one_whose_coordinator_is_at_work_is_left_alone(slot: Slot) -> None:
    rec = slot.rec
    assert rec.take()
    rec.save(restarts=2)
    assert supervisor.look(slot.stand.place) and slot.started == [] and slot.told() == []
    rec.drop()


@pytest.mark.parametrize("word", ["unreachable", "", "delivered or failed", "done"])
def test_a_seat_that_gives_no_word_is_a_stop_and_never_done(
    slot: Slot, capsys: pytest.CaptureFixture[str], word: str
) -> None:
    slot.says(word)
    assert slot.coordinate(capsys) == "stopped:seat_error_routine_status"
    assert len((slot.at / "asked").read_text()) == coordinator.TRIES  # asked again for half an hour first
    assert slot.began() == [] and slot.stand.place.open_rows() == [SLOT] and slot.told() == []
    slot.says("delivered")
    assert supervisor.look(slot.stand.place) and slot.coordinate(capsys) == "closed:routine_done"


def test_an_entry_gone_from_the_settings_stops_and_is_smds(slot: Slot, capsys: pytest.CaptureFixture[str]) -> None:
    slot.stand.settings["ready_made"] = []
    for _ in range(3):
        assert slot.coordinate(capsys) == "stopped:key_error" and supervisor.look(slot.stand.place)
    assert len(slot.told()) == 1 and slot.stand.place.open_rows() == []


def test_a_routine_and_a_request_open_together_both_run(slot: Slot, capsys: pytest.CaptureFixture[str]) -> None:
    """The Supervisor is shown the request alone. FALSIFIER: give it every stopped record."""
    (slot.stand.home / "inbox" / f"task-monitor-20260105T100000-{ROW}.md").write_text("A request.\n")
    assert supervisor.look(slot.stand.place) and slot.started == [ROW, SLOT]
    assert supervisor.look(slot.stand.place) and slot.started == [ROW, SLOT, SLOT, ROW]  # neither had really begun
    assert len(slot.shown) == 1 and slot.shown[0].startswith(ROW)
    slot.stand.does["worker"] = lambda: slot.stand.back("answer", "Four.")
    slot.go("delivered")
    assert slot.coordinate(capsys) == "closed:routine_done" and slot.stand.place.open_rows() == [ROW]
    assert slot.stand.go() == "filed" and slot.stand.replies() == ["Four."] and slot.stand.place.open_rows() == []


def test_one_taken_here_is_finished_here_with_the_switch_off(slot: Slot, capsys: pytest.CaptureFixture[str]) -> None:
    slot.stand.switch(eight="off")
    assert slot.stand.place.open_rows() == [SLOT]
    slot.go("delivered")
    assert slot.coordinate(capsys) == "closed:routine_done"


def test_the_hourly_check_reads_a_routines_line(slot: Slot, capsys: pytest.CaptureFixture[str]) -> None:
    """One that has not moved for two hours is said like a request's; one that is done is nothing to say."""

    def said() -> list[str]:
        reading = health.parse("\n".join(record.listed(slot.stand.place)))
        assert reading and reading["refused"] == 0
        ws = {"app": "ops-one", "seat": "one", "slug": "one"}
        return [i.kind for i in health.items(ws, {"eight": reading}, datetime.now(timezone.utc)) if SLOT in i.what]

    assert said() == []
    os.utime(slot.rec.dir / take.ROUTE, (time.time() - 7300,) * 2)
    assert said() == [health.STALLED_KIND]
    slot.go("failed")
    assert slot.coordinate(capsys) == "closed:routine_failed" and said() == []


def test_the_hourly_check_tells_a_failed_routine_once_from_the_seats_own_row(
    slot: Slot, capsys: pytest.CaptureFixture[str]
) -> None:
    """The workspace's ending is read and says nothing twice: the one line is the seat's, which has the reason.
    FALSIFIER: end it ``person:`` or ``stopped:``, and the workspace's line takes the seat's place, its reason lost."""
    slot.go("failed")
    assert slot.coordinate(capsys) == "closed:routine_failed"
    now = datetime.now(timezone.utc)
    reading = health.parse("\n".join(record.listed(slot.stand.place)))
    assert reading and reading["refused"] == 0
    assert [r["how"] for r in reading["requests"] if r["row"] == SLOT] == ["closed:routine_failed"]
    rows = [
        {"id": state, "ts": (now - timedelta(minutes=ago)).isoformat(), "action_type": f"NEGOTIATION_JOB_{state}", "skill_name": None,
         "metadata": json.dumps({"task_id": SLOT, "trigger": "scheduled", "reason": reason})}
        for ago, state, reason in ((9, "SUBMITTED", None), (1, "FAILED", "an_invented_reason"))
    ]  # fmt: skip
    seats = work_health.task_items("one", rows, work_health.load_config(), now)
    ws = {"app": "ops-one", "seat": "one", "slug": "one"}
    (told,) = [i for i in health.once([*seats, *health.items(ws, {"eight": reading}, now)]) if i.task == SLOT]
    assert told.kind == "job_failed" and "an_invented_reason" in told.what


def test_a_lead_on_a_request_can_neither_see_nor_start_it(slot: Slot) -> None:
    said: list[str] = []
    settings, home = slot.stand.settings, slot.stand.row_home
    assert ready_made.ready(home, [], settings, said.append) and "no ready-made run" in said[0]
    sorter = {"name": "sorter", "describe": "Sorts.", "start": ["x"], "share_of_limit": 0.5, "work_waits": True}
    settings["ready_made"].append(sorter)
    for words in ([], [NAME, "start"], [NAME, "status"]):
        said.clear()
        assert ready_made.ready(home, words, settings, said.append) is (words == [])
        assert NAME not in "\n".join(said) and "sorter" in "\n".join(said)
    assert slot.began() == [] and not (home / "ready").exists()
