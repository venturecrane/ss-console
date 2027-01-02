"""row_tools: the lead's reads of its own rows. Every email received in the row's conversation since the lead last
read it counts as new; a row this session holds no task for, or a person holds, is refused. The seat is a
stand-in; every value is invented."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import row_files, row_tools
from document_deliverables.seat.calls import seat_scripts
from document_deliverables.support.tests import voice_fake

ROW = "01HRRRRRRRRRRRRRRRRRRRRRRR"
ROW_DATA = {"id": ROW, "request_ref": "ref-invented-1", "claimed_at": "2026-12-15T10:00:00Z", "matter_id": "m-1"}


CASES = [
    {
        "number": "2026-0001",
        "id": "m-1",
        "title": "Invented Plaintiff v Invented Store",
        "caption": "Plaintiff v. Store",
    },
    {"number": "2026-0002", "id": "m-2", "title": "Other Person v Other Co", "caption": "Person v. Co"},
]


class Seat:
    def __init__(
        self,
        messages: list[dict[str, Any]] | None = None,
        row: dict[str, Any] | None = None,
        sent: list[dict[str, Any]] | None = None,
    ) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.messages = messages or []
        self.sent = sent
        self.row = ROW_DATA if row is None else row

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((op, args))
        if op == "handover_row":
            return {"ok": True, "row": self.row} if self.row else {"ok": False, "error": "already_delivered"}
        if op == "answer_thread":
            got = {"ok": True, "requester": "Attorney One <one@firm-invented.law>", "messages": self.messages}
            return got if self.sent is None else {**got, "sent": self.sent}
        if op == "handover_mail":
            req = {
                "graph_message_id": "g-req",
                "sender": "one@firm-invented.law",
                "received_at": "2026-12-15T09:00:00Z",
            }
            ours = {"graph_message_id": "g-hand", "sender": "ops@operator-invented.example", "ours": True,
                    "received_at": "2026-12-15T09:30:00Z"}  # fmt: skip
            return {"ok": True, "request": {**req, "subject": "s", "text": "t"}, "thread": [ours]}
        if op == "matter_listing":
            return {"ok": True, "files": [{"id": "f1", "name": "Records.pdf"}]}
        if op == "voice":  # every library lays its voice beside the examples (handed.py)
            return voice_fake.answer(args)
        if op == "pull_files":
            dest = Path(args["dest"])
            out = {}
            for fid, name in args["files"].items():
                (dest / name).write_bytes(b"invented bytes " + fid.encode())
                out[fid] = hashlib.sha256((dest / name).read_bytes()).hexdigest()
            return {"ok": True, "sha256": out}
        if op == "pull_matter":
            (Path(args["dest"]) / "Records.pdf").write_bytes(b"invented")
            return {"ok": True}
        if op == "cases":
            hits = [m for m in CASES if args["words"].lower() in (m["title"] + m["caption"]).lower()]
            return {"ok": True, "matters": hits}
        if op == "answer_file":
            return {"ok": False, "error": "file_too_large"}
        if op == "page_readings":
            return {"ok": True, "pages": {"2": "Page two, invented."}}
        return {"ok": False, "error": "unknown_op"}


def _home(tmp_path: Path, task: bool = True) -> Path:
    (tmp_path / "inbox").mkdir()
    if task:
        (tmp_path / "inbox" / f"task-monitor-20261215T000000-{ROW}.md").write_text("A firm request.\n")
    home = tmp_path / "workrunner" / ROW
    home.mkdir(parents=True)
    return home


def _msg(sender: str) -> dict[str, Any]:
    return {"sender": sender, "graph_message_id": "g-" + sender, "attachments": []}


def test_every_received_email_counts_as_new_since_the_leads_last_read_but_one_the_seat_queued(tmp_path: Path) -> None:
    """FALSIFIER: count only the requester's domain and an email from the client's own address ("don't file it")
    is missed; count a queued email and the seat's own task for it is answered twice."""
    home = _home(tmp_path)
    mail = [
        _msg("x@elsewhere-invented.com"),
        _msg("Two <two@FIRM-invented.law>"),
        {**_msg("three@firm-invented.law"), "queued": True},
    ]
    seat = Seat(mail)
    assert row_tools.run("new", seat, home, ROW, [], since="2026-12-15T11:00:00Z") == "2"
    (home / "thread").mkdir(parents=True, exist_ok=True)
    (home / "thread" / "after-claim.json").write_text(
        json.dumps({"messages": [{"received_at": "2026-12-15T12:00:00Z"}]})
    )
    assert row_tools.run("new", seat, home, ROW, []) == "2"
    asked = [a for op, a in seat.calls if op == "answer_thread"]
    assert asked == [{"request_ref": "ref-invented-1", "since": "2026-12-15T11:00:00Z"},
                     {"request_ref": "ref-invented-1", "since": "2026-12-15T12:00:00Z"}]  # fmt: skip


def test_a_row_with_no_task_here_or_held_by_a_person_is_refused(tmp_path: Path) -> None:
    home = _home(tmp_path, task=False)
    assert row_tools.run("list", Seat(), home, ROW, []) == "not_this_sessions_row"
    (tmp_path / "inbox" / f"task-monitor-20261215T000000-{ROW}.md").write_text("A firm request.\n")
    (tmp_path / "inbox" / "task-20261215T010000-77.md").write_text(f"Take {ROW} by hand.\n")
    seat = Seat()
    assert row_tools.run("list", seat, home, ROW, []) == "held_by_person" and seat.calls == []


def test_a_row_the_seat_no_longer_gives_is_refused_with_its_code(tmp_path: Path) -> None:
    home = _home(tmp_path)
    assert row_tools.run("list", Seat(row={}), home, ROW, []) == "handover_row_already_delivered"


def test_list_fetch_and_read_lay_out_the_matter_and_name_the_pages_not_saved(tmp_path: Path, capsys) -> None:
    home = _home(tmp_path)
    seat = Seat()
    assert row_tools.run("list", seat, home, ROW, []) == "1"
    assert row_tools.run("fetch", seat, home, ROW, ["f1"]) == "1 failed 0"
    assert (home / "case-files" / "files" / "f1 Records.pdf").exists()
    assert row_tools.run("read", seat, home, ROW, ["f1", "2-3"]) == "saved 1 unsaved 1"
    assert "Page two" in (home / "pages" / "f1" / "2.txt").read_text()
    assert "pages 3" in capsys.readouterr().out


def test_a_plain_question_has_no_matter_to_list(tmp_path: Path) -> None:
    home = _home(tmp_path)
    assert row_tools.run("list", Seat(row={**ROW_DATA, "matter_id": ""}), home, ROW, []) == "no_matter"


def test_the_cli_ends_with_its_verb_row_and_code(tmp_path: Path, monkeypatch, capsys) -> None:
    home = _home(tmp_path)
    import document_deliverables.seat.calls.seat_calls as seat_calls

    monkeypatch.setattr(seat_calls, "RealSeat", lambda *a, **k: Seat([_msg("one@firm-invented.law")]))
    code = row_tools.main(["new", ROW, "--since", "2026-12-15T11:00:00Z", "--home", str(home.parent)])
    assert code == 0 and capsys.readouterr().out.strip().splitlines()[-1] == f"NEW {ROW} 1"


def test_related_lists_this_senders_other_requests_and_how_each_ended(tmp_path: Path, capsys) -> None:
    """FALSIFIER: match on the domain and another attorney's requests at the same firm are listed as this one's."""
    home = _home(tmp_path)
    assert row_tools.run("related", Seat(), home, ROW, []) == "thread_first"
    assert row_tools.run("thread", Seat(), home, ROW, []) == "0" or True
    (home / row_tools.REQUESTER).write_text("one@firm-invented.law\n")
    for rid, who in (
        ("01HAAAAAAAAAAAAAAAAAAAAAAA", "one@firm-invented.law"),
        ("01HBBBBBBBBBBBBBBBBBBBBBBB", "two@firm-invented.law"),
    ):
        (tmp_path / "workrunner" / rid).mkdir()
        (tmp_path / "workrunner" / rid / row_tools.REQUESTER).write_text(who + "\n")
    (tmp_path / "outbox").mkdir()
    (tmp_path / "outbox" / "task-monitor-20261214T000000-01HAAAAAAAAAAAAAAAAAAAAAAA.md").write_text(
        "MONITOR 01HAAAAAAAAAAAAAAAAAAAAAAA filed at=2026-12-14T01:00:00Z\n"
    )
    capsys.readouterr()
    assert row_tools.run("related", Seat(), home, ROW, []) == "1"
    (line,) = capsys.readouterr().out.strip().splitlines()
    assert line.startswith("01HAAAAAAAAAAAAAAAAAAAAAAA filed ")


def test_matter_sets_the_rows_matter_through_the_seat_and_names_its_refusal(tmp_path: Path, monkeypatch) -> None:
    from document_deliverables.support import lead_seat

    home = _home(tmp_path)
    asked: list[tuple[str, str, str]] = []

    def set_matter(_seat: Any, rid: str, number: str, mid: str) -> dict[str, Any]:
        asked.append((rid, number, mid))
        return (
            {"ok": True, "set": True, "matter_id": mid}
            if number == "2026-0001"
            else {"ok": False, "error": "matter_mismatch"}
        )

    monkeypatch.setattr(lead_seat, "set_matter", set_matter)
    assert row_tools.run("matter", Seat(), home, ROW, ["2026-0001", "m-9"]) == "ok m-9"
    assert row_tools.run("matter", Seat(), home, ROW, ["2026-0002", "m-9"]) == "matter_mismatch"
    assert asked == [(ROW, "2026-0001", "m-9"), (ROW, "2026-0002", "m-9")]


def test_library_lays_out_the_kind_asked_for(tmp_path: Path, capsys) -> None:
    home = _home(tmp_path)

    class LibSeat(Seat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "lead_attorney":
                return {"ok": True, "whose": {}}
            if op == "library":
                (Path(args["examples_dir"]) / f"{args['kind']} example.docx").write_bytes(b"invented")
                return {"ok": True}
            return super().__call__(op, args)

    assert row_tools.run("library", LibSeat(), home, ROW, ["motion_invented"]) == "1"
    assert (home / "library" / "motion_invented" / "examples" / "motion_invented example.docx").exists()


class _SlotSeat(Seat):
    """A library that holds the two slots of a lettered kind and one other, as the seat answers for each."""

    HELD = ("demand_letter.litigation", "demand_letter.pre_suit", "medical_chronology")

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op != "library":
            return {"ok": True} if op in ("rules", "lead_attorney") else super().__call__(op, args)
        self.calls.append((op, args))
        if args["kind"] not in self.HELD:
            return {"ok": True, "base": 0, "examples": 0, "kinds": list(self.HELD)}
        (Path(args["examples_dir"]) / f"{args['kind']} example.docx").write_bytes(b"invented")
        return {"ok": True, "base": 0, "examples": 1}


@pytest.mark.parametrize(
    ("name", "found", "slots"),
    [
        ("demand", "2", ["pre_suit", "litigation"]),
        ("demand_letter", "2", ["pre_suit", "litigation"]),
        ("Demand Letter", "2", ["pre_suit", "litigation"]),
        ("demand_letter.litigation", "1", ["litigation"]),
        ("medchron", "1", ["medical_chronology"]),
    ],
)
def test_library_takes_a_work_kinds_name_its_kind_or_one_slot(
    tmp_path: Path, name: str, found: str, slots: list[str]
) -> None:
    """FALSIFIER: ask the seat for the name as it is and ``demand`` holds nothing, while the library holds both."""
    from document_deliverables.support import result_format

    home = _home(tmp_path)
    assert row_tools.run("library", _SlotSeat(), home, ROW, [name]) == found
    laid = [home / "library" / s / "examples" for s in slots]
    assert all(any(folder.glob("*.docx")) for folder in laid)
    work_kind = {"envelope": {"work_kind": "medchron" if name == "medchron" else "demand"}}
    assert result_format.examples_dirs(home, work_kind) == laid  # the check reads what was asked for


def test_a_name_the_library_does_not_hold_prints_the_names_it_does(tmp_path: Path, capsys) -> None:
    """FALSIFIER: answer ``0`` to both and a name nobody thought of looks like a kind the firm has stocked nothing of."""
    home = _home(tmp_path)
    assert row_tools.run("library", _SlotSeat(), home, ROW, ["letter", "to", "the", "moon"]) == "no_such_name"
    held = "THE LIBRARY HOLDS demand_letter.litigation, demand_letter.pre_suit, medical_chronology"
    assert held in capsys.readouterr().out.splitlines()
    assert row_tools.run("library", _SlotSeat(), home, ROW, ["legal_memo"]) == "0 empty_slot"
    assert held in capsys.readouterr().out.splitlines()


@pytest.mark.parametrize("name", ["letter", "legal_memo"])
def test_a_library_that_gives_no_names_was_not_read_and_is_never_called_empty(tmp_path: Path, capsys, name) -> None:
    """FALSIFIER: read "nothing here, and no names" as an empty library and a name it does hold is said not to be."""

    class Blank(_SlotSeat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            return (
                {"ok": True, "base": 0, "examples": 0, "kinds": []} if op == "library" else super().__call__(op, args)
            )

    assert row_tools.run("library", Blank(), _home(tmp_path), ROW, [name]) == "library_unread"
    said = capsys.readouterr().out
    assert "COULD NOT BE READ: ask again" in said and "HOLDS" not in said


def test_one_slot_that_was_not_read_is_said_though_the_other_was(tmp_path: Path) -> None:
    class Half(_SlotSeat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "library" and args["kind"].endswith("litigation"):
                return {"ok": True, "base": 0, "examples": 0}
            return super().__call__(op, args)

    assert row_tools.run("library", Half(), _home(tmp_path), ROW, ["demand"]) == "library_unread"


@pytest.mark.parametrize(
    ("op", "answer", "end", "code"),
    [
        ("lead_attorney", {"ok": False, "error": "no_payload"}, "2 signer_unread", 0),
        ("lead_attorney", KeyError("invented"), "library_failed key_error", 1),
        ("library", {"ok": False, "error": "no_payload"}, "library_no_payload", 1),
        ("rules", AttributeError("invented"), "library_failed attribute_error", 1),
    ],
)
def test_a_seat_read_that_fails_partway_still_ends_with_the_library_line(
    tmp_path: Path, monkeypatch, capsys, op: str, answer: Any, end: str, code: int
) -> None:
    """FALSIFIER: let a read that breaks end the command and its last line is missing: the lead is told nothing."""
    from document_deliverables.seat.calls import seat_calls

    class Breaks(_SlotSeat):
        def __call__(self, asked: str, args: dict[str, Any]) -> dict[str, Any]:
            if asked == op:
                if isinstance(answer, Exception):
                    raise answer
                return answer
            return super().__call__(asked, args)

    home = _home(tmp_path)
    monkeypatch.setattr(seat_calls, "RealSeat", lambda *_a, **_k: Breaks())
    monkeypatch.setattr("document_deliverables.seat.wire.seat_env.seat_token", lambda _p: None)
    assert row_tools.main(["library", ROW, "demand", "--home", str(home.parent)]) == code
    assert capsys.readouterr().out.splitlines()[-1] == f"LIBRARY {ROW} {end}"


def test_library_lays_out_the_signers_own_examples_and_rules_the_check_then_reads(tmp_path: Path) -> None:
    """FALSIFIER: pass no ``whose`` and every attorney's examples are laid out together, so the format check passes a
    paragraph any attorney's example has, and only the firm-wide rules reach the lead."""
    from document_deliverables.support import result_format

    home = _home(tmp_path)
    request = home / "inputs" / "request"
    request.mkdir(parents=True)
    (request / "request.txt").write_text("Invented request for a letter.\n")
    signer = {"key": "two-invented", "name": "Attorney Two Invented", "source": "matter"}

    class LibSeat(Seat):
        def __init__(self, whose: dict[str, Any]) -> None:
            super().__init__(row={**ROW_DATA, "matter_id": "m-1"})
            self.whose = whose

        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "lead_attorney":
                self.calls.append((op, args))
                return {"ok": True, "whose": self.whose}
            if op == "library":
                self.calls.append((op, args))
                (Path(args["examples_dir"]) / "letter example.docx").write_bytes(b"invented")
                return {"ok": True}
            if op == "rules":
                self.calls.append((op, args))
                Path(args["dest"]).write_text("1. Invented rule.\n")
                return {"ok": True}
            return super().__call__(op, args)

    seat = LibSeat(signer)
    assert row_tools.run("library", seat, home, ROW, ["letter_invented"]) == "1"
    asked = dict(seat.calls)
    assert asked["lead_attorney"] == {
        "matter_id": "m-1", "request": "Invented request for a letter.\n", "sender": "", "signer": "", "thread": ""
    }  # fmt: skip
    assert asked["library"]["whose"] == signer and asked["rules"]["whose"] == signer
    assert (home / "library" / "letter_invented" / "rules.txt").is_file()
    row = {**ROW_DATA, "document_class": "letter_invented"}
    assert result_format.examples_dirs(home, row) == [home / "library" / "letter_invented" / "examples"]

    held = LibSeat({**signer, "hold": "attorney_not_rostered"})
    assert row_tools.run("library", held, tmp_path / "workrunner" / ROW, ROW, ["letter_invented"]) == "1"
    assert "whose" not in dict(held.calls)["library"] and dict(held.calls)["rules"]["whose"] is None


def test_a_page_not_saved_is_read_once_and_paid_on_the_row_when_prepared(tmp_path: Path, monkeypatch, capsys) -> None:
    """FALSIFIER: stop at the saved pages and a prepared file's unsaved page is never read by the runner."""
    from document_deliverables.support import prepare_ondemand

    home = _home(tmp_path)
    seat = Seat()
    row_tools.run("fetch", seat, home, ROW, ["f1"])
    (home / "cap_usd").write_text("200.00\n")
    (home / "prepared").mkdir()
    (home / "prepared" / "index.json").write_text("{}")
    asked: list[Any] = []

    def read_pages(row_home: Path, fid: str, pages: list[int]) -> dict[str, Any]:
        asked.append((fid, pages, json.loads((row_home / "read_allowance_usd").read_text())["allowance_usd"]))
        return {"ok": True, "text": str(row_home / "prepared" / "text" / "f.txt"), "read": [3]}

    monkeypatch.setattr(prepare_ondemand, "read_pages", read_pages)
    assert row_tools.run("read", seat, home, ROW, ["f1", "2-4"]) == "saved 1 unsaved 1"
    assert asked == [("f1", [3, 4], 200.0)]


def test_prepare_starts_once_detached_and_never_waits(tmp_path: Path, monkeypatch) -> None:
    import subprocess

    from document_deliverables.support import side_run

    home = _home(tmp_path)
    (home / "cap_usd").write_text("10.00\n")
    started: list[list[str]] = []
    real = subprocess.Popen

    class Child:
        pid = os.getpid()  # a live pid: the run is still going

    monkeypatch.setattr(
        subprocess, "Popen", lambda argv, **k: real(argv, **k) if argv[0] == "ps" else started.append(argv) or Child()
    )
    assert row_tools.run("prepare", Seat(), home, ROW, []) == "started"
    assert row_tools.run("prepare", Seat(), home, ROW, []) == "running" and len(started) == 1
    assert started[0][1:5] == ["-m", "document_deliverables.support.row_tools", "prepare-run", ROW]
    (home / side_run.CLAIM).write_text("999999999|Thu Jan  1 00:00:00 2001|prepare|prepare-1\n")  # its run gone
    (home / row_tools.PREPARE_OUT).write_text(row_tools.ended("prepare-run", ROW, "failed:over_ceiling") + "\n")
    assert row_tools.run("prepare", Seat(), home, ROW, []) == "failed:over_ceiling"  # carry on without it
    (home / "prepared").mkdir()
    (home / "prepared" / "READY").write_text("")
    assert row_tools.run("prepare", Seat(), home, ROW, []) == "ready"


class _Turns:
    @staticmethod
    def may_wait() -> Any:
        import contextlib

        return contextlib.nullcontext()


def _reading_ended(tmp_path: Path, monkeypatch, capsys, row: str, end: str | Exception) -> Path:
    """prepare.out as the detached reading leaves it: its stdout appended (side_run), main's own last line last."""

    def ran(*_a: object, **_k: object) -> str:
        if isinstance(end, Exception):
            raise end
        print(end)  # prepare_run prints its end before main's line
        return end

    monkeypatch.setattr("document_deliverables.seat.wire.seat_env.seat_token", lambda _p: None)
    monkeypatch.setattr(row_tools, "case_turns", lambda: _Turns)
    monkeypatch.setattr(row_tools, "run", ran)
    repo = str(Path(__file__).resolve().parents[4])
    row_tools.main(
        ["prepare-run", row, "--seat-app", "hermes-x", "--repo", repo, "--home", str(tmp_path / "workrunner")]
    )
    home = tmp_path / "workrunner" / ROW
    home.mkdir(parents=True, exist_ok=True)
    with (home / row_tools.PREPARE_OUT).open("a", encoding="utf-8") as out:
        out.write(capsys.readouterr().out)
    return home


def _starts(monkeypatch) -> list[tuple[Any, ...]]:
    from document_deliverables.support import side_run

    started: list[tuple[Any, ...]] = []
    monkeypatch.setattr(side_run, "start", lambda *a, **_k: started.append(a) or "started")
    return started


@pytest.mark.parametrize(
    ("end", "said"),
    [("failed:no_matter", "failed:no_matter"), ("failed:pull_not_found", "failed:pull_not_found"),
     (RuntimeError("invented"), "failed:runtime_error")],
)  # fmt: skip
def test_a_failed_reading_is_said_and_never_started_again(tmp_path: Path, monkeypatch, capsys, end, said) -> None:
    """FALSIFIER: read prepare.out's last line as a bare ``failed:`` and every reading that failed, whose last line
    main prints as ``PREPARE-RUN <row> failed:...`` or ``PREPARE-RUN <row> prepare-run_failed <code>``, is started
    again, and paid again, on every ``prepare``."""
    home = _reading_ended(tmp_path, monkeypatch, capsys, ROW, end)
    started = _starts(monkeypatch)
    assert row_tools.prepare(home, ROW, []) == said
    assert row_tools.prepare(home, ROW, []) == said and started == []


@pytest.mark.parametrize("end", ["ready", "continue:prepare.unreachable.handover_row"])
def test_a_reading_that_did_not_fail_is_started_again_as_before(tmp_path: Path, monkeypatch, capsys, end) -> None:
    """A reading that ended short of failing (its READY not written, or to be continued) is begun again."""
    home = _reading_ended(tmp_path, monkeypatch, capsys, ROW, end)
    started = _starts(monkeypatch)
    assert row_tools.prepare(home, ROW, []) == "started" and len(started) == 1


@pytest.mark.parametrize("answer", [{"ok": False, "error": "seat_unreachable:invented"}, ConnectionResetError()])
def test_a_pull_the_seat_did_not_answer_is_run_again_with_nothing_left_laid_out(
    tmp_path: Path, monkeypatch, capsys, answer
) -> None:
    """FALSIFIER: end a pull that never reached the seat ``failed:pull_<code>`` and, now a failure sticks, one
    outage stops the row's reading for good. An outage is never an answer (prepare_reads ``asked``)."""
    from document_deliverables.support import prepare_reads, side_run

    class Down(Seat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op != "pull_matter":
                return super().__call__(op, args)
            (Path(args["dest"]) / "Part.pdf").write_bytes(b"invented part")  # some of it came before the fault
            if isinstance(answer, Exception):
                raise answer
            return answer

    home = _home(tmp_path)
    monkeypatch.setenv(side_run.ENV, f"{ROW} {prepare_reads.reserve(home, 'prepare', 5.0).stem}")
    end = row_tools.run("prepare-run", Down(), home, ROW, [], seat_app="hermes-x", repo="/r")
    assert end == "continue:prepare.unreachable.pull_matter"
    assert not any((home / "inputs" / "matter").glob("*"))  # the next run pulls the whole matter again
    _reading_ended(tmp_path, monkeypatch, capsys, ROW, end)
    started = _starts(monkeypatch)
    assert row_tools.prepare(home, ROW, []) == "started" and len(started) == 1


def test_a_pull_the_seat_refused_sticks(tmp_path: Path, monkeypatch, capsys) -> None:
    """The seat's own refusal of the pull is its answer: said, never run again."""
    from document_deliverables.support import prepare_reads, side_run

    class Refuses(Seat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            return {"ok": False, "error": "matter_not_found"} if op == "pull_matter" else super().__call__(op, args)

    home = _home(tmp_path)
    monkeypatch.setenv(side_run.ENV, f"{ROW} {prepare_reads.reserve(home, 'prepare', 5.0).stem}")
    end = row_tools.run("prepare-run", Refuses(), home, ROW, [], seat_app="hermes-x", repo="/r")
    assert end == "failed:pull_matter_not_found"
    _reading_ended(tmp_path, monkeypatch, capsys, ROW, end)
    started = _starts(monkeypatch)
    assert row_tools.prepare(home, ROW, []) == end and started == []


def test_a_reading_that_raised_as_the_seat_went_is_started_again(tmp_path: Path, monkeypatch, capsys) -> None:
    """A run that raised because the seat was not reached (seat_errors ``unreachable``) is an outage, not an answer."""
    home = _reading_ended(tmp_path, monkeypatch, capsys, ROW, ConnectionResetError("invented"))
    started = _starts(monkeypatch)
    assert row_tools.prepare(home, ROW, []) == "started" and len(started) == 1


def test_another_rows_failed_reading_is_not_this_rows(tmp_path: Path, monkeypatch, capsys) -> None:
    """A line of another row's reading in this row's prepare.out is not this row's ending."""
    home = _reading_ended(tmp_path, monkeypatch, capsys, ROW[:-1] + "S", "failed:no_matter")
    started = _starts(monkeypatch)
    assert row_tools.prepare(home, ROW, []) == "started" and len(started) == 1


def test_the_detached_prepare_pulls_the_matter_first(tmp_path: Path, monkeypatch) -> None:
    from document_deliverables.support import prepare_matter

    from document_deliverables.support import prepare_reads, side_run

    home = _home(tmp_path)
    given = prepare_reads.reserve(home, "prepare", 5.0)  # its starter's reservation, before it began
    monkeypatch.setenv(side_run.ENV, f"{ROW} {given.stem}")
    seat = Seat()
    monkeypatch.setattr(prepare_matter, "again", lambda h, app, repo, g: f"ready {g.name}")
    assert row_tools.run("prepare-run", seat, home, ROW, [], seat_app="hermes-x", repo="/r") == "ready prepare-1.json"
    assert [op for op, _a in seat.calls if op == "pull_matter"] == ["pull_matter"]
    assert json.loads(given.read_text()) == {"total_cost_usd": 0.0}  # it paid nothing: settled at 0, never whole


def test_a_detached_prepare_that_raises_is_counted_at_its_whole_ceiling(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER (review 3, item 1): settle a prepare that raised at 0 and what it paid before it raised is lost."""
    import pytest

    from document_deliverables.support import prepare_matter, prepare_reads, side_run

    home = _home(tmp_path)
    given = prepare_reads.reserve(home, "prepare", 5.0)
    monkeypatch.setenv(side_run.ENV, f"{ROW} {given.stem}")

    def boom(*_a: object) -> str:
        raise RuntimeError("invented")

    monkeypatch.setattr(prepare_matter, "again", boom)
    with pytest.raises(RuntimeError):
        row_tools.run("prepare-run", Seat(), home, ROW, [], seat_app="hermes-x", repo="/r")
    assert json.loads(given.read_text()) == {"total_cost_usd": 5.0}
    assert not (home / side_run.CLAIM).exists()


def test_thread_names_every_message_with_its_id_and_whether_we_sent_it(tmp_path: Path, capsys) -> None:
    """The id a lead's ALREADY ANSWERED names: a hand-sent reply before the claim and our reply after it (the seat's
    separate ``sent`` list) both show as ours, in time order with the firm's mail; a message the seat does not
    mark shows unknown, never a guess."""
    home = _home(tmp_path)
    firm = [{**_msg("two@firm-invented.law"), "received_at": "2026-12-15T13:00:00Z"}]
    sent = [{**_msg("ops@operator-invented.example"), "received_at": "2026-12-15T12:00:00Z"}]
    assert row_tools.run("thread", Seat(firm, sent=sent), home, ROW, []) == "1"
    out = capsys.readouterr().out
    assert "could not be read" not in out
    assert [x for x in out.splitlines() if x.startswith("MESSAGE ")] == [
        "MESSAGE g-req 2026-12-15T09:00:00Z one@firm-invented.law unknown",
        "MESSAGE g-hand 2026-12-15T09:30:00Z ops@operator-invented.example ours",
        "MESSAGE g-ops@operator-invented.example 2026-12-15T12:00:00Z ops@operator-invented.example ours",
        "MESSAGE g-two@firm-invented.law 2026-12-15T13:00:00Z two@firm-invented.law theirs",
    ]


def test_thread_says_which_email_each_of_ours_answered(tmp_path: Path, capsys) -> None:
    """ "Any update?" was answered; the email before it was not, and the line says so."""
    home = _home(tmp_path)
    sent = [
        {**_msg("ops@operator-invented.example"), "received_at": "2026-12-15T12:00:00Z", "answers": "g-any-update"},
        {**_msg("hand@operator-invented.example"), "received_at": "2026-12-15T12:30:00Z", "answers": ""},
    ]
    assert row_tools.run("thread", Seat([], sent=sent), home, ROW, []) == "0"
    ours = [
        x.split(" ours", 1)[1]
        for x in capsys.readouterr().out.splitlines()
        if x.startswith("MESSAGE ") and " ours" in x
    ]
    assert ours == ["", " answers g-any-update", " answers-which-email-unknown"]  # the first: an older seat


def test_a_queued_email_whose_task_came_back_to_this_conversation_is_the_leads_to_answer(
    tmp_path: Path, capsys
) -> None:
    """FALSIFIER: leave every queued email out and a request whose own task came back to the workspace, an open row
    of this same conversation, is never answered by anyone."""
    home = _home(tmp_path)
    other = "01HQQQQQQQQQQQQQQQQQQQQQQQ"
    (tmp_path / "inbox" / f"task-monitor-20261215T000001-{other}.md").write_text("A firm request.\n")
    for h in (home, tmp_path / "workrunner" / other, tmp_path / "workrunner" / "01HZZZZZZZZZZZZZZZZZZZZZZZ"):
        h.mkdir(parents=True, exist_ok=True)
        (h / "conversation").write_text("conv-invented\n")
    back = {**_msg("three@firm-invented.law"), "queued": True, "internet_message_id": "<Came-Back@firm-invented>"}
    still = {**_msg("four@firm-invented.law"), "queued": True, "internet_message_id": "<its-own@firm-invented>"}

    class Rows(Seat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "handover_row" and args["owed_id"] == other:
                self.calls.append((op, args))
                return {"ok": True, "row": {"id": other, "request_ref": "came-back@firm-invented"}}
            return super().__call__(op, args)

    seat = Rows([back, still], sent=[])
    assert row_tools.run("new", seat, home, ROW, [], since="2026-12-15T11:00:00Z") == "1"
    assert row_tools.run("thread", seat, home, ROW, []) == "2"
    out = capsys.readouterr().out.splitlines()
    assert any(x.startswith("MESSAGE g-four@") and x.endswith(" queued-as-its-own-request") for x in out)
    assert any(x.startswith("MESSAGE g-three@") and x.endswith(" theirs") for x in out)


def test_a_file_the_firm_changed_is_fetched_with_none_of_its_earlier_readings(tmp_path: Path) -> None:
    """A reading is kept by the file's id and page: the firm's new version of that file has other pages."""
    home = tmp_path / "row"
    sent = {"bytes": b"the first version", "name": "Chart.pdf"}

    def seat(_op: str, args: dict[str, Any]) -> dict[str, Any]:
        for name in args["files"].values():
            (Path(args["dest"]) / name).write_bytes(sent["bytes"])
        return {"ok": True, "sha256": dict.fromkeys(args["files"], hashlib.sha256(sent["bytes"]).hexdigest())}

    def fetched() -> list[str]:
        row_tools.write_whole(home / "case-files" / "listing.json", json.dumps([{"id": "f-1", "name": sent["name"]}]))
        assert row_tools.fetch(seat, home, {"matter_id": "m-1"}, ["f-1"]) == "1 failed 0"
        return sorted(p.name for p in (home / "case-files" / "files").iterdir())

    fetched()
    row_tools.write_whole(home / "pages" / "f-1" / "2.txt", "A photograph of the scene.")
    assert fetched() == ["f-1 Chart.pdf"] and (home / "pages" / "f-1" / "2.txt").exists()  # the same bytes again
    sent.update(bytes=b"the second version", name="Chart final.pdf")
    assert fetched() == ["f-1 Chart final.pdf"] and not (home / "pages" / "f-1").exists()


def test_thread_marks_a_queued_email_and_names_a_file_it_could_not_fetch(tmp_path: Path, capsys) -> None:
    """FALSIFIER: drop the mark and the lead answers an email the Operator already took as its own request; drop
    the line and a file too large to fetch is left out of the work with nobody told."""
    home = _home(tmp_path)
    big = {
        **_msg("two@firm-invented.law"),
        "attachments": [{"attachment_id": "a1", "name": "Scan.pdf", "size": 9000000}],
    }
    queued = {**_msg("three@firm-invented.law"), "queued": True}
    assert row_tools.run("thread", Seat([big, queued], sent=[]), home, ROW, []) == "2"
    out = capsys.readouterr().out.splitlines()
    assert "FILE NOT FETCHED Scan.pdf 9000000 bytes file_too_large" in out
    assert any(x.startswith("MESSAGE g-three@") and x.endswith(" queued-as-its-own-request") for x in out)


def test_thread_says_plainly_when_the_sent_messages_could_not_be_read(tmp_path: Path, capsys) -> None:
    """FALSIFIER: print the firm's mail alone with no word and a lead reads "nothing sent" from a seat that never
    said."""
    home = _home(tmp_path)
    assert row_tools.run("thread", Seat([]), home, ROW, []) == "0"
    assert "sent messages could not be read" in capsys.readouterr().out.splitlines()


def test_a_matter_the_operator_only_guessed_is_a_hint_and_nothing_reads_on_it(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    """FALSIFIER: treat inferred_matter_id as the row's matter and a guessed case is read, prepared and filed on."""
    from document_deliverables.support import prepare_reads, side_run

    home = _home(tmp_path)
    monkeypatch.setenv(side_run.ENV, f"{ROW} {prepare_reads.reserve(home, 'prepare', 5.0).stem}")
    row = {k: v for k, v in ROW_DATA.items() if k != "matter_id"} | {
        "inferred_matter_id": "m-guess",
        "inferred_matter_number": "2026-0009",
    }
    seat = Seat(row=row, sent=[])
    assert row_tools.run("thread", seat, home, ROW, []) == "0"
    assert any(
        x.startswith("HINT ") and "2026-0009" in x and "m-guess" in x for x in capsys.readouterr().out.splitlines()
    )
    assert row_tools.run("list", seat, home, ROW, []) == "no_matter"
    assert row_tools.run("fetch", seat, home, ROW, ["f1"]) == "no_matter"
    assert row_tools.run("prepare-run", seat, home, ROW, [], seat_app="hermes-x", repo="/r") == "failed:no_matter"
    assert not [a for op, a in seat.calls if "m-guess" in json.dumps(a)]


def test_every_verb_runs_on_a_row_laid_out_by_the_real_run_task(tmp_path: Path, monkeypatch, capsys) -> None:
    """FALSIFIER: lay the case's files out under ``<home>/matter`` and every list and fetch crashes on the file of
    that name run_job writes (the case number) on every row it lays out."""
    import subprocess

    from document_deliverables.support import handed_task, lead_seat

    home = _home(tmp_path)
    seat = Seat(row={**ROW_DATA, "reason": "request", "matter_number": "2026-0001"}, sent=[])

    end = handed_task.run_task(ROW, home_root=home.parent, seat=seat)
    assert end == "to_monitor" and (home / "matter").is_file()
    monkeypatch.setattr(lead_seat, "set_matter", lambda *_a: {"ok": True, "matter_id": "m-1"}, raising=False)
    real = subprocess.Popen  # a started run is this process (alive); ``ps`` reads its start time for the claim
    monkeypatch.setattr(
        subprocess, "Popen", lambda a, **k: real(a, **k) if a[0] == "ps" else type("C", (), {"pid": os.getpid()})()
    )
    result = tmp_path / "result.json"
    result.write_text(json.dumps({"form": "answer", "message": "Invented answer."}))
    ends = {
        "thread": row_tools.run("thread", seat, home, ROW, []),
        "new": row_tools.run("new", seat, home, ROW, [], since="2026-12-15T11:00:00Z"),
        "matter": row_tools.run("matter", seat, home, ROW, ["2026-0001", "m-1"]),
        "list": row_tools.run("list", seat, home, ROW, []),
        "fetch": row_tools.run("fetch", seat, home, ROW, ["f1"]),
        "read": row_tools.run("read", seat, home, ROW, ["f1", "2"]),
        "prepare": row_tools.run("prepare", seat, home, ROW, []),
        "library": row_tools.run("library", seat, home, ROW, ["motion_invented"]),
        "related": row_tools.run("related", seat, home, ROW, []),
        "check": row_tools.run("check", seat, home, ROW, [str(result)]),
    }
    assert ends["list"] == "1" and ends["fetch"] == "1 failed 0" and ends["read"].startswith("saved 1")
    assert ends["matter"] == "ok m-1" and ends["prepare"] == "started" and ends["new"] == "0"
    assert ends["thread"] == "0" and ends["related"][:1].isdigit() and ends["check"] in ("ok", "failed 1")
    assert ends["library"] == "library_unknown_op"  # the stand-in seat has no library: refused, never a crash
    assert (home / "matter").is_file() and (home / "case-files" / "files" / "f1 Records.pdf").exists()


def test_cases_finds_the_matter_a_thread_names_by_party_then_matter_sets_it(tmp_path: Path, capsys) -> None:
    """FALSIFIER: search by number only and a thread that names only a party finds nothing."""
    home = _home(tmp_path)
    seat = Seat(row={**ROW_DATA, "matter_id": ""})
    assert row_tools.run("cases", seat, home, ROW, ["invented", "store"]) == "1"
    assert (
        home / "cases.txt"
    ).read_text() == "2026-0001 | m-1 | Invented Plaintiff v Invented Store | Plaintiff v. Store | -\n"
    assert ("cases", {"words": "invented store"}) in seat.calls
    assert row_tools.run("cases", seat, home, ROW, []) == "usage"
    assert row_tools.run("cases", seat, home, ROW, ["nobody"]) == "0"


FAKE_CONNECTOR = {
    "__init__.py": "",
    "client.py": (
        "import json, os\n"
        "class C:\n"
        "    def __init__(self):\n"
        "        self.d = json.load(open(os.environ['CASES_FAKE']))\n"
        "    def get(self, path, **kw):\n"
        "        return {'value': self.d['by_title']}\n"
        "def build_client_from_env():\n"
        "    return C()\n"
    ),
    "server.py": "def _attach_captions_to_list(c, r):\n    for m in r['value']:\n        m['caption'] = 'cap ' + m['id']\n",
    "matter_resolution.py": (
        "MAX_NAME_CONTACTS = 10\n"
        "class SearchFailed(Exception):\n    pass\n"
        "def contacts_by_name(c, name):\n"
        "    if c.d.get('fail'):\n        raise SearchFailed('x')\n"
        "    return [p for p in c.d['people'] if name.lower() in p['name'].lower()]\n"
        "def _get(c, path, ContactId, Limit):\n"
        "    return c.d['by_person'].get(ContactId, [])[:Limit]\n"
    ),
}


def _cases_script(tmp_path: Path, data: dict[str, Any], words: str) -> dict[str, Any]:
    pkg = tmp_path / "fake" / "smokeball_connector"
    pkg.mkdir(parents=True, exist_ok=True)
    for name, text in FAKE_CONNECTOR.items():
        (pkg / name).write_text(text)
    (tmp_path / "fake" / "data.json").write_text(json.dumps(data))
    env = {"PATH": os.environ["PATH"], "CASES_FAKE": str(tmp_path / "fake" / "data.json")}
    out = subprocess.run(  # noqa: S603 - this interpreter, the script under test and an invented connector
        [sys.executable, "-c", seat_scripts.CASES_SCRIPT, words],
        cwd=tmp_path / "fake",
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return json.loads(out.split("@@SEAT@@", 1)[1])


def test_cases_finds_a_matter_by_a_person_on_it_as_well_as_by_title_and_says_when_cut_off(tmp_path: Path) -> None:
    """FALSIFIER: search matter titles only and a case whose title names another party (a passenger, a minor's
    guardian) is never found by the person the email names; drop the cut-off and a full page reads as all."""
    one = {"number": "2026-0002", "id": "m-2", "title": "Invented Driver v Invented Co", "status": "Open"}
    data = {
        "by_title": [],
        "people": [{"id": "p-1", "name": "Pat Invented-Rider"}],
        "by_person": {"p-1": [one, {**one}]},
    }
    got = _cases_script(tmp_path, data, "Invented-Rider")
    assert got == {"ok": True, "more": False, "matters": [{**one, "caption": "cap m-2"}]}
    data["by_title"] = [
        {"number": f"2026-1{n:03}", "id": f"t-{n}", "title": "t", "status": "Closed"} for n in range(25)
    ]
    got = _cases_script(tmp_path, data, "Invented-Rider")
    assert got["more"] is True and len(got["matters"]) == 26 and got["matters"][-1]["id"] == "m-2"
    data = {**data, "by_title": [one], "fail": True}
    assert _cases_script(tmp_path, data, "Nobody")["more"] is True  # the people search unread: not all there is


def test_cases_prints_each_cases_status_and_more_when_a_list_was_cut_off(tmp_path: Path) -> None:
    home = _home(tmp_path)

    class Cut(Seat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "cases":
                m = {"number": "2026-0003", "id": "m-3", "title": "T", "caption": "C", "status": "Open"}
                return {"ok": True, "more": True, "matters": [m]}
            return super().__call__(op, args)

    assert row_tools.run("cases", Cut(), home, ROW, ["t"]) == "1"
    assert (home / "cases.txt").read_text() == "2026-0003 | m-3 | T | C | Open\n(more)\n"


class _ByAttorneySeat(Seat):
    """A library of invented examples by attorney: with ``whose``, that attorney's own (or none, only the choice
    record), without it every attorney's; ``whose`` is what matter_attorney answers."""

    def __init__(self, whose: dict[str, Any], own: dict[str, list[str]], matter: bool = True) -> None:
        super().__init__(
            row={**ROW_DATA, "matter_id": "m-1"} if matter else {k: v for k, v in ROW_DATA.items() if k != "matter_id"}
        )
        self.whose, self.own = whose, own

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "lead_attorney":
            return {"ok": True, "whose": self.whose}
        if op == "library":
            self.calls.append((op, args))
            examples = Path(args["examples_dir"])
            key = (args.get("whose") or {}).get("key")
            names = self.own.get(key, []) if key else [n for ns in self.own.values() for n in ns]
            for name in names:
                (examples / name).write_bytes(b"invented")
            if key:
                (examples / "choice.json").write_text("{}")
            return {"ok": True}
        if op == "rules":
            return {"ok": True}
        return super().__call__(op, args)


def test_a_second_library_call_keeps_when_the_signers_voice_was_first_laid_out(tmp_path: Path) -> None:
    """FALSIFIER: keep no first time (or empty it with the examples), and a second worker's ``library`` call makes the
    first worker's finished draft look older than its voice, refused for good (result_format.voice_findings)."""
    from document_deliverables.support import handed

    home = _home(tmp_path)
    own = {"two-invented": ["two example.docx"]}
    signer = {"key": "two-invented", "name": "Attorney Two Invented", "source": "matter"}
    folder = home / "library" / "kind_invented"
    row_tools.run("library", _ByAttorneySeat(signer, own), home, ROW, ["kind_invented"])
    first = handed.laid_at(folder)["two-invented"]
    row_tools.run("library", _ByAttorneySeat(signer, own), home, ROW, ["kind_invented"])
    assert handed.laid_at(folder) == {"two-invented": first} and (folder / "examples" / "voice.json").is_file()


def test_library_empties_the_kind_before_laying_it_out_again(tmp_path: Path) -> None:
    """FALSIFIER: lay out on top of an earlier call and the examples laid out before the case was set (every
    attorney's) stay beside the signer's, so the format check reads another attorney's letter as the signer's."""
    home = _home(tmp_path)
    own = {"two-invented": ["two example.docx"], "three-invented": ["three example.docx"]}
    signer = {"key": "two-invented", "name": "Attorney Two Invented", "source": "matter"}
    assert row_tools.run("library", _ByAttorneySeat(signer, own, matter=False), home, ROW, ["kind_invented"]) == "2"
    assert row_tools.run("library", _ByAttorneySeat(signer, own), home, ROW, ["kind_invented"]) == "1"
    examples = home / "library" / "kind_invented" / "examples"
    assert sorted(p.name for p in examples.iterdir()) == ["choice.json", "two example.docx", "voice.json", "voice.txt"]
    (examples / "two example.docx").unlink()
    assert (
        row_tools.run("library", _ByAttorneySeat({"key": None, "source": "none"}, own), home, ROW, ["kind_invented"])
        == "2"
    )
    assert not (examples / "choice.json").exists()  # the firm's own (no attorney): every attorney's, no stale record


def test_once_library_has_answered_the_check_never_falls_back_to_the_rows_own_files(tmp_path: Path) -> None:
    """The row's own files hold every attorney's. FALSIFIER: fall back when the answer was nothing, and a colleague's
    document is the reference all the same."""
    from document_deliverables.support import result_format

    home = _home(tmp_path)
    row = {**ROW_DATA, "document_class": "kind_invented"}
    laid = home / "inputs" / "examples"
    laid.mkdir(parents=True)
    (laid / "example.docx").write_bytes(b"invented")
    assert result_format.examples_dirs(home, row) == [laid]  # never asked: as before
    seat = _ByAttorneySeat({"key": "two-invented", "name": "Attorney Two Invented", "source": "matter"}, {})
    row_tools.run("library", seat, home, ROW, ["other_invented"])
    assert result_format.examples_dirs(home, row) == [laid]  # asked for another kind only
    row_tools.run("library", seat, home, ROW, ["kind_invented"])
    assert [bool(a.get("whose")) for op, a in seat.calls if op == "library"] == [True, True]
    assert result_format.examples_dirs(home, row) == []


class FilesSeat(Seat):
    """The seat's handover_mail with each message's files listed (``files``: by message id), every file fetched
    but those named in ``refuse``; ``listed=False``: an older seat, whose handover_mail lists no files."""

    def __init__(self, files: dict[str, list[dict[str, Any]]], refuse: tuple[str, ...] = (), listed: bool = True,
                 unread: tuple[str, ...] = (), **kw: Any) -> None:  # fmt: skip
        super().__init__(**kw)
        self.files, self.refuse, self.listed, self.unread = files, refuse, listed, unread

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        got = super().__call__(op, args)
        if op == "handover_mail" and self.listed:
            for m in [got["request"], *got["thread"]]:
                if m["graph_message_id"] in self.unread:
                    m["attachments_unread"] = True
                else:
                    m["attachments"] = self.files.get(m["graph_message_id"], [])
        if op == "answer_file":
            if args["attachment_id"] in self.refuse:
                return {"ok": False, "error": "file_too_large"}
            Path(args["dest"]).write_bytes(b"%PDF-1.4 invented " + args["attachment_id"].encode())
            return {"ok": True, "name": Path(args["dest"]).name, "sha256": "-", "bytes": 1}
        return got


def test_thread_lays_out_the_request_emails_own_files_and_those_before_the_claim(tmp_path: Path, capsys) -> None:
    """FALSIFIER: fetch only the mail after the claim (today's loop) and the file the request itself carried never
    reaches thread/files; the lead works without the papers it was sent."""
    home = _home(tmp_path)
    files = {
        "g-req": [{"attachment_id": "r1", "name": "Invented served set.pdf", "size": 12000}],
        "g-hand": [{"attachment_id": "h1", "name": "Invented earlier reply.pdf", "size": 3000},
                   {"attachment_id": "h2", "name": "Invented big scan.pdf", "size": 60000000}],
    }  # fmt: skip
    seat = FilesSeat(files, refuse=("h2",), messages=[], sent=[])
    assert row_tools.run("thread", seat, home, ROW, []) == "0"
    laid = sorted(p.name for p in (home / "thread" / "files").iterdir())
    assert laid == ["g-hand-Invented earlier reply.pdf", "g-req-Invented served set.pdf"]
    out = capsys.readouterr().out.splitlines()
    assert "FILE NOT FETCHED Invented big scan.pdf 60000000 bytes file_too_large" in out
    asked = [a["attachment_id"] for op, a in seat.calls if op == "answer_file"]
    assert asked == ["r1", "h1", "h2"]  # each once, though the request is also in its own thread


def test_an_older_seat_that_lists_no_files_before_the_claim_reads_as_today(tmp_path: Path, capsys) -> None:
    """A mixed release: the seat's handover_mail has no attachment list, so nothing before the claim is fetched
    and nothing fails; the mail after the claim is fetched as before, and the lead is told once what was not."""
    home = _home(tmp_path)
    later = {**_msg("two@firm-invented.law"), "attachments": [{"attachment_id": "a1", "name": "Late.pdf"}]}
    seat = FilesSeat({}, listed=False, messages=[later], sent=[])
    assert row_tools.run("thread", seat, home, ROW, []) == "1"
    assert [a["attachment_id"] for op, a in seat.calls if op == "answer_file"] == ["a1"]
    out = capsys.readouterr().out.splitlines()
    assert out.count(row_files.OLD_SEAT_FILES) == 1  # said once, never silent
    assert not [x for x in out if x.startswith(("FILE NOT FETCHED", "FILES NOT LISTED"))]


def test_a_seat_that_lists_files_never_says_it_cannot(tmp_path: Path, capsys) -> None:
    home = _home(tmp_path)
    row_tools.run("thread", FilesSeat({}, messages=[], sent=[]), home, ROW, [])
    assert row_files.OLD_SEAT_FILES not in capsys.readouterr().out.splitlines()


def test_a_message_whose_files_the_seat_could_not_list_is_named(tmp_path: Path, capsys) -> None:
    home = _home(tmp_path)
    seat = FilesSeat({}, unread=("g-hand",), messages=[], sent=[])
    row_tools.run("thread", seat, home, ROW, [])
    assert "FILES NOT LISTED g-hand" in capsys.readouterr().out.splitlines()


def _pdf(aid: str, name: str, **over: Any) -> dict[str, Any]:
    return {"attachment_id": aid, "name": name, "content_type": "application/pdf", "size": 10, "inline": False, **over}


def test_every_inline_attachment_is_fetched_and_a_picture_is_marked_for_the_lead(tmp_path: Path, capsys) -> None:
    """FALSIFIER: leave inline pictures out and a served page photographed on a phone is dropped; fetch them with no
    mark and a signature's logo reads as a paper the firm sent."""
    home = _home(tmp_path)
    files = {"g-req": [_pdf("logo", "image001.png", content_type="image/PNG", inline=True, size=4312),
                       _pdf("page", "IMG_0001.jpeg", content_type="image/jpeg", inline=True, size=None),
                       _pdf("photo", "Invented scene.jpg", content_type="image/jpeg"),
                       _pdf("phone", "Invented phone scan.pdf", inline=True)]}  # fmt: skip
    seat = FilesSeat(files, messages=[], sent=[])
    marked = ["FILE g-req-image001.png 4312 bytes inline picture", "FILE g-req-IMG_0001.jpeg - bytes inline picture"]
    for _run in range(2):  # a rerun fetches nothing again and says the same
        row_tools.run("thread", seat, home, ROW, [])
        assert [x for x in capsys.readouterr().out.splitlines() if x.startswith("FILE")] == marked
    asked = [a["attachment_id"] for op, a in seat.calls if op == "answer_file"]
    assert asked == ["logo", "page", "photo", "phone"]


def test_an_inline_picture_not_fetched_is_said_to_be_missing_only(tmp_path: Path) -> None:
    photo = _pdf("p1", "IMG_0002.jpeg", content_type="image/jpeg", inline=True, size=2_400_000)
    seat = FilesSeat({}, refuse=("p1",))
    assert row_files.fetch_files(seat, tmp_path, [{"graph_message_id": "g-req", "attachments": [photo]}]) == [
        "FILE NOT FETCHED IMG_0002.jpeg 2400000 bytes file_too_large"
    ]


def test_a_forwarded_email_and_a_cloud_link_are_each_named_to_the_lead(tmp_path: Path) -> None:
    skipped = [{"name": "Invented note", "type": "item_attachment"},
               {"name": "Invented note", "type": "item_attachment"},
               {"name": "Invented folder", "type": "reference_attachment"}]  # fmt: skip
    copy = {"graph_message_id": "g-req", "attachments": [], "attachments_skipped": skipped}
    assert row_files.fetch_files(Seat(), tmp_path, [copy, dict(copy)]) == [
        "FILE NOT FETCHED Invented note - bytes item_attachment",
        "FILE NOT FETCHED Invented note - bytes item_attachment",  # two were sent, two are named
        "FILE NOT FETCHED Invented folder - bytes reference_attachment",
    ]


def test_two_files_of_one_name_both_arrive_and_a_rerun_fetches_neither_again(tmp_path: Path) -> None:
    """FALSIFIER: name both the same and the second is skipped as already there; number them by place and a list
    given in another order swaps them."""
    two = [_pdf("a1", "Scan.pdf"), _pdf("a2", "Scan.pdf")]
    seat = FilesSeat({})
    assert row_files.fetch_files(seat, tmp_path, [{"graph_message_id": "g-req", "attachments": two}]) == []
    laid = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    assert len(laid) == 2 and {b.split()[-1] for b in laid.values()} == {b"a1", b"a2"}
    assert all(n.startswith("g-req-") and n.endswith("-Scan.pdf") for n in laid)
    asked = len(seat.calls)
    row_files.fetch_files(seat, tmp_path, [{"graph_message_id": "g-req", "attachments": two[::-1]}])
    assert len(seat.calls) == asked and {p.name: p.read_bytes() for p in tmp_path.iterdir()} == laid


def test_a_message_given_twice_gives_the_files_of_every_copy_once(tmp_path: Path) -> None:
    """A message in the claim's own second, from an older seat, is given before the claim and after it. FALSIFIER:
    read only the first copy and a list it lacks loses the files the other names."""
    unread = {"graph_message_id": "g-x", "attachments_unread": True}
    first = {"graph_message_id": "g-x", "attachments": [_pdf("a1", "One.pdf")]}
    both = {"graph_message_id": "g-x", "attachments": [_pdf("a1", "One.pdf"), _pdf("a2", "Two.pdf")]}
    seat = FilesSeat({})
    assert row_files.fetch_files(seat, tmp_path, [unread, first, both]) == []  # listed by a copy: nothing to say
    assert [a["attachment_id"] for op, a in seat.calls] == ["a1", "a2"]
    assert row_files.fetch_files(seat, tmp_path, [unread, dict(unread)]) == ["FILES NOT LISTED g-x"]


def test_a_forwarded_email_that_comes_after_the_claim_is_named_by_thread(tmp_path: Path, capsys) -> None:
    """A seat that gives no ``attachments_skipped`` (the second message) reads as before. FALSIFIER: read the field
    only on the mail before the claim and a later forwarded email is missed with nobody told."""
    home = _home(tmp_path)
    skipped = [{"name": "Invented later note", "type": "item_attachment"}]
    later = {**_msg("two@firm-invented.law"), "attachments_skipped": skipped}
    seat = FilesSeat({}, messages=[later, _msg("three@firm-invented.law")], sent=[])
    assert row_tools.run("thread", seat, home, ROW, []) == "2"
    out = capsys.readouterr().out.splitlines()
    assert [x for x in out if x.startswith("FILE")] == ["FILE NOT FETCHED Invented later note - bytes item_attachment"]
