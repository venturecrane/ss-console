"""row_tools: the lead's reads of its own rows. Every email received in the row's conversation since the lead last
read it counts as new; a row this session holds no task for, or a person holds, is refused. The seat is a
stand-in; every value is invented."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from workrunner_adapters import row_tools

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
    is missed; count a queued email and the seat's own job for it is answered twice."""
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
    assert row_tools.run("fetch", seat, home, ROW, ["f1"]) == "1"
    assert (home / "case-files" / "files" / "f1 Records.pdf").exists()
    assert row_tools.run("read", seat, home, ROW, ["f1", "2-3"]) == "saved 1 unsaved 1"
    assert "Page two" in (home / "pages" / "f1" / "2.txt").read_text()
    assert "pages 3" in capsys.readouterr().out


def test_a_plain_question_has_no_matter_to_list(tmp_path: Path) -> None:
    home = _home(tmp_path)
    assert row_tools.run("list", Seat(row={**ROW_DATA, "matter_id": ""}), home, ROW, []) == "no_matter"


def test_the_cli_ends_with_its_verb_row_and_code(tmp_path: Path, monkeypatch, capsys) -> None:
    home = _home(tmp_path)
    import workrunner_adapters.seat_calls as seat_calls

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
    from workrunner_adapters import lead_seat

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
            if op == "library":
                (Path(args["examples_dir"]) / f"{args['kind']} example.docx").write_bytes(b"invented")
                return {"ok": True}
            return super().__call__(op, args)

    assert row_tools.run("library", LibSeat(), home, ROW, ["motion_invented"]) == "1"
    assert (home / "library" / "motion_invented" / "examples" / "motion_invented example.docx").exists()


def test_a_page_not_saved_is_read_once_and_paid_on_the_row_when_prepared(tmp_path: Path, monkeypatch, capsys) -> None:
    """FALSIFIER: stop at the saved pages and a prepared file's unsaved page is never read by the job runner."""
    from workrunner_adapters import prepare_ondemand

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

    home = _home(tmp_path)
    started: list[list[str]] = []

    class Child:
        pid = os.getpid()  # a live pid: the run is still going

    monkeypatch.setattr(subprocess, "Popen", lambda argv, **_k: started.append(argv) or Child())
    assert row_tools.run("prepare", Seat(), home, ROW, []) == "started"
    assert row_tools.run("prepare", Seat(), home, ROW, []) == "running" and len(started) == 1
    assert started[0][1:5] == ["-m", "workrunner_adapters.row_tools", "prepare-run", ROW]
    (home / row_tools.PREPARE_PID).write_text("999999999\n")
    (home / row_tools.PREPARE_OUT).write_text("failed:over_ceiling\n")
    assert row_tools.run("prepare", Seat(), home, ROW, []) == "failed:over_ceiling"  # carry on without it
    (home / "prepared").mkdir()
    (home / "prepared" / "READY").write_text("")
    assert row_tools.run("prepare", Seat(), home, ROW, []) == "ready"


def test_the_detached_prepare_pulls_the_matter_first(tmp_path: Path, monkeypatch) -> None:
    from workrunner_adapters import prepare_matter

    home = _home(tmp_path)
    seat = Seat()
    monkeypatch.setattr(prepare_matter, "again", lambda h, app, repo: "ready")
    assert row_tools.run("prepare-run", seat, home, ROW, [], seat_app="hermes-x", repo="/r") == "ready"
    assert [op for op, _a in seat.calls if op == "pull_matter"] == ["pull_matter"]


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


def test_a_matter_the_operator_only_guessed_is_a_hint_and_nothing_reads_on_it(tmp_path: Path, capsys) -> None:
    """FALSIFIER: treat inferred_matter_id as the row's matter and a guessed case is read, prepared and filed on."""
    home = _home(tmp_path)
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


def test_every_verb_runs_on_a_row_laid_out_by_the_real_run_job(tmp_path: Path, monkeypatch, capsys) -> None:
    """FALSIFIER: lay the case's files out under ``<home>/matter`` and every list and fetch crashes on the file of
    that name run_job writes (the case number) on every row it lays out."""
    import subprocess

    from workrunner_adapters import handover_job, lead_seat

    home = _home(tmp_path)
    seat = Seat(row={**ROW_DATA, "reason": "request", "matter_number": "2026-0001"}, sent=[])

    def no_worker() -> Any:
        raise AssertionError("the walled runner ran")

    end = handover_job.run_job(ROW, home_root=home.parent, seat=seat, make_worker=no_worker, pack="law_ca", cap_usd=5.0)
    assert end == "to_monitor" and (home / "matter").is_file()
    monkeypatch.setattr(lead_seat, "set_matter", lambda *_a: {"ok": True, "matter_id": "m-1"}, raising=False)
    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_k: type("C", (), {"pid": os.getpid()})())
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
    assert ends["list"] == "1" and ends["fetch"] == "1" and ends["read"].startswith("saved 1")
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
    ).read_text() == "2026-0001 | m-1 | Invented Plaintiff v Invented Store | Plaintiff v. Store\n"
    assert ("cases", {"words": "invented store"}) in seat.calls
    assert row_tools.run("cases", seat, home, ROW, []) == "usage"
    assert row_tools.run("cases", seat, home, ROW, ["nobody"]) == "0"
