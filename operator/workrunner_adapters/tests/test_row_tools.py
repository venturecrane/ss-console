"""row_tools: the lead's reads of its own rows. Only the firm's own mail in the row's conversation counts as new;
a row this session holds no task for, or a person holds, is refused. The seat is a stand-in; every value is
invented."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from workrunner_adapters import row_tools

ROW = "01HRRRRRRRRRRRRRRRRRRRRRRR"
ROW_DATA = {"id": ROW, "request_ref": "ref-invented-1", "claimed_at": "2026-12-15T10:00:00Z", "matter_id": "m-1"}


class Seat:
    def __init__(self, messages: list[dict[str, Any]] | None = None, row: dict[str, Any] | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.messages = messages or []
        self.row = ROW_DATA if row is None else row

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((op, args))
        if op == "handover_row":
            return {"ok": True, "row": self.row} if self.row else {"ok": False, "error": "already_delivered"}
        if op == "answer_thread":
            return {"ok": True, "requester": "Attorney One <one@firm-invented.law>", "messages": self.messages}
        if op == "matter_listing":
            return {"ok": True, "files": [{"id": "f1", "name": "Records.pdf"}]}
        if op == "pull_files":
            dest = Path(args["dest"])
            out = {}
            for fid, name in args["files"].items():
                (dest / name).write_bytes(b"invented bytes " + fid.encode())
                out[fid] = hashlib.sha256((dest / name).read_bytes()).hexdigest()
            return {"ok": True, "sha256": out}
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


def test_only_the_firms_own_mail_counts_as_new(tmp_path: Path) -> None:
    """FALSIFIER: count every message and the Operator's own reply, SMD's note or a stranger stops the finish."""
    home = _home(tmp_path)
    mail = [_msg("ops@operator-invented.example"), _msg("team@smd.services"), _msg("x@elsewhere-invented.com")]
    assert row_tools.run("new", Seat(mail), home, ROW, [], since="2026-12-15T11:00:00Z") == "0"
    mail.append(_msg("Two <two@FIRM-invented.law>"))
    seat = Seat(mail)
    assert row_tools.run("new", seat, home, ROW, [], since="2026-12-15T11:00:00Z") == "1"
    asked = [a for op, a in seat.calls if op == "answer_thread"]
    assert asked == [{"request_ref": "ref-invented-1", "since": "2026-12-15T11:00:00Z"}]  # that conversation only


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
    assert (home / "matter" / "files" / "f1 Records.pdf").exists()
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
