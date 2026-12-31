"""The lane-proofs validator runs where the connector SDK is not installed (Deploy's publish step:
``scripts/lib/kind-proofs-publish.sh``). 2026-12-26: ``seat_probes`` loaded the SDK's stop reader at import, the
validator could not start, and no seat's settings were published until it was put right."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

TASKS = Path(__file__).resolve().parents[1]
CUSTOMERS = TASKS.parents[1] / "customers"
#: The SDK cannot be loaded in the child: a None entry makes every import of it fail.
NO_SDK = "import sys; sys.modules['operator_connector_sdk'] = None\n"


def run(code: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - this interpreter, our own text
        [sys.executable, "-c", NO_SDK + code], capture_output=True, text=True, cwd=TASKS, timeout=120, check=False
    )


def test_work_kind_proof_loads_where_the_sdk_is_not_installed() -> None:
    done = run("import tasks.work_kind_proof")
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("seat", sorted(p.parent.name for p in CUSTOMERS.glob("*/lane-proofs.yaml")))
def test_every_seats_work_kind_proofs_validate_where_the_sdk_is_not_installed(seat: str) -> None:
    path = CUSTOMERS / seat / "lane-proofs.yaml"
    done = run(
        f"import runpy, sys; sys.argv = ['work_kind_proof', {str(path)!r}]; runpy.run_module('tasks.work_kind_proof', run_name='__main__')"
    )
    assert "operator_connector_sdk" not in done.stderr, done.stderr
    assert done.returncode == 0, done.stdout + done.stderr


def test_falsifier_the_child_really_cannot_load_the_sdk() -> None:
    done = run("import operator_connector_sdk")
    assert done.returncode != 0 and "operator_connector_sdk" in done.stderr
