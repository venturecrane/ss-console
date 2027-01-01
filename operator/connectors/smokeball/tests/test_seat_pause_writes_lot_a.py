"""While the client has the Operator paused, the connector starts no new save for a writer working around the gateway:
the firm's workspace, a person on the seat, the webhook reconciler.

The real client over an invented Smokeball and an invented broker socket. The stop is asked once for each save, before
its first write request; a save already begun is finished, so a pause leaves no file without its bytes.

Names from the plan: ``write_record.refuse_paused_write(method, path)``, ``write_record.SeatPaused`` (a
``WriteNotRecorded``), the token below. Names the builder conforms to: the message BEGINS with the token (the seat's call
script cuts an error at 300 characters) and ends "Nothing was sent."; an unreadable stop file raises that same
``SeatPaused``. The new file's own site is ``client.request`` and a version's is ``begin_add_file_version``.

Every value is invented."""

from __future__ import annotations

import hashlib
import json
import os
import socket
import sqlite3
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from smokeball_connector import write_record as wr
from smokeball_connector.client import SmokeballClient

TOKEN = "@@SMD-SEAT-PAUSED@@"
ENV = "SMD_STICKY_STOP_DB_PATH"
M, F, FOLDER = "0d3fffa2-03aa-4cf5-8e8c-2f77cb3c9d46", "f-1", "fo-1"
FILES = f"/matters/{M}/documents/files"
DATA = b"an invented page"


class Broker:
    """The broker's socket, keeping each audit row it is given."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.path = os.path.join(tempfile.mkdtemp(prefix="wr", dir="/tmp"), "b.sock")
        self._server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._server.bind(self.path)
        self._server.listen(8)
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            conn, _ = self._server.accept()
            with conn:
                buf = b""
                while not buf.endswith(b"\n"):
                    chunk = conn.recv(65_536)
                    if not chunk:
                        break
                    buf += chunk
                self.rows.append(json.loads(buf)["row"])
                conn.sendall(b'{"ok": true, "id": "r1"}\n')


class Firm:
    """An invented Smokeball: every request kept, in order; ``then`` runs when one named by it has been answered."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.then: dict[str, Callable[[], object]] = {}
        client = SmokeballClient.__new__(SmokeballClient)
        client.api_host = "https://api.test"
        client._account_id = None
        client._api_key = "k"
        client._token = "t"
        client._token_deadline = float("inf")
        client._http = httpx.Client(transport=httpx.MockTransport(self._answer))
        self.client = client

    def _answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        line = f"{request.method} {path}" if request.url.host == "api.test" else f"{request.method} store"
        self.asked.append(line)
        self.then.pop(line, lambda: None)()
        if line == "PUT store":
            return httpx.Response(200)
        if path.endswith("/upload"):
            return httpx.Response(200, json={"fileId": F, "uploadUrl": "https://s3.test/up"})
        if line == f"POST {FILES}":
            return httpx.Response(202, json={"fileId": "f-9", "uploadUrl": "https://s3.test/up"})
        if line == f"GET {FILES}/{F}":
            meta = {
                "versionId": "v-1",
                "isDeleted": False,
                "folder": {"id": FOLDER},
                "name": "A",
                "fileExtension": ".pdf",
            }
            return httpx.Response(200, json=meta)
        return httpx.Response(200, json={"id": "made-1", "value": []})

    def writes(self) -> list[str]:
        """What was sent that a client could see. A version's own begin is a GET, and asks for its address only to
        write to it, so it counts."""
        return [a for a in self.asked if not a.startswith("GET") or a.endswith("/upload")]


@pytest.fixture
def firm() -> Firm:
    return Firm()


@pytest.fixture
def broker(monkeypatch: pytest.MonkeyPatch) -> Broker:
    made = Broker()
    monkeypatch.setenv(wr.SOCKET_ENV, made.path)
    return made


@pytest.fixture
def stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
    """The seat's stop file, set to a level, or made one that cannot be read."""
    db = tmp_path / "sticky_stop.db"
    monkeypatch.setenv(ENV, str(db))

    def put(level: str) -> None:
        db.unlink(missing_ok=True)
        if level == "unreadable":
            db.write_bytes(b"not a database" * 100)
            return
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE sticky_stop_state (customer TEXT, persona TEXT, level TEXT, updated_at TEXT)")
        con.execute("INSERT INTO sticky_stop_state VALUES ('example-seat', 'one', ?, '2031-03-04')", (level,))
        con.commit()
        con.close()

    return put


@pytest.fixture(autouse=True)
def _a_named_writer(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (wr.SOCKET_ENV, wr.TASKS_TASK_MARKER_ENV, wr.PROOF_RUN_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(wr.ACTOR_ENV, "workspace:workrunner@example")
    monkeypatch.setattr(wr, "DEFAULT_SOCKET", "/tmp/wr-no-seat-here.sock")
    monkeypatch.setattr(wr, "_proc_cmdline", lambda _pid: "python -m pytest")


def folder(c: SmokeballClient) -> Any:
    return c.create_folder(M, "Drafts")


def new_file(c: SmokeballClient) -> Any:
    return c.add_file(M, "A.pdf", DATA, folder_id=FOLDER)


def version(c: SmokeballClient) -> Any:
    return c.add_file_version(M, F, DATA, expected_version="v-1", expected_folder=FOLDER, expected_name="A.pdf")


def begin_version(c: SmokeballClient) -> Any:
    sha = hashlib.sha256(DATA).hexdigest()
    return c.begin_add_file_version(M, F, sha, expected_version="v-1", expected_folder=FOLDER, expected_name="A.pdf")


def begin_file(c: SmokeballClient) -> Any:
    return c.begin_add_file(M, "A.pdf", hashlib.sha256(DATA).hexdigest(), folder_id=FOLDER)


SAVES = [folder, new_file, version, begin_file, begin_version]
WRITERS = ["workspace:workrunner@example", "workrunner", "seat-probe:someone@laptop", "webhook-reconciler:boot"]


def refused(act: Callable[[], Any]) -> Exception:
    """The refusal a paused write ends in, whatever type this build raises, so a missing name reads as a failure."""
    with pytest.raises(wr.WriteNotRecorded) as caught:
        act()
    assert type(caught.value).__name__ == "SeatPaused"
    return caught.value


# -- refused -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("save", SAVES, ids=lambda s: s.__name__)
def test_no_save_is_begun_while_paused(save: Callable[..., Any], firm: Firm, broker: Broker, stop: Any) -> None:
    """Nothing the client could see was asked for, and no audit row says a write was begun."""
    stop("HARD_STOP")
    said = str(refused(lambda: save(firm.client)))
    assert said.startswith(TOKEN) and said.endswith("Nothing was sent.")
    assert firm.writes() == [] and broker.rows == []


@pytest.mark.parametrize("writer", WRITERS)
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_every_named_writer_and_every_kind_of_write_is_refused(
    writer: str, method: str, firm: Firm, broker: Broker, stop: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(wr.ACTOR_ENV, writer)
    stop("HARD_STOP")
    refused(lambda: firm.client.request(method, "/tasks/t-1", json={"subject": "x"}))
    assert firm.asked == [] and broker.rows == []


@pytest.mark.parametrize("path", ["/webhooks", "/webhooks/w-1"])
def test_the_webhook_reconcilers_own_writes_are_refused(
    path: str, firm: Firm, broker: Broker, stop: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At boot it takes an old subscription away and makes a new one: neither, while paused."""
    monkeypatch.setenv(wr.ACTOR_ENV, "webhook-reconciler:boot")
    stop("HARD_STOP")
    refused(lambda: firm.client.request("DELETE" if path.endswith("1") else "POST", path, json={}))
    assert firm.asked == []


@pytest.mark.parametrize("save", SAVES, ids=lambda s: s.__name__)
def test_a_stop_file_that_cannot_be_read_holds_the_save_too(
    save: Callable[..., Any], firm: Firm, broker: Broker, stop: Any
) -> None:
    stop("unreadable")
    assert str(refused(lambda: save(firm.client))).startswith(TOKEN)
    assert firm.writes() == []


def test_the_question_asked_on_its_own(stop: Any) -> None:
    """The one function both sites call: silent for a read and for a seat nobody paused, a refusal otherwise."""
    wr.refuse_paused_write("POST", "/tasks")
    stop("HARD_STOP")
    wr.refuse_paused_write("get", "/tasks")
    with pytest.raises(wr.SeatPaused, match=TOKEN):
        wr.refuse_paused_write("post", "/tasks")


# -- once for each save, before it begins ------------------------------------------------------------------------------


def test_a_pause_after_a_new_files_record_lets_that_file_have_its_bytes(firm: Firm, broker: Broker, stop: Any) -> None:
    """A file's record is made, then its bytes are sent. FALSIFIER: ask again before the bytes, and the client is left a
    name with nothing in it, and the retry after resume makes a second file beside it."""
    firm.then[f"POST {FILES}"] = lambda: stop("HARD_STOP")
    new_file(firm.client)
    assert firm.writes() == [f"POST {FILES}", "PUT store"]
    assert [r["phase"] for r in broker.rows][-1] == "result"
    refused(lambda: new_file(firm.client))
    assert firm.writes() == [f"POST {FILES}", "PUT store"]


def test_a_pause_after_a_large_files_begin_lets_its_end_be_noted(firm: Firm, broker: Broker, stop: Any) -> None:
    """A large file's bytes go from the workspace itself between these two calls; the second only notes the first."""
    begun = begin_file(firm.client)
    stop("HARD_STOP")
    assert firm.client.end_upload(begun.write)["ok"] is True


def test_a_pause_after_a_versions_address_was_given_lets_that_version_finish(
    firm: Firm, broker: Broker, stop: Any
) -> None:
    firm.then[f"GET {FILES}/{F}/upload"] = lambda: stop("HARD_STOP")
    version(firm.client)
    assert firm.writes() == [f"GET {FILES}/{F}/upload", "PUT store"]


def test_a_pause_between_a_versions_compare_and_its_begin_is_seen(firm: Firm, broker: Broker, stop: Any) -> None:
    """The compare only reads. FALSIFIER: ask before the compare instead, and a pause that lands during it is missed."""
    firm.then[f"GET {FILES}/{F}"] = lambda: stop("HARD_STOP")
    refused(lambda: version(firm.client))
    assert firm.writes() == []


def test_a_file_the_client_changed_is_still_told_apart_from_a_pause(firm: Firm, stop: Any, broker: Broker) -> None:
    """The compare's own refusal and words stand while paused: the workspace must read the client's words, not wait."""
    stop("HARD_STOP")
    with pytest.raises(Exception, match="nothing sent$") as caught:
        firm.client.add_file_version(M, F, DATA, expected_version="v-0", expected_folder=FOLDER, expected_name="A.pdf")
    assert TOKEN not in str(caught.value) and firm.writes() == []


# -- never refused -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("level", ["HARD_STOP", "unreadable"])
def test_a_read_is_never_refused(level: str, firm: Firm, broker: Broker, stop: Any) -> None:
    stop(level)
    firm.client.request("GET", f"/matters/{M}")
    assert firm.asked == [f"GET /matters/{M}"]


@pytest.mark.parametrize("save", SAVES, ids=lambda s: s.__name__)
def test_the_operator_itself_is_never_asked_here(
    save: Callable[..., Any], firm: Firm, broker: Broker, stop: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gateway holds its own turns under a pause. A check here too would stop a turn halfway through its saves."""
    monkeypatch.setattr(wr, "_proc_cmdline", lambda _pid: "hermes -p operator gateway run")
    stop("HARD_STOP")
    save(firm.client)
    assert firm.writes()


@pytest.mark.parametrize("save", SAVES, ids=lambda s: s.__name__)
def test_a_child_of_the_seats_own_task_is_never_asked_here(
    save: Callable[..., Any], firm: Firm, broker: Broker, stop: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tasks daemon reads the stop itself before it starts a child."""
    monkeypatch.setattr(wr, "_user", lambda: wr.EXEMPT_USER)
    monkeypatch.setenv(wr.TASKS_TASK_MARKER_ENV, "01HEXAMPLE")
    stop("HARD_STOP")
    save(firm.client)
    assert firm.writes()


@pytest.mark.parametrize("level", [None, "OK", "WARN", "SOFT_STOP"])
@pytest.mark.parametrize("save", SAVES, ids=lambda s: s.__name__)
def test_a_seat_nobody_paused_saves_as_today(
    save: Callable[..., Any], level: str | None, firm: Firm, broker: Broker, stop: Any
) -> None:
    if level:
        stop(level)
    save(firm.client)
    assert firm.writes() and broker.rows[0]["phase"] == "intent"
