"""The daily workspace sweep (bin/ops-sweep) fails its check when the volume is nearly full: under
OPS_SWEEP_DISK_FLOOR_MB free (8192, twice the claim's floor), so the page comes before work-runner jobs are
skipped for space. Run under a fake HOME with nothing to delete and the selftest stood in for."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

BIN = Path(__file__).resolve().parents[2] / "bin"


def _sweep(tmp: Path, **env: str) -> subprocess.CompletedProcess[str]:
    home, fake = tmp / "home", tmp / "bin"
    home.mkdir(exist_ok=True)
    fake.mkdir(exist_ok=True)
    (fake / "ops-selftest").write_text("#!/bin/sh\necho selftest ok\n")
    (fake / "ops-selftest").chmod(0o755)
    full = {"PATH": os.environ["PATH"], "HOME": str(home), "OPS_FINISHER_BIN": str(fake), **env}
    return subprocess.run([str(BIN / "ops-sweep")], env=full, capture_output=True, text=True, check=False, timeout=60)  # noqa: S603 - the script under test


def test_a_volume_with_room_passes_and_says_how_much_is_free(tmp_path: Path) -> None:
    done = _sweep(tmp_path, OPS_SWEEP_FREE_MB="9000")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "9000MB free" in done.stdout and "FAIL" not in done.stdout


def test_a_volume_under_the_floor_fails_the_check_with_one_line(tmp_path: Path) -> None:
    done = _sweep(tmp_path, OPS_SWEEP_FREE_MB="8000")
    assert done.returncode == 1
    assert "FAIL volume: 8000MB free, under 8192MB" in done.stdout.splitlines()
    assert done.stdout.startswith("retention:")  # the rest of the sweep still ran


def test_without_a_stand_in_free_space_is_the_volumes_own(tmp_path: Path) -> None:
    """Without the stand-in, free MB is the volume's own (df -Pk on HOME, the available column, as the claim
    reads it): the line says what the disk itself reports, and a floor above it fails."""
    import re
    import shutil

    done = _sweep(tmp_path, OPS_SWEEP_DISK_FLOOR_MB="0")
    assert done.returncode == 0, done.stdout + done.stderr
    said = re.search(r"(\d+)MB free", done.stdout)
    assert said, done.stdout
    actual = shutil.disk_usage(tmp_path).free // (1024 * 1024)
    assert abs(int(said.group(1)) - actual) < 256  # the same disk, read a moment apart
    assert _sweep(tmp_path, OPS_SWEEP_DISK_FLOOR_MB=str(actual + 100_000)).returncode == 1


def test_an_old_inbox_note_goes_and_a_task_nobody_opened_stays(tmp_path: Path) -> None:
    inbox = tmp_path / "home" / "inbox"
    inbox.mkdir(parents=True)
    for name in ("pending-20310101T000000-42.md", "pending.md", "task-20310101T000000-7.md", "say-9.md"):
        (inbox / name).write_text("a note\n")
        os.utime(inbox / name, (1_000_000, 1_000_000))
    done = _sweep(tmp_path, OPS_SWEEP_FREE_MB="9000")
    assert done.returncode == 0, done.stdout + done.stderr
    assert sorted(p.name for p in inbox.iterdir()) == ["pending-20310101T000000-42.md", "pending.md"]


def test_a_delivered_row_past_retention_goes_with_its_laid_out_matter(tmp_path: Path) -> None:
    """FALSIFIER: remove the row's home alone and its laid-out matter beside it (prepare_reads ``matter_side``,
    client text) is kept for good; another row's is left. Needs GNU date (the workspace's), as retention does."""
    import pytest

    if subprocess.run(["date", "-d", "2020-01-01", "+%s"], capture_output=True, check=False).returncode:
        pytest.skip("retention reads dates with GNU date -d, as the workspace has it")
    wr = tmp_path / "home" / "workrunner"
    for row in ("01HINVENTEDROWAAAAAAAAAAAA", "01HINVENTEDROWBBBBBBBBBBBB"):
        (wr / row).mkdir(parents=True)
        (wr / ".matter" / row / "records").mkdir(parents=True)
        (wr / ".matter" / row / "records" / "page.txt").write_text("invented page text\n")
    (wr / "01HINVENTEDROWAAAAAAAAAAAA" / ".DELIVERED").write_text("2020-01-01\n")
    done = _sweep(tmp_path, OPS_SWEEP_FREE_MB="9000")
    assert done.returncode == 0, done.stdout + done.stderr
    assert sorted(p.name for p in (wr / ".matter").iterdir()) == ["01HINVENTEDROWBBBBBBBBBBBB"]
    assert not (wr / "01HINVENTEDROWAAAAAAAAAAAA").exists()
