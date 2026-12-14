"""Each ssh seat call leaves a codes-only note of its seconds, how it ended, and every HTTP call the seat script made
to Smokeball before it ended (jobs/seat.py ``note_call``), even a call the seat's bound cut.

WHY (2026-12-14): a matter pull's link-mint call sat silent past its 300 s bound on a seat that was up, twice, and
nothing could say whether Smokeball answered slowly, answered 429 and was waited out, or never answered. Invented
statuses and timings; no url, matter or file name is ever in a note.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from jobs import seat as seat_mod


def _probe(tmp_path: Path, body: str) -> Path:
    """A stand-in for seat-probe.sh: prints what the seat script would, then exits as given."""
    probe = tmp_path / "seat-probe.sh"
    probe.write_text("#!/bin/sh\n" + body)
    probe.chmod(0o755)
    return probe


LINES = (
    'echo \'@@T@@{"k": "auth", "c": "200", "s": 0.4, "at": 0.0}\'\n'
    'echo \'@@T@@{"k": "api", "c": "429", "s": 0.2, "at": 0.5}\'\n'
    'echo \'@@T@@{"k": "api", "c": "ReadTimeout", "s": 30.0, "at": 30.7}\'\n'
)


def _notes(log: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_a_call_the_seats_bound_cut_still_notes_the_http_calls_it_made(tmp_path: Path) -> None:
    seat = seat_mod.SshSeat("example", probe=str(_probe(tmp_path, LINES + "exit 124\n")), timeout=30)
    seat.calls_log = tmp_path / "home" / "seat-calls.jsonl"
    with pytest.raises(Exception) as cut:
        seat.mint("m-1", ["f1", "f2"])
    assert type(cut.value).__name__ == "TimeoutExpired"
    (note,) = _notes(seat.calls_log)
    assert note["op"] == "mint" and note["end"] == "timeout_seat"
    assert note["http_codes"] == {"200": 1, "429": 1, "ReadTimeout": 1}
    assert [h["k"] for h in note["http"]] == ["auth", "api", "api"]


def test_an_answered_call_notes_ok_and_its_payload_is_unchanged(tmp_path: Path) -> None:
    body = (
        LINES[: LINES.index("\n") + 1] + 'echo \'@@SEAT@@{"files": [{"id": "f1", "url": "https://x.invalid/f1"}]}\'\n'
    )
    seat = seat_mod.SshSeat("example", probe=str(_probe(tmp_path, body)), timeout=30)
    seat.calls_log = tmp_path / "seat-calls.jsonl"
    assert seat.mint("m-1", ["f1"]) == [{"id": "f1", "url": "https://x.invalid/f1"}]
    (note,) = _notes(seat.calls_log)
    assert note["end"] == "ok" and note["http_codes"] == {"200": 1}
    assert "x.invalid" not in seat.calls_log.read_text()  # never a url, a matter or a file name


def test_no_log_named_notes_nothing(tmp_path: Path) -> None:
    seat = seat_mod.SshSeat("example", probe=str(_probe(tmp_path, LINES + "exit 124\n")), timeout=30)
    with pytest.raises(Exception):
        seat.mint("m-1", ["f1"])
    assert not list(tmp_path.glob("*.jsonl"))


FAKE_CLIENT = """
class _Resp:
    def __init__(self, status):
        self.status_code = status


class _Http:
    def __init__(self):
        self.statuses = iter([200, 429, 200])

    def request(self, method, url, **_k):
        got = next(self.statuses, None)
        if got is None:
            raise TimeoutError("read timed out")
        return _Resp(got)


class build_client_from_env:
    def __init__(self):
        self._http = _Http()

    def request(self, method, path):
        r = self._http.request(method, "https://api.invalid/secret-matter" + path)
        return {"downloadUrl": "u%d" % r.status_code, "name": "Invented name.pdf"}
"""


def test_the_seat_script_flushes_one_line_per_http_call_with_no_url(tmp_path: Path) -> None:
    """The script itself, run in a child with the connector's client stood in: every HTTP call it makes, an answered
    one, a 429 and one that raised, is a line before the payload, and the payload is as before."""
    pkg = tmp_path / "fake" / "smokeball_connector"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "client.py").write_text(FAKE_CLIENT)
    done = subprocess.run(  # noqa: S603 - this interpreter and the module's own script; no shell
        [sys.executable, "-c", seat_mod._SEAT_SCRIPT, "mint", "m-1", "f1,f2,f3,f4"],
        capture_output=True, text=True, timeout=60, check=True,
        env={**os.environ, "PYTHONPATH": str(tmp_path / "fake")},
    )  # fmt: skip
    text = done.stdout
    timed = [json.loads(line[len(seat_mod.TIMED) :]) for line in text.splitlines() if line.startswith(seat_mod.TIMED)]
    assert [t["c"] for t in timed] == ["200", "429", "200", "TimeoutError"]
    assert "secret-matter" not in text.split(seat_mod.SENTINEL)[0]  # the lines name no url
    payload = json.loads(text.split(seat_mod.SENTINEL, 1)[1])
    assert len(payload["files"]) == 4 and "error" in payload["files"][3]


def test_a_seat_call_never_hands_fly_the_callers_terminal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A sweep started from a terminal hands its tty to every child, and the replay children run in sessions of their
    own: the ssh seat's call spawns seat-probe.sh with stdin closed (DEVNULL), never inheriting it."""
    seen: list[dict[str, Any]] = []

    def run(argv: list[str], **kw: Any) -> Any:
        seen.append(kw)
        return subprocess.CompletedProcess(argv, 0, '@@SEAT@@{"files": []}', "")

    monkeypatch.setattr(seat_mod.subprocess, "run", run)
    seat = seat_mod.SshSeat("example", probe=str(_probe(tmp_path, "exit 0\n")), timeout=30)
    assert seat.mint("m-1", ["f1"]) == []
    assert seat_mod.subprocess.DEVNULL == seen[0]["stdin"]


def test_the_probe_never_asks_fly_for_a_terminal_on_the_machine(tmp_path: Path) -> None:
    """seat-probe.sh's ssh run asks for no pty, as the workspace's own seat calls already run (seat_calls ``_root``):
    run with a stand-in ``fly`` that records the arguments it was given."""
    probe = Path(__file__).resolve().parents[3] / "bin" / "seat-probe.sh"
    stub = tmp_path / "bin" / "fly"
    stub.parent.mkdir()
    stub.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{tmp_path}/fly-args"\nexit 0\n')
    stub.chmod(0o755)
    subprocess.run(  # noqa: S603 - the checkout's probe, a stand-in fly first on PATH
        [str(probe), "example", "true"], stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=True,
        env={**os.environ, "PATH": f"{stub.parent}:{os.environ.get('PATH', '')}"},
    )  # fmt: skip
    args = (tmp_path / "fly-args").read_text().splitlines()
    assert args[:2] == ["ssh", "console"] and "--pty=false" in args
