"""The publisher's check of an authored proofs file runs with only what the publisher puts on its path.

A module the runner gains and the publisher's path lacks refuses every file, so a revocation or a change of the
switch that hands requests to the workspace never reaches a seat (found in review, 2026-12-30). ``uv`` is a stand-in that runs the same command
on this Python with no installed package but yaml, so nothing installed here can hide a missing path."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
FILES = sorted(REPO.glob("operator/customers/*/kind-proofs.yaml"))
SWITCHED = "schema: 1\nlanes: {}\nrevoked: []\n"


def _validate(tmp_path: Path, file: Path) -> subprocess.CompletedProcess[str]:
    only, bin_dir = tmp_path / "only", tmp_path / "bin"
    only.mkdir()
    bin_dir.mkdir()
    (only / "yaml").symlink_to(Path(yaml.__file__).parent)
    uv = bin_dir / "uv"
    uv.write_text(
        '#!/bin/bash\nwhile [ "$1" != python3 ]; do shift; done; shift\n'
        f'PYTHONPATH="$PYTHONPATH:{only}" exec "{sys.executable}" -S "$@"\n'
    )
    uv.chmod(0o755)
    script = f'PATH="{bin_dir}:$PATH"; . "{REPO}/scripts/lib/kind-proofs-publish.sh"; lane_proofs_validate "{file}"'
    return subprocess.run(  # noqa: S603 - the repo's own shell helper on files this test wrote
        ["/bin/bash", "-c", script], capture_output=True, text=True, check=False
    )


def test_every_authored_file_passes(tmp_path: Path) -> None:
    assert FILES
    for n, file in enumerate(FILES):
        at = tmp_path / str(n)
        at.mkdir()
        got = _validate(at, file)
        assert got.returncode == 0, got.stdout + got.stderr


@pytest.mark.parametrize(
    ("said", "problem"),
    [
        ("handed_reasons: [request, no_reply]\nhanded_options: [whole_email]\n", ""),
        ("handed_reasons: [request]\nhandover_reasons: [request]\n", ""),
        ("handed_options: [whole_email]\n", "whole_email needs"),
        ("handed_reasons: [requests]\n", "must be a list of"),
        ("handed_reasons: [request]\nhandover_reasons: [no_reply]\n", "say different things"),
        ("handed_reason: [request]\n", "unknown top-level key"),
    ],
)
def test_the_switch_is_checked_by_either_name(tmp_path: Path, said: str, problem: str) -> None:
    file = tmp_path / "proofs.yaml"
    file.write_text(SWITCHED + said)
    got = _validate(tmp_path, file)
    assert (got.returncode == 0) is (problem == ""), got.stdout + got.stderr
    assert problem in got.stdout + got.stderr
