"""The Hand-off Coordinator and the Supervisor's look, with stub agents and a stub seat: one save and one reply,
whatever stops them. Every value is invented."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest
import yaml

from workrunner_adapters import handover_staged, result_check

from eight import agents, supervisor
from eight.agents import PAGES
from eight.coordinator import Coordinator
from eight.record import Place, Record

OPERATOR = Path(__file__).resolve().parents[2]
ROW = "01HMMMMMMMMMMMMMMMMMMMMMMM"
STEPS = ["lead", "worker", "checker", "fix", "confirm"]

#: The claude shim's stand-in: the nth run says the nth line of ``script`` and writes the hand-back with it.
AGENT = """#!{py}
import json, pathlib, sys
t = pathlib.Path({t!r})
n = len((t / "asked").read_text().splitlines()) if (t / "asked").exists() else 0
with (t / "asked").open("a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
said, cost = json.loads((t / "script").read_text())[n]
if "worker.md" in sys.argv[2]:
    work = t / "home/work/x/handover-{row}"
    (work / "Paper.txt").write_text(f"draft {{n}}")
    (work / "result.json").write_text(json.dumps({{"form": "new_document", "message": "Paper.txt is saved.",
        "files": [{{"path": str(work / "Paper.txt"), "name": "Paper.txt", "folder_name": "Invented"}}]}}))
print(json.dumps({{"total_cost_usd": cost, "result": said, "is_error": said == "", "subtype": "success"}}))
"""
GOOD = [["1. Write it.\nLEAD: PLAN", 1], ["Written.", 2], ["WRONG: the date.\nVERDICT: WRONG", 1],
        ["Changed the date.", 1], ["Fixed.\nVERDICT: RIGHT", 1]]  # fmt: skip


class Killed(BaseException):
    """The process gone at once: nothing catches it."""


class Seat:
    def __init__(self) -> None:
        self.saved: list[bytes] = []
        self.replies: list[str] = []
        self.closed = False
        self.kill_after = ""
        self.replied: list[str] = []  # each reply found in the thread, until the claim moves past it
        self.mail: list[str] = []  # when each later client email came

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        got = self.answer(op, args)
        if op == self.kill_after:
            self.kill_after = ""
            raise Killed
        return got

    def answer(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "handover_row":
            row = {"id": ROW, "matter_id": "m-1", "request_ref": "<r@firm.example>", "envelope": {}, "reason": "request",
                   "claimed_at": "2031-03-04T10:00:00Z"}  # fmt: skip
            return {"ok": False, "error": "already_delivered"} if self.closed else {
                "ok": True, "row": row, "supports": ["message", "nothing_asked"]}  # fmt: skip
        if op == "file":
            data, begun = Path(args["path"]).read_bytes(), Path(args["begun"])
            if not begun.exists():  # as the real call: begun first, and one begun is found by its id, never sent again
                begun.parent.mkdir(parents=True, exist_ok=True)
                begun.write_text("{}")
                self.saved.append(data)
            sha = hashlib.sha256(data).hexdigest()
            return {"ok": True, "folder_id": "fo-1", "file_id": "fi-1", "name": args["name"], "bytes": len(data),
                    "sha256": sha}  # fmt: skip
        if op == "read_sha":
            return {"ok": True, "sha256": hashlib.sha256(self.saved[-1]).hexdigest(), "folder_id": "fo-1"}
        if op == "matter_listing":
            files = [{"id": "fi-1", "name": "Paper.txt", "size": len(d), "folderId": "fo-1"} for d in self.saved]
            return {"ok": True, "files": files}
        if op == "matter_folders":
            return {"ok": True, "folders": [], "files": []}
        if op == "make_folder":
            return {"ok": True, "folder_id": "fo-1"}
        if op == "handover_answered":
            if args.get("reclaim"):
                self.replied = []
            return {"ok": True, "answered": bool(self.replied)}
        if op == "answer_thread":
            return {"ok": True, "messages": [{"graph_message_id": t, "received_at": t, "sender": "a@firm.example"}
                                             for t in self.mail if t > args["since"]]}  # fmt: skip
        if op == "handover_mail":
            return {"ok": True, "request": {"text": "Please write it."}, "thread": []}
        if op == "handover_deliver":
            if self.closed:
                return {"ok": True, "already": True, "reply": "already_sent"}
            self.closed = True
            self.replies += [args["record"]["message"]] if args["record"].get("message") else []
            return {"ok": True, "delivered": True, "reply": "sent"}
        return {"ok": True}


@pytest.fixture
def place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Place:
    home, repo = tmp_path / "home", tmp_path / "repo"
    for d in ("inbox", "outbox", "logs", f"workrunner/{ROW}"):
        (home / d).mkdir(parents=True)
    (home / "inbox" / f"task-monitor-20310304T100000-{ROW}.md").write_text("A request.\n")
    (home / "workrunner" / ROW / "cap_usd").write_text("50.00\n")
    (repo / "operator" / "ops-machine").mkdir(parents=True)
    for name, text in (("claude", AGENT.format(py=sys.executable, t=str(tmp_path), row=ROW)),
                       ("ops-job", '#!/bin/sh\necho "ops-job: $*"\nexec "$@"\n'),
                       ("curl", f'#!/bin/sh\necho "$@" >> {tmp_path}/pages\n')):  # fmt: skip
        (tmp_path / name).write_text(text)
        (tmp_path / name).chmod(0o755)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    monkeypatch.setattr(agents, "OPS_JOB", str(tmp_path / "ops-job"))
    monkeypatch.setattr(agents, "CLAUDE", str(tmp_path / "claude"))
    monkeypatch.setenv("OPS_JOB", str(tmp_path / "ops-job"))
    monkeypatch.setenv("OPS_CLAUDE_SHIM", str(tmp_path / "claude"))
    monkeypatch.setenv("OPS_WORKSPACE_SLUG", "x")
    monkeypatch.setenv("OPS_HC_URL", "https://hc.invalid/x")
    monkeypatch.setenv(handover_staged.INBOX_ENV, str(home / "inbox"))
    switch(repo, eight=True)
    script(tmp_path, GOOD)
    return Place(repo, "hermes-x", "model-x", home)


def switch(repo: Path, **monitor: bool | str) -> None:
    spaces = {"workspaces": {"x": {"seat_app": "hermes-x", "monitor": monitor}}}
    (repo / "operator" / "ops-machine" / "workspaces.json").write_text(json.dumps(spaces))


def script(t: Path, runs: list[list[Any]]) -> None:
    (t / "script").write_text(json.dumps(runs))


def asked(t: Path) -> list[list[str]]:
    return [json.loads(x) for x in (t / "asked").read_text().splitlines()] if (t / "asked").exists() else []


def go(place: Place, seat: Seat) -> str:
    rec = Record(place, ROW)
    assert rec.take()
    try:
        return Coordinator(rec, seat, sleep=lambda _s: None).run()
    finally:
        rec.drop()


def closed(place: Place) -> str:
    (out,) = (place.home / "outbox").iterdir()
    assert place.open_rows() == []
    return out.read_text()


def test_a_request_is_planned_drafted_sent_back_once_saved_once_and_answered_once(place: Place, tmp_path: Path) -> None:
    seat = Seat()
    assert go(place, seat) == "filed"
    assert seat.saved == [b"draft 3"] and seat.replies == ["Paper.txt is saved."]
    pages = [re.search(r"pages/(\w+)\.md", a[1]) for a in asked(tmp_path)]
    assert [m and m.group(1) for m in pages] == ["lead", "worker", "checker", "worker", "checker"]
    assert "WRONG: the date." in asked(tmp_path)[3][1] and "WRONG: the date." in asked(tmp_path)[4][1]
    assert f"MONITOR {ROW} filed" in closed(place) and not (tmp_path / "pages").exists()


@pytest.mark.parametrize("step", STEPS)
def test_killed_after_any_step_it_goes_on_from_there(place: Place, tmp_path: Path, step: str, monkeypatch) -> None:
    seat, save = Seat(), Record.save

    def dies(self: Record, **now: Any) -> None:
        save(self, **now)
        if step in now.get("said", {}):
            raise Killed

    with monkeypatch.context() as m, pytest.raises(Killed):
        m.setattr(Record, "save", dies)
        go(place, seat)
    assert go(place, seat) == "filed"
    assert len(seat.saved) == len(seat.replies) == 1 and len(asked(tmp_path)) == 5


@pytest.mark.parametrize("op", ["file", "handover_deliver"])
def test_killed_as_it_saves_or_replies_it_does_neither_twice(place: Place, tmp_path: Path, op: str) -> None:
    seat = Seat()
    seat.kill_after = op
    with pytest.raises(Killed):
        go(place, seat)
    assert go(place, seat) == "filed"
    assert len(seat.saved) == len(seat.replies) == 1 and len(asked(tmp_path)) == 5


MAIL = ["2031-03-04T11:00:00Z", "2031-03-04T12:00:00Z"]


@pytest.mark.parametrize("killed", [False, True])
@pytest.mark.parametrize("changes", [False, True])
def test_a_new_email_before_saving_is_read_once_by_the_lead(
    place: Place, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changes: bool, killed: bool
) -> None:
    seat, save = Seat(), Record.save
    seat.mail = MAIL[:1]
    redo = [["1. Use the new date.\nLEAD: PLAN", 1], ["Done.", 1], ["Good.\nVERDICT: RIGHT", 1]]
    script(tmp_path, [*GOOD, *(redo if changes else [["A thanks.\nLEAD: NO CHANGE", 1]])])

    def dies(self: Record, **now: Any) -> None:
        save(self, **now)
        if "again" in now or "lead again" in now.get("said", {}):
            raise Killed

    if killed:  # once as the second look is due, once after it
        for _ in range(2):
            with monkeypatch.context() as m, pytest.raises(Killed):
                m.setattr(Record, "save", dies)
                go(place, seat)
    assert go(place, seat) == "filed"
    assert seat.saved == [b"draft 6" if changes else b"draft 3"] and len(seat.replies) == 1
    assert len(asked(tmp_path)) == (8 if changes else 6) and "1. Write it." in asked(tmp_path)[5][1]


def test_a_second_new_email_before_saving_is_smds(place: Place, tmp_path: Path, monkeypatch) -> None:
    seat, step = Seat(), Coordinator.step
    seat.mail = MAIL[:1]
    script(tmp_path, [*GOOD, ["A thanks.\nLEAD: NO CHANGE", 1]])

    def writes_again(self: Coordinator, name: str, *rest: Any) -> str:
        said = step(self, name, *rest)
        seat.mail = MAIL if name == "lead again" else seat.mail
        return said

    monkeypatch.setattr(Coordinator, "step", writes_again)
    assert go(place, seat) == "person:new_email_from_the_client"
    assert not seat.saved and not seat.replies and len(asked(tmp_path)) == 6


@pytest.mark.parametrize("ending", ["ALREADY ANSWERED sent-1", "NO CHANGE"])
def test_a_reply_that_went_out_meanwhile_is_read_by_the_lead(place: Place, tmp_path: Path, ending: str) -> None:
    seat = Seat()
    seat.replied = ["sent-1"]
    script(tmp_path, [*GOOD, [f"Read it.\nLEAD: {ending}", 1]])
    answered = ending != "NO CHANGE"
    assert go(place, seat) == ("closed:already_answered" if answered else "filed")
    assert len(seat.saved) == len(seat.replies) == (0 if answered else 1) and len(asked(tmp_path)) == 6


def test_one_request_of_a_conversation_runs_at_a_time(place: Place, monkeypatch) -> None:
    started: list[str] = []
    monkeypatch.setattr(supervisor, "start", lambda _place, row: started.append(row))
    monkeypatch.setattr(supervisor, "running", lambda _rec: True)
    monkeypatch.setattr(supervisor, "orders", lambda _place, _lines: {})
    second = ROW[:-1] + "N"
    (place.home / "inbox" / f"task-monitor-20310304T110000-{second}.md").write_text("More.\n")
    for row in (ROW, second):
        (place.home / "workrunner" / row).mkdir(exist_ok=True)
        (place.home / "workrunner" / row / "conversation").write_text("c1\n")
    assert supervisor.look(place) and supervisor.look(place)
    assert started == [ROW]
    Record(place, ROW).close("filed")
    assert supervisor.look(place) and started == [ROW, second]


def test_a_look_that_hangs_is_killed_and_gives_no_orders(place: Place, tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "claude").write_text(f"#!/bin/sh\nsleep 3\ntouch {tmp_path}/lived\n")
    monkeypatch.setattr(supervisor, "LOOK_S", 0.5)
    (place.home / "state" / "monitor" / "eight").mkdir(parents=True)
    began = time.time()
    assert supervisor.orders(place, ["x"]) == {} and time.time() - began < 2.5
    time.sleep(3)
    assert not (tmp_path / "lived").exists()


def test_one_bad_request_holds_up_no_other(place: Place, monkeypatch) -> None:
    started: list[str] = []
    monkeypatch.setattr(supervisor, "start", lambda _place, row: started.append(row))
    bad = ROW[:-1] + "A"
    (place.home / "inbox" / f"task-monitor-20310304T090000-{bad}.md").write_text("Bad.\n")
    (place.home / "state" / "monitor" / "eight" / bad).mkdir(parents=True)
    (place.home / "state" / "monitor" / "eight" / bad / "state.json").write_text("{")
    assert supervisor.look(place) is False and started == [ROW]


def test_what_todays_lead_spent_counts_against_the_limit(place: Place, tmp_path: Path) -> None:
    lead = place.home / "state" / "monitor" / f"lead-{ROW}"
    (lead / "runs").mkdir(parents=True)
    for name, text in (("cap", "50"), ("homes", ""), ("runs/1.given", "49.80")):
        (lead / name).write_text(text)
    assert go(place, Seat()) == "person:cost_limit" and asked(tmp_path) == []


def test_a_document_with_a_full_social_security_number_is_not_saved(place: Place, tmp_path: Path) -> None:
    word = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    said = "<w:body><w:p><w:r><w:t>Her number is 219-09-9999.</w:t></w:r></w:p></w:body>"
    with zipfile.ZipFile(tmp_path / "made.docx", "w") as made:
        made.writestr("word/document.xml", f"<w:document {word}>{said}</w:document>")
    agent = (tmp_path / "claude").read_text().replace("Paper.txt", "Paper.docx")
    copied = '(work / "Paper.docx").write_bytes((t / "made.docx").read_bytes())'
    (tmp_path / "claude").write_text(agent.replace('(work / "Paper.docx").write_text(f"draft {n}")', copied))
    seat = Seat()
    assert go(place, seat) == "person:check_failed"
    assert not seat.saved and not seat.replies and "person:check_failed" in closed(place)
    assert "ssn_in_file" in (place.home / "workrunner" / ROW / "check.json").read_text()


def test_at_the_cost_limit_it_stops_and_tells_smd(place: Place, tmp_path: Path) -> None:
    seat = Seat()
    script(tmp_path, [GOOD[0], ["Written.", 48.8], *GOOD[2:]])
    assert go(place, seat) == "person:cost_limit"
    assert len(asked(tmp_path)) == 2 and not seat.saved and not seat.replies
    (task,) = (place.home / "inbox").glob(f"pending-*-{ROW}-person.md")
    assert "cost limit" in task.read_text() and "person:cost_limit" in closed(place)
    assert f"monitor {ROW} cost_limit" in (tmp_path / "pages").read_text()


def test_a_stopped_step_is_started_again_once_then_smds(place: Place, tmp_path: Path, monkeypatch) -> None:
    started: list[str] = []
    monkeypatch.setattr(supervisor, "start", lambda _place, row: started.append(row))
    supervisor.look(place)  # new: its Coordinator is started, and no agent is asked
    assert started == [ROW] and asked(tmp_path) == []
    script(tmp_path, [["", 1], [f"RESTART {ROW}", 0.1], ["", 1], [f"SMD {ROW} It stopped twice at the plan.", 0.1]])
    assert go(place, Seat()) == "stopped:agent_failed"
    supervisor.look(place)
    assert started == [ROW, ROW] and "stopped (agent_failed)" in asked(tmp_path)[1][1]
    assert go(place, Seat()) == "stopped:agent_failed"
    supervisor.look(place)
    assert len(started) == 2 and "person:supervisor" in closed(place)


def test_switched_off_nothing_here_runs_and_todays_route_does(place: Place, tmp_path: Path, monkeypatch) -> None:
    flags = ["--seat-app", "hermes-x", "--repo", str(place.repo), "--model", "model-x"]
    monkeypatch.setattr(supervisor, "look", lambda _place: pytest.fail("looked with the switch off"))
    switch(place.repo, lead=True)
    assert supervisor.main(flags) == 0
    lock = "import fcntl, sys\ntry:\n    fcntl.flock(int(sys.argv[2]), 6)\nexcept OSError:\n    sys.exit(1)\n"
    (tmp_path / "flock").write_text(f"#!{sys.executable}\n{lock}")
    (tmp_path / "python").write_text(
        f'#!/bin/sh\necho "$2" >> {tmp_path}/ran\n[ "$3" != held ] || exit 3\n'
        f'[ "$2" != eight.supervisor ] || exit $(cat {tmp_path}/fails)\n'
    )
    (tmp_path / "flock").chmod(0o755), (tmp_path / "python").chmod(0o755)
    (tmp_path / "lib.sh").write_text("checkout_to_main() { :; }\n")
    for name, value in (("OPS_REPO", str(place.repo)), ("OPS_SEAT_APP", "hermes-x"), ("OPS_PY", f"{tmp_path}/python"),
                        ("OPS_CHECKOUT_LIB", f"{tmp_path}/lib.sh"), ("OPS_MONITOR_WAIT", "1")):  # fmt: skip
        monkeypatch.setenv(name, value)

    def tick(fails: int = 0, **more: bool) -> tuple[bool, bool]:
        """Whether the Supervisor ran, and whether today's lead did."""
        for old in ("ran", "asked"):
            (tmp_path / old).unlink(missing_ok=True)
        (tmp_path / "fails").write_text(str(fails))
        switch(place.repo, lead=True, model="model-x", **more)
        subprocess.run([str(OPERATOR / "ops-machine/bin/ops-monitor")], check=True, timeout=30)  # noqa: S603 - no shell: this checkout's own bin/ops-monitor
        ran = (tmp_path / "ran").read_text() if (tmp_path / "ran").exists() else ""
        return "eight.supervisor" in ran, any("lead-brief.md" in a[1] for a in asked(tmp_path))

    rec = Record(place, ROW)
    assert rec.take()  # switched off while it runs: today's lead does not start on it
    assert tick() == (False, False)
    rec.drop()
    assert tick(eight=True) == (True, False) and not (tmp_path / "pages").exists()
    for fails, pages in ((1, 1), (1, 1), (0, 1), (1, 2)):  # a failed look is paged once, until one works
        assert tick(fails, eight=True) == (True, False)
        assert (tmp_path / "pages").read_text().count("monitor_supervisor_failed") == pages
    assert tick() == (False, True)


def test_no_kind_of_document_is_named_in_the_pages_or_the_code() -> None:
    """The names are the registry's own; one the finish itself uses as a form of result is a word, not a kind."""
    kinds = yaml.safe_load((OPERATOR / "contracts" / "document-kinds.yaml").read_text())["kinds"]
    names = {k["key"] for k in kinds} - set(result_check.FORMS)
    assert len(names) > 10
    named = re.compile(r"\b(" + "|".join(n.replace("_", "[_ -]") for n in sorted(names)) + r")s?\b", re.I)
    for path in [*PAGES.glob("*.md"), PAGES.parent / "README.md", *PAGES.parent.rglob("*.py")]:
        assert not named.search(path.read_text()), path.name


def test_smds_notes_are_read_below_the_clients_own_words_and_prove_nothing() -> None:
    worker, checker = (" ".join((PAGES / p).read_text().split()) for p in ("worker.md", "checker.md"))
    assert (
        "smd-notes.txt, read it." in worker
        and "Never quote them, mention them to the client or call them the client's rule." in worker
    )
    assert (
        "It is never proof for a finding." in checker and "beginning NOTE DISAGREES, above the VERDICT line." in checker
    )


def test_another_persons_paper_never_lends_its_signer_to_the_work() -> None:
    lead, checker = (" ".join((PAGES / p).read_text().split()) for p in ("lead.md", "checker.md"))
    assert (
        "from another person's paper, name that person in the plan, and say that the caption, signature block and "
        "personal details are the signer's." in lead
    )
    assert "name, bar number or contact details left in the work from the paper it started from is WRONG." in checker
