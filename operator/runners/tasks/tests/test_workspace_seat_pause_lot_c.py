"""A write the seat's pause refused, as the workspace's own door reads it: ``SeatPaused``, never an empty answer and
never a passing fault of the seat.

Names from the plan: ``workspace_seat.SeatPaused(SeatError)`` with an EMPTY message (the workspace's code for it is then
``seat_paused`` alone) and the token below, found in stdout or stderr. The token is looked for before the answer is read:
the call script prints an answer of its own, with the refusal inside it.

``test_seat_pause_joint_lot_c.py`` in document_deliverables/tests holds the same over the real programs' real output. Every value is
invented."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest

from document_deliverables.seat.wire import workspace_seat
from document_deliverables.seat.wire.seat import SeatError
from document_deliverables.seat.wire.workspace_seat import RemoteApiError, WorkspaceSeat

TOKEN = "@@SMD-SEAT-PAUSED@@"
SAID = f"{TOKEN} refused: POST /matters/m-1/documents/folders while the Operator is paused. Nothing was sent."
TRACE = f"Traceback (most recent call last):\nsmokeball_connector.write_record.SeatPaused: {SAID}\n"
#: What the call script prints for a refused write: its own answer, exit 0.
ANSWERED = "@@SEAT@@" + json.dumps({"ok": False, "status": None, "error": "SeatPaused", "why": SAID}) + "\n"


class Wire:
    """The commands' own layer: each one kept, every connector call answered alike, a placed file always taken."""

    def __init__(self) -> None:
        self.says = ("", "", 0)
        self.calls: list[list[str]] = []

    def run(self, argv: list[str], **kw: Any) -> subprocess.CompletedProcess[Any]:
        self.calls.append(argv)
        if argv[0] == "fly":
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        out, err, code = self.says
        return subprocess.CompletedProcess(argv, code, out, err)


@pytest.fixture
def wire(monkeypatch: pytest.MonkeyPatch) -> Wire:
    made = Wire()
    monkeypatch.setattr(workspace_seat.subprocess, "run", made.run)
    monkeypatch.setattr(workspace_seat.time, "sleep", lambda _s: None)
    return made


@pytest.fixture
def seat() -> WorkspaceSeat:
    return WorkspaceSeat("example-seat", probe=__file__)  # any file that is there: nothing is run


REFUSED = {
    "a program that broke on it": ("", TRACE, 1),
    "the call script's own answer": (ANSWERED, "", 0),
    "both": (ANSWERED, TRACE, 1),
    "words before it": ("a note\n" + ANSWERED, "Connecting to a machine...\n", 0),
}
refused = pytest.mark.parametrize("says", REFUSED.values(), ids=REFUSED.keys())


def paused(caught: pytest.ExceptionInfo[Any]) -> None:
    assert type(caught.value).__name__ == "SeatPaused" and str(caught.value) == ""


@refused
def test_a_refused_write_is_a_paused_seat_with_nothing_said(
    says: tuple[str, str, int], wire: Wire, seat: WorkspaceSeat
) -> None:
    wire.says = says
    with pytest.raises(SeatError) as caught:
        seat.connector("print('invented')", "m-1")
    paused(caught)
    assert len(wire.calls) == 1  # a write is never asked again here


@refused
def test_a_folder_is_never_answered_with_nothing(says: tuple[str, str, int], wire: Wire, seat: WorkspaceSeat) -> None:
    """FALSIFIER: read the refusal as an answer, and ``create_folder`` returns {} for a folder that is not there."""
    wire.says = says
    with pytest.raises(SeatError) as caught:
        seat.create_folder("m-1", "Drafts")
    paused(caught)


@refused
def test_a_file_is_never_answered_with_nothing(says: tuple[str, str, int], wire: Wire, seat: WorkspaceSeat) -> None:
    wire.says = says
    with pytest.raises(SeatError) as caught:
        seat.add_file("m-1", "fo-1", "A.pdf", b"invented")
    paused(caught)


@refused
def test_a_request_is_never_the_client_systems_own_refusal(
    says: tuple[str, str, int], wire: Wire, seat: WorkspaceSeat
) -> None:
    """``RemoteApiError`` says Smokeball refused the call, and the litigation stage goes on without it."""
    wire.says = says
    with pytest.raises(SeatError) as caught:
        seat.client.request("POST", "/matters/m-1/memos", json={"text": "x"})
    assert not isinstance(caught.value, RemoteApiError)
    paused(caught)


def test_any_other_failure_keeps_its_words(wire: Wire, seat: WorkspaceSeat) -> None:
    wire.says = ("", "RuntimeError: something else broke\n", 1)
    with pytest.raises(SeatError, match="seat call returned no payload: RuntimeError: something else broke") as caught:
        seat.connector("print('invented')")
    assert type(caught.value) is SeatError


@pytest.mark.parametrize(
    ("last", "kind"),
    [("httpx.ReadTimeout: The read timed out", "ReadTimeout"), ("smokeball_connector.client.WriteError: a: b", "WriteError"),
     ("KeyboardInterrupt", "KeyboardInterrupt"), ("RuntimeError: one\ntwo: three", "RuntimeError"),
     ("client.ApiError: HTTP 400: Invalid:\n  name\nInvented: bad\n  more\nWord", "ApiError")],
)  # fmt: skip
def test_a_program_that_broke_there_is_known_by_its_type(wire: Wire, seat: WorkspaceSeat, last: str, kind: str) -> None:
    trace = (
        'Traceback (most recent call last):\n  File "<string>", line 1, in <module>\n    send(path)\n    ~~~~^^^^^^\n'
    )
    wire.says = ("", f"Connecting to a machine...\n{trace}{last}\n", 1)
    with pytest.raises(SeatError) as caught:
        seat.connector("print('invented')")
    assert str(caught.value).split(":")[0] == f"seat call returned no payload {kind}"


def test_the_client_systems_own_refusal_keeps_its_status(wire: Wire, seat: WorkspaceSeat) -> None:
    answer = {"ok": False, "status": 409, "error": "SmokeballApiError", "why": "a conflict"}
    wire.says = ("@@SEAT@@" + json.dumps(answer) + "\n", "", 0)
    with pytest.raises(RemoteApiError) as caught:
        seat.client.request("POST", "/matters/m-1/memos")
    assert caught.value.status == 409


def test_a_good_answer_is_read_as_today(wire: Wire, seat: WorkspaceSeat) -> None:
    wire.says = ('@@SEAT@@{"ok": true, "value": {"id": "fo-9"}}\n', "", 0)
    assert seat.create_folder("m-1", "Drafts") == {"id": "fo-9"}
    assert seat.client.get("/matters/m-1") == {"id": "fo-9"}
