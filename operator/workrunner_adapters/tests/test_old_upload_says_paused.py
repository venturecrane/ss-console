"""The old upload route's two "begin" programs ran every refusal into one answer, the pause among them: a paused
seat read as a refused version or a failed begin, and the save was given up instead of waiting for the resume
(found 2026-12-27). A write the seat could not record, the pause included, now leaves the program as it is raised,
so the workspace reads the pause by its token. Any other refusal is answered as before."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from workrunner_adapters import seat_scripts

TOKEN = "@@SMD-SEAT-PAUSED@@"
FAKE_RECORD = f"""
class WriteNotRecorded(Exception): pass
class SeatPaused(WriteNotRecorded):
    def __init__(self): super().__init__("{TOKEN}")
"""
FAKE_CLIENT = """
import os
from smokeball_connector.write_record import SeatPaused, WriteNotRecorded
class _Client:
    def _refuse(self, *a, **k):
        raise {"paused": SeatPaused(), "unrecorded": WriteNotRecorded("no row"), "other": ValueError("no")}[os.environ["HOW"]]
    begin_add_file = begin_add_file_version = _refuse
    def create_folder(self, *a, **k): return {"id": "fo-1"}
    def list_folders(self, *a, **k): return []
def build_client_from_env(): return _Client()
"""
PROGRAMS = {
    "a new file": (seat_scripts.BEGIN_FILE_SCRIPT, ["m-1", "fo-1", "Work", "A.pdf", "ab12"]),
    "a new version": (seat_scripts.BEGIN_VERSION_SCRIPT, ["m-1", "f-1", "v-1", "fo-1", "A.pdf", "ab12"]),
}
programs = pytest.mark.parametrize("which", PROGRAMS)


def run(tmp_path: Path, which: str, how: str) -> subprocess.CompletedProcess[str]:
    package = tmp_path / "smokeball_connector"
    package.mkdir()
    (package / "__init__.py").write_text("")
    (package / "write_record.py").write_text(FAKE_RECORD)
    (package / "client.py").write_text(FAKE_CLIENT)
    code, args = PROGRAMS[which]
    return subprocess.run(  # noqa: S603 - this interpreter, our own program text
        [sys.executable, "-c", code, *args],
        capture_output=True,
        text=True,
        env={"PYTHONPATH": str(tmp_path), "HOW": how},
        timeout=60,
        check=False,
    )


@programs
@pytest.mark.parametrize("how", ["paused", "unrecorded"])
def test_a_write_the_seat_could_not_record_is_not_answered_as_a_refusal(tmp_path: Path, which: str, how: str) -> None:
    done = run(tmp_path, which, how)
    assert "@@SEAT@@" not in done.stdout and done.returncode != 0
    assert (TOKEN in done.stderr) is (how == "paused")


@programs
def test_any_other_refusal_is_answered_as_before(tmp_path: Path, which: str) -> None:
    done = run(tmp_path, which, "other")
    assert '"error": "ValueError"' in done.stdout and TOKEN not in done.stdout + done.stderr
