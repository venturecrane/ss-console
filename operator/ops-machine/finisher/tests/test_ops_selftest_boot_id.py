"""The workspace selftest reads the boot id; it does not test its size.

A file under /proc reports size 0 however much it holds, so ``[ -s /proc/sys/kernel/random/boot_id ]`` was
false on every workspace and the selftest always failed this check (2026-12-07), though the file reads fine.
Here the stand-in is a named pipe: it holds the id when read and reports size 0, as /proc does."""

from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path

BIN = Path(__file__).resolve().parents[2] / "bin"


def _check(tmp: Path, boot_id: Path) -> subprocess.CompletedProcess[str]:
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp), "OPS_BOOT_ID_FILE": str(boot_id)}
    argv = [str(BIN / "ops-selftest"), "--boot-id"]
    return subprocess.run(argv, env=env, capture_output=True, text=True, check=False, timeout=30)  # noqa: S603 - the script under test


def test_a_boot_id_that_reports_size_zero_but_reads_passes(tmp_path: Path) -> None:
    fifo = tmp_path / "boot_id"
    os.mkfifo(fifo)
    assert fifo.stat().st_size == 0

    def serve() -> None:
        with fifo.open("w") as fh:  # blocks until the check opens it to read
            fh.write("6f1c2d3e-0000-4000-8000-0123456789ab\n")

    writer = threading.Thread(target=serve, daemon=True)
    writer.start()
    done = _check(tmp_path, fifo)
    if writer.is_alive():  # the check never read it: free the writer so the test ends
        with fifo.open("r") as fh:
            fh.read()
    assert done.returncode == 0, done.stdout
    assert done.stdout.startswith("PASS boot id readable")


def test_an_empty_or_missing_boot_id_fails(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.write_text("")
    for path in (empty, tmp_path / "missing"):
        done = _check(tmp_path, path)
        assert done.returncode == 1 and done.stdout.startswith("FAIL no boot id"), done.stdout
