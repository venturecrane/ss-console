"""The seat's half of a hand-over while the client has the Operator paused: the workspace is told, nothing new is begun,
and no email goes out until they resume.

Names from the plan: the codes ``seat_paused`` and ``seat_stop_unread``. The word the builder conforms to: ``row`` still
asks the broker, and its answer carries the code INSIDE the row, ``answer["row"]["seat_paused"]``, absent when nothing
holds. An answer refused outright would end the request in the ops workspace's take (``document_deliverables/plumbing/take.py``), so a
request handed over during a pause would be lost to it.

The second look, right before the reply is asked for, ends as a reply that did not go does today: the row closed, its
reply ``failed``, asked for again later and sent once.

Every value is invented."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tasks import handover_seat, seat_probes

OWED = "01JHANDOVER000000000000000"
FILE = {"file_id": "fi-1", "name": "Brief.docx", "bytes": 9, "sha256": "b" * 64}
HOLDS = [("HARD_STOP", "seat_paused"), ("unreadable", "seat_stop_unread")]
Stop = Callable[[str], None]


def put(db: Path, level: str) -> None:
    """The seat's stop file at a level, or one that cannot be read."""
    db.unlink(missing_ok=True)
    if level == "unreadable":
        db.write_bytes(b"not a database" * 100)
        return
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE sticky_stop_state (customer TEXT, persona TEXT, level TEXT, updated_at TEXT)")
    con.execute("INSERT INTO sticky_stop_state VALUES ('example-seat', 'one', ?, '2031-03-04')", (level,))
    con.commit()
    con.close()


@pytest.fixture
def stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Stop:
    db = tmp_path / "sticky_stop.db"
    monkeypatch.setenv("SMD_STICKY_STOP_DB_PATH", str(db))
    return lambda level: put(db, level)


class Broker:
    """The broker for one row: it closes the row once and sends its one reply once. ``then``: what happens on the seat
    as an action is answered."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.sent: list[str] = []
        self.closed = False
        self.then: dict[str, Callable[[], None]] = {}

    def __call__(self, ask: dict[str, Any]) -> dict[str, Any]:
        self.asked.append(ask["action"])
        got = getattr(self, ask["action"], lambda _ask: {"ok": True})(ask)
        self.then.pop(ask["action"], lambda: None)()
        return got

    def handed_row(self, _ask: dict[str, Any]) -> dict[str, Any]:
        if self.closed:
            return {"ok": False, "error": "already_delivered"}
        return {"ok": True, "row": {"id": OWED, "matter_id": "m-1"}, "supports": ["attach"]}

    def handed_deliver(self, _ask: dict[str, Any]) -> dict[str, Any]:
        was, self.closed = self.closed, True
        return {"ok": True, "delivered": not was} | ({"code": "already_delivered"} if was else {})

    def task_note_send(self, ask: dict[str, Any]) -> dict[str, Any]:
        if self.sent:
            return {"ok": True, "outcome": "already_sent"}
        self.sent.append(ask["job_id"])
        return {"ok": True, "outcome": "sent"}


@pytest.fixture
def broker() -> Broker:
    return Broker()


def record(tmp_path: Path, form: str = "new_document", **more: Any) -> str:
    path = tmp_path / "d.json"
    held = {"owed_id": OWED, "form": form, "files": [FILE] if form == "new_document" else [], "answer": []}
    path.write_text(json.dumps(held | {"message": "It is there."} | more))
    return str(path)


def deliver(path: str, broker: Broker) -> dict[str, Any]:
    return handover_seat.run(["deliver", path], broker, lambda: lambda _m, _f: "b" * 64)


# -- the row tells the workspace ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(("level", "word"), HOLDS)
def test_the_row_says_the_seat_is_paused_and_is_still_the_whole_row(
    level: str, word: str, stop: Stop, broker: Broker
) -> None:
    stop(level)
    got = handover_seat.run(["row", OWED], broker)
    assert got["ok"] is True and got["supports"] == ["attach"] and broker.asked == ["handed_row"]
    assert got["row"] == {"id": OWED, "matter_id": "m-1", "seat_paused": word}


@pytest.mark.parametrize("level", [None, "OK", "WARN", "SOFT_STOP"])
def test_the_row_of_a_seat_nobody_paused_is_the_brokers_own_answer(
    level: str | None, stop: Stop, broker: Broker
) -> None:
    if level:
        stop(level)
    assert handover_seat.run(["row", OWED], broker) == Broker().handed_row({})


def test_a_row_that_is_not_ours_is_refused_as_today_while_paused(stop: Stop, broker: Broker) -> None:
    stop("HARD_STOP")
    broker.closed = True
    assert handover_seat.run(["row", OWED], broker) == {"ok": False, "error": "already_delivered"}


@pytest.mark.parametrize("argv", [["mail", OWED], ["answered", OWED], ["answers", "<a@example.test>", "2031-03-04"]])
def test_what_only_reads_is_answered_while_paused(argv: list[str], stop: Stop, broker: Broker) -> None:
    stop("HARD_STOP")
    assert handover_seat.run(argv, broker) == {"ok": True} and len(broker.asked) == 1


# -- nothing is begun --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("level", "word"), HOLDS)
def test_a_stage_is_refused_before_the_broker_is_asked(level: str, word: str, stop: Stop, broker: Broker) -> None:
    stop(level)
    assert handover_seat.run(["stage", OWED, "01A"], broker) == {"ok": False, "error": word}
    assert broker.asked == []


@pytest.mark.parametrize(("level", "word"), HOLDS)
@pytest.mark.parametrize("form", ["new_document", "revision", "answer"])
def test_a_delivery_with_a_reply_is_refused_before_anything_is_asked(
    form: str, level: str, word: str, stop: Stop, broker: Broker, tmp_path: Path
) -> None:
    """Its files are not even read back: an unread file ends the row (``work_not_finished``), a pause must not."""
    stop(level)
    read: list[str] = []
    out = handover_seat.run(["deliver", record(tmp_path, form)], broker, lambda: lambda _m, f: read.append(f) or "")
    assert out == {"ok": False, "error": word}
    assert broker.asked == [] and read == [] and not broker.closed


def test_a_delivery_with_papers_spools_none_of_them(stop: Stop, broker: Broker, tmp_path: Path) -> None:
    stop("HARD_STOP")
    path = record(tmp_path, "answer", attach=[{"file_id": "f-1", "pages": "", "sha256": "a" * 64}])

    def client() -> Any:
        raise AssertionError("the firm's system was opened for a paper")

    out = handover_seat.run(["deliver", path], broker, client_of=client)
    assert out == {"ok": False, "error": "seat_paused"} and broker.asked == []


def test_after_resume_the_same_delivery_goes_once(stop: Stop, broker: Broker, tmp_path: Path) -> None:
    stop("HARD_STOP")
    deliver(record(tmp_path), broker)
    stop("OK")
    out = deliver(record(tmp_path), broker)
    assert out == {"ok": True, "delivered": True, "already": False, "reply": "sent"} and broker.sent == [OWED]


# -- the second look, right before the reply ---------------------------------------------------------------------------


@pytest.mark.parametrize("level", ["HARD_STOP", "unreadable"])
@pytest.mark.parametrize("during", ["handed_row", "handed_deliver"])
def test_a_pause_that_lands_during_the_delivery_stops_its_email(
    during: str, level: str, stop: Stop, broker: Broker, tmp_path: Path
) -> None:
    """Pressed as the files are read back, or as the row is closed. FALSIFIER: look only once, at the start, and the
    client's people get an email after Pause was pressed."""
    broker.then[during] = lambda: stop(level)
    out = deliver(record(tmp_path), broker)
    assert broker.sent == [] and "task_note_send" not in broker.asked
    if broker.closed:  # an ending the workspace knows: it asks for the reply again later
        assert out == {"ok": True, "delivered": True, "already": False, "reply": "failed"}
    else:
        assert out["error"] in ("seat_paused", "seat_stop_unread")
    stop("OK")
    assert deliver(record(tmp_path), broker)["reply"] == "sent" and broker.sent == [OWED]
    assert deliver(record(tmp_path), broker)["reply"] == "already_sent" and broker.sent == [OWED]


def test_a_row_closed_before_the_pause_has_no_reply_until_resume(stop: Stop, broker: Broker, tmp_path: Path) -> None:
    broker.then["handed_deliver"] = lambda: stop("HARD_STOP")
    deliver(record(tmp_path), broker)
    assert broker.closed
    assert deliver(record(tmp_path), broker) == {"ok": False, "error": "seat_paused"} and broker.sent == []


# -- the endings that send nothing -------------------------------------------------------------------------------------


@pytest.mark.parametrize("level", ["HARD_STOP", "unreadable"])
@pytest.mark.parametrize("more", [{"form": "nothing_asked"}, {"form": "already_answered", "answered_by": "m-9"}])
def test_an_ending_that_sends_nothing_still_closes_the_row(
    more: dict[str, str], level: str, stop: Stop, broker: Broker, tmp_path: Path
) -> None:
    stop(level)
    out = deliver(record(tmp_path, **more), broker)
    assert out == {"ok": True, "delivered": True, "already": False, "reply": "none"}
    assert broker.asked == ["handed_deliver"] and broker.closed


# -- one reader --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("level", [None, "OK", "WARN", "SOFT_STOP", "HARD_STOP", "unreadable"])
def test_the_task_work_kinds_and_the_hand_over_read_the_stop_alike(level: str | None, tmp_path: Path) -> None:
    """``seat_probes.sticky_level`` keeps its answers and is the one reader's own."""
    from operator_connector_sdk import seat_stop

    db = tmp_path / "s.db"
    if level:
        put(db, level)
    want = "unknown" if level == "unreadable" else level
    assert (seat_probes.sticky_level(str(db)), seat_stop.level(str(db))) == (want, want)


def test_the_task_work_kinds_reader_is_no_second_copy(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from operator_connector_sdk import seat_stop

    monkeypatch.setattr(seat_stop, "level", lambda _path=None: "SOFT_STOP")
    assert seat_probes.sticky_level(str(tmp_path / "none.db")) == "SOFT_STOP"
