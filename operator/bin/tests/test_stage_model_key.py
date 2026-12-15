"""SMD's own Anthropic key is never staged on a client's seat.

Runs the real lib/stage-model-key.sh with the two staging functions replaced by
recorders, for every authored seat, so a seat added later is covered unnamed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from bin.lib import seat_purpose
from bin.lib.secret_custody import _seat_suffix

_STEP = Path(__file__).resolve().parents[1] / "lib" / "stage-model-key.sh"
_SCRIPT = """
set -euo pipefail
log() { echo "LOG $*"; }
stage_secret_from_env() { echo "STAGED $1=$2"; }
prompt_and_set() { echo "GENERAL $1"; }
source "$1"
stage_model_key "$2" "$2"
"""


def _run(slug: str, **extra: str) -> str:
    child = {
        "PATH": os.environ["PATH"],
        "ANTHROPIC_API_KEY": "smd-own",
        "HOME": os.environ.get("HOME", "/tmp"),
        "MODEL_KEY_PYTHON": sys.executable,
        **extra,
    }
    argv = ["bash", "-c", _SCRIPT, "bash", str(_STEP), slug]
    res = subprocess.run(argv, capture_output=True, text=True, env=child, timeout=60)  # noqa: S603 - the repo's own script, fixed argv
    assert res.returncode == 0, res.stderr
    assert "smd-own" not in res.stdout
    return res.stdout


@pytest.mark.parametrize("slug", sorted(seat_purpose.load()))
def test_only_a_seat_smd_owns_may_fall_back_to_the_general_key(slug: str) -> None:
    out = _run(slug)
    clients = seat_purpose.purpose_of(slug) == "client"
    assert ("GENERAL ANTHROPIC_API_KEY" in out) == (not clients), out
    assert ("WARN" in out) == clients, out


@pytest.mark.parametrize("slug", sorted(seat_purpose.load()))
def test_the_seats_own_key_always_wins(slug: str) -> None:
    out = _run(slug, **{f"ANTHROPIC_API_KEY__{_seat_suffix(slug)}": "their-own"})
    assert out.strip() == "STAGED ANTHROPIC_API_KEY=their-own"


def test_a_seat_nobody_declared_is_treated_as_a_clients() -> None:
    out = _run("not-a-seat-yet")
    assert "GENERAL" not in out
    assert "purpose: unknown" in out


@pytest.mark.skipif(shutil.which("uv") is None, reason="the provisioner's own reader is uv; not on this machine")
def test_the_reader_the_provisioner_really_uses_can_read_the_seats() -> None:
    # FALSIFIER: read with the bare python3 and, where it has no PyYAML, every
    # seat SMD owns is refused the key it may use.
    own = next(s for s, e in sorted(seat_purpose.load().items()) if e["purpose"] != "client")
    assert "GENERAL" in _run(own, MODEL_KEY_PYTHON="")
