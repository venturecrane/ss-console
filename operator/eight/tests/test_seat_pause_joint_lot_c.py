"""Both halves of a pause together: the real programs the workspace runs on the seat (``plumbing/scripts.py`` and
``tasks.workspace_seat``), in a real process of their own, against a stop file that says paused, and what they really
printed read by the workspace's real seat, down to the one code it acts on.

Only two things are made up: the way in (``fly`` and the seat's probe, played here on this machine: nothing is reached)
and the client's system, a transport inside the seat's process that notes each request it is asked. The connector is this
tree's own.

Names from the plan: ``seat_paused`` at ``plumbing/seat.py`` ``error_code``; ``SMD_STICKY_STOP_DB_PATH``. One word for a
refused save whether the seat is paused or its stop file cannot be read, since the connector raises one refusal for both.

Every value is invented."""

from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from tasks import workspace_seat
from tasks.seat import SeatError
from tasks.workspace_seat import RemoteApiError, WorkspaceSeat

from eight.plumbing import seat as real
from eight.plumbing.scripts import PROGRAMS
from eight.tests.plumbing.fake_seat import ALLOWS, SETTINGS

REPO = Path(__file__).resolve().parents[3]
CONNECTORS = REPO / "operator" / "connectors"
SLUG, M, F, FOLDER = "example-seat", "0d3fffa2-03aa-4cf5-8e8c-2f77cb3c9d46", "f-1", "fo-1"
FILES = f"/matters/{M}/documents/files"
NEW = {"matter_id": M, "folder_id": FOLDER, "folder_name": "Work", "name": "A.pdf"}
VERSION = {"matter_id": M, "file_id": F, "version": "v-1", "folder_id": FOLDER, "name": "A.pdf"}
RUN = subprocess.run  # the real one, kept before anything is replaced
#: What stands where the seat's own client would be opened, before each program: the same client, this transport.
PRELUDE = """
import os, httpx
import smokeball_connector.client as _sc
def _answer(request):
    path, api = request.url.path, request.url.host == "api.test"
    line = f"{request.method} {path if api else 'store'}"
    with open(os.environ["FIRM_LOG"], "a") as log:
        log.write(line + "\\n")
    if not api:
        return httpx.Response(200)
    if path.endswith("/upload"):
        return httpx.Response(200, json={"fileId": "f-1", "uploadUrl": "https://s3.test/up"})
    if request.method == "POST" and path.endswith("/documents/files"):
        return httpx.Response(202, json={"fileId": "f-9", "uploadUrl": "https://s3.test/up"})
    if path.endswith("/documents/files/f-1"):
        return httpx.Response(200, json={"versionId": "v-1", "isDeleted": False, "folder": {"id": "fo-1"},
                                         "name": "A", "fileExtension": ".pdf"})
    return httpx.Response(200, json={"id": "made-1", "value": []})
def _client():
    c = _sc.SmokeballClient.__new__(_sc.SmokeballClient)
    c.api_host, c._account_id, c._api_key, c._token = "https://api.test", None, "k", "t"
    c._token_deadline = float("inf")
    c._http = httpx.Client(transport=httpx.MockTransport(_answer))
    return c
_sc.build_client_from_env = _client
"""


class Here:
    """The seat, played on this machine: a file placed for one command goes under ``at``, and a program run through the
    probe is run for real."""

    def __init__(self, at: Path) -> None:
        self.at, self.log, self.db = at, at / "asked.txt", at / "sticky_stop.db"
        self.settings = at / "customer.yaml"
        self.settings.write_text(SETTINGS.format(exposure=ALLOWS))
        self.done: list[subprocess.CompletedProcess[Any]] = []

    def run(self, argv: list[str], **kw: Any) -> subprocess.CompletedProcess[Any]:
        if argv[0] == "fly":
            command = argv[-1]
            if put := re.search(r"cat > \W*(/tmp/[\w.-]+)", command):
                self._own(put[1]).write_bytes(kw["input"])
            elif gone := re.search(r"rm -f \W*(/tmp/[\w.-]+)", command):
                self._own(gone[1]).unlink(missing_ok=True)
            else:
                raise AssertionError("a command this test does not play")
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        _probe, slug, _python, dash, code = argv
        assert (slug, dash) == (SLUG, "-c")
        env = {
            "PATH": os.environ["PATH"],
            "PYTHONPATH": os.pathsep.join(str(CONNECTORS / d) for d in ("smokeball", "_sdk", "_contract")),
            "SMD_DIRECT_WRITE_ACTOR": f"seat-probe:{workspace_seat.ACTOR}@example",
            "SMD_STICKY_STOP_DB_PATH": str(self.db),
            "SMD_CUSTOMER_YAML_PATH": str(self.settings),
            "SMD_EXPOSURE_OVERRIDE_DB_PATH": str(self.at / "exposure_override.db"),
            "FIRM_LOG": str(self.log),
        }
        # A path already under ``at`` is kept as it is: on Linux ``at`` is itself under /tmp.
        kept = code.replace(str(self.at), "\0").replace("/tmp/", f"{self.at}/").replace("\0", str(self.at))
        line = [sys.executable, "-c", PRELUDE + kept]
        done = RUN(line, capture_output=True, text=kw.get("text"), env=env, timeout=60, check=False)
        self.done.append(done)
        return done

    def _own(self, path: str) -> Path:
        return self.at / Path(path).name

    def stop(self, level: str) -> None:
        self.db.unlink(missing_ok=True)
        if level == "unreadable":
            self.db.write_bytes(b"not a database" * 100)
            return
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE sticky_stop_state (customer TEXT, persona TEXT, level TEXT, updated_at TEXT)")
        con.execute("INSERT INTO sticky_stop_state VALUES ('example-seat', 'one', ?, '2031-03-04')", (level,))
        con.commit()
        con.close()

    def writes(self) -> list[str]:
        """What a client could see. A version's address is asked for only to write to it, so it counts."""
        asked = self.log.read_text().splitlines() if self.log.exists() else []
        return [a for a in asked if not a.startswith("GET") or a.endswith("/upload")]


@pytest.fixture
def here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Here:
    made = Here(tmp_path)
    monkeypatch.setattr(subprocess, "run", made.run)
    monkeypatch.setattr(real.time, "sleep", lambda _s: None)
    return made


@pytest.fixture
def ours(here: Here) -> real.RealSeat:
    return real.RealSeat(f"hermes-{SLUG}", REPO, log=lambda _line: None)


@pytest.fixture
def paper(tmp_path: Path) -> str:
    path = tmp_path / "work.pdf"
    path.write_bytes(b"%PDF- invented")
    return str(path)


@pytest.fixture
def large(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every file is a large one, and its bytes go to a store that takes them. The addresses they went to."""
    put: list[str] = []
    monkeypatch.setattr(real, "MOST_BYTES", 4)
    monkeypatch.setattr(real.httpx, "put", lambda url, **_kw: put.append(url) or httpx.Response(200))
    return put


levels = pytest.mark.parametrize("level", ["HARD_STOP", "unreadable"])
SAVES = {"a folder": "make_folder", "a new file": "send_file", "a version": "send_version"}
saves = pytest.mark.parametrize("op", SAVES.values(), ids=SAVES.keys())


def ask(ours: real.RealSeat, op: str, paper: str) -> dict[str, Any]:
    args = {
        "make_folder": {"matter_id": M, "name": "Work"},
        "send_file": NEW | {"path": paper},
        "send_version": VERSION | {"path": paper},
    }[op]
    return ours.call(op, **args)


# -- the one path end to end -------------------------------------------------------------------------------------------


@levels
def test_the_real_send_file_against_a_paused_seat_ends_as_seat_paused(here: Here, paper: str, level: str) -> None:
    here.stop(level)
    placed = here.at / "smd-workrunner-0123"
    placed.write_bytes(Path(paper).read_bytes())
    seat = WorkspaceSeat(SLUG, probe=__file__)
    with pytest.raises(SeatError) as caught:
        seat.connector(PROGRAMS["send_file"], M, FOLDER, "Work", str(placed), "A.pdf")
    (done,) = here.done
    assert "@@SMD-SEAT-PAUSED@@" in done.stdout + done.stderr
    assert real.error_code(caught.value) == "seat_paused"
    assert here.writes() == [] and not placed.exists()


@levels
@saves
def test_every_save_of_a_paused_seat_is_refused_and_nothing_is_sent(
    here: Here, ours: real.RealSeat, paper: str, op: str, level: str
) -> None:
    here.stop(level)
    assert ask(ours, op, paper) == {"ok": False, "error": "seat_paused"}
    assert here.writes() == [] and len(here.done) == 1  # a write is asked once


@levels
@pytest.mark.parametrize("op", ["send_file", "send_version"])
def test_a_large_file_of_a_paused_seat_is_refused_as_paused(
    here: Here, ours: real.RealSeat, paper: str, large: list[str], op: str, level: str
) -> None:
    """FALSIFIER: ``begin_send_version`` answers whatever broke as ``version_refused``, so a paused revision was taken for
    a file the client changed."""
    here.stop(level)
    assert ask(ours, op, paper) == {"ok": False, "error": "seat_paused"}
    assert here.writes() == [] and large == []


# -- the job runner's own three calls ----------------------------------------------------------------------------------


@levels
def test_the_job_runners_own_writes_see_a_paused_seat_and_never_an_empty_answer(here: Here, level: str) -> None:
    here.stop(level)
    seat = WorkspaceSeat(SLUG, probe=__file__)
    asks: list[Callable[[], object]] = [
        lambda: seat.create_folder(M, "Work"),
        lambda: seat.add_file(M, FOLDER, "A.pdf", b"%PDF- invented"),
        lambda: seat.client.request("POST", f"/matters/{M}/memos", json={"text": "x"}),
    ]
    for one in asks:
        with pytest.raises(SeatError) as caught:
            one()
        assert not isinstance(caught.value, RemoteApiError) and real.error_code(caught.value) == "seat_paused"
    assert here.writes() == []


def test_the_job_runners_reads_go_on_while_paused(here: Here) -> None:
    here.stop("HARD_STOP")
    assert WorkspaceSeat(SLUG, probe=__file__).client.get(f"/matters/{M}") == {"id": "made-1", "value": []}


# -- a seat nobody paused ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("level", [None, "OK"])
@saves
def test_a_seat_nobody_paused_saves_as_today(
    here: Here, ours: real.RealSeat, paper: str, op: str, level: str | None
) -> None:
    if level:
        here.stop(level)
    assert ask(ours, op, paper)["ok"] is True
    assert here.writes()


@pytest.mark.parametrize("op", ["send_file", "send_version"])
def test_a_large_file_goes_as_today(here: Here, ours: real.RealSeat, paper: str, large: list[str], op: str) -> None:
    here.stop("OK")
    assert ask(ours, op, paper)["ok"] is True and large == ["https://s3.test/up"]


@pytest.mark.parametrize("size", ["small", "large"])
def test_a_file_the_client_changed_is_still_told_apart_from_a_pause(
    here: Here, ours: real.RealSeat, paper: str, size: str, request: pytest.FixtureRequest
) -> None:
    if size == "large":
        request.getfixturevalue("large")
    here.stop("OK")
    got = ours.call("send_version", **(VERSION | {"version": "v-0", "path": paper}))
    assert got == {"ok": False, "error": "version_refused"} and here.writes() == []
