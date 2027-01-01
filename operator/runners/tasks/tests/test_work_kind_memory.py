"""machine.lane_memory_mb -> the kind cgroup cap env (tasks.work_kind_memory).

The entrypoint passes these words to the daemon; boot smoke counts
authored_bytes. Unauthored or out-of-bounds means no words, so every kind of work
keeps its code default exactly.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tasks import daemon, demand_work_kind, drafting_work_kind, litigation_work_kind, negotiation_work_kind
from tasks.medchron import work_kind as medchron_work_kind
from tasks.work_kind_memory import WORK_KIND_ENVS, authored_bytes, env_words

MIB = 1024 * 1024


def _doc(work_kinds: object) -> dict:
    return {"machine": {"size": "shared-cpu-1x", "memory_mb": 2048, "lane_memory_mb": work_kinds}}


def test_authored_caps_become_bytes() -> None:
    assert authored_bytes(_doc({"medchron": 1024, "demand": 512})) == {"medchron": 1024 * MIB, "demand": 512 * MIB}


def test_each_work_kind_is_optional() -> None:
    assert authored_bytes(_doc({"demand": 512})) == {"demand": 512 * MIB}


@pytest.mark.parametrize(
    "doc",
    [
        {},
        {"machine": {"memory_mb": 2048}},
        _doc(None),
        _doc("1024"),
        _doc({"medchron": 255}),
        _doc({"medchron": 8193}),
        _doc({"medchron": "1024"}),
        _doc({"medchron": 1024.5}),
        _doc({"medchron": True}),
    ],
)
def test_unauthored_or_invalid_means_the_code_default(doc: dict) -> None:
    assert authored_bytes(doc) == {}
    assert env_words(doc) == []


def test_demand_value_reaches_every_work_kind_that_can_create_the_shared_cgroup() -> None:
    # Drafting, litigation and negotiation each create the demand cgroup at
    # THEIR OWN cap when they run before the demand kind of work; a demand-only export
    # would let a 1 GiB default land in a cgroup authored at 512 MiB.
    assert set(WORK_KIND_ENVS["demand"]) == {
        demand_work_kind.MEMORY_ENV,
        drafting_work_kind.MEMORY_ENV,
        litigation_work_kind.MEMORY_ENV,
        negotiation_work_kind.MEMORY_ENV,
    }
    assert WORK_KIND_ENVS["medchron"] == (medchron_work_kind.MEMORY_MAX_ENV,)
    words = env_words(_doc({"demand": 512}))
    assert sorted(words) == sorted(f"{n}={512 * MIB}" for n in WORK_KIND_ENVS["demand"])


def test_cli_prints_the_words_the_entrypoint_passes(tmp_path: Path) -> None:
    yml = tmp_path / "customer.yaml"
    yml.write_text("machine:\n  memory_mb: 2048\n  lane_memory_mb: {medchron: 1024, demand: 512}\n")
    out = subprocess.run(  # noqa: S603 - argv is this interpreter, the module and a temp file
        [sys.executable, "-m", "tasks.work_kind_memory", str(yml)], capture_output=True, text=True, check=True
    ).stdout.split()
    assert f"SMD_MEDCHRON_MEMORY_MAX_BYTES={1024 * MIB}" in out
    assert f"SMD_DEMAND_MEMORY_MAX_BYTES={512 * MIB}" in out
    assert len(out) == 5


def test_cli_prints_nothing_for_a_missing_file(tmp_path: Path) -> None:
    done = subprocess.run(  # noqa: S603 - argv is this interpreter, the module and a temp path
        [sys.executable, "-m", "tasks.work_kind_memory", str(tmp_path / "absent.yaml")], capture_output=True, text=True
    )
    assert done.returncode == 0 and done.stdout == ""


@pytest.mark.parametrize(
    "kind_mod", [demand_work_kind, drafting_work_kind, litigation_work_kind, negotiation_work_kind]
)
def test_built_work_kinds_carry_the_authored_caps(
    kind_mod: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # What the entrypoint's `env NAME=BYTES ...` hands the daemon is what each
    # built kind holds as memory_max, the value _cgroup_preexec writes.
    for word in env_words(_doc({"medchron": 1024, "demand": 512})):
        name, value = word.split("=")
        monkeypatch.setenv(name, value)
    monkeypatch.setenv(daemon.SOCKET_ENV, str(tmp_path / "broker.sock"))
    monkeypatch.setenv("CUSTOMER_SLUG", "fixture-seat")
    monkeypatch.setenv(daemon.RUN_DIR_ENV, str(tmp_path))
    monkeypatch.setenv(kind_mod.QUEUE_ENV, str(tmp_path / "queue"))
    d = daemon.build()
    assert medchron_work_kind.build_work_kind(d).memory_max == 1024 * MIB
    work_kind = kind_mod.build_work_kind(d)
    assert work_kind is not None and work_kind.memory_max == 512 * MIB


# ---- seat check kind-memory-caps-leave-gateway-reserve, executed ----
# The check is operator/templates/work-kind-memory-caps-probe.py: the boot smoke
# ships its text over ssh and the in-image self-test runs /app's copy. It runs
# here as a seat would, with SMD_SEAT_ROOT pointing its seat paths at a tmp tree.

_PROBE = Path(__file__).resolve().parents[4] / "operator" / "templates" / "work-kind-memory-caps-probe.py"


def _run_smoke(
    tmp_path: Path, customer_yaml: str, *, live: dict[str, int] | None = None
) -> subprocess.CompletedProcess[str]:
    cfg, cg = tmp_path / "var/lib/smd-config", tmp_path / "sys/fs/cgroup"
    (cfg / "demand").mkdir(parents=True)
    cg.mkdir(parents=True)
    (cfg / "customer.yaml").write_text(customer_yaml)
    (cfg / "medchron-firm.yaml").write_text("{}\n")
    (cfg / "demand" / "demand-firm.yaml").write_text("{}\n")
    for name, limit in (live or {}).items():
        (cg / name).mkdir()
        (cg / name / "memory.max").write_text(f"{limit}\n")
    env = {**os.environ, "SMD_SEAT_ROOT": str(tmp_path)}
    # The program is this repo's own seat check, not untrusted input.
    return subprocess.run([sys.executable, str(_PROBE)], capture_output=True, text=True, env=env)  # noqa: S603 - repo-authored program


_PILOT = "machine:\n  memory_mb: 2048\n  lane_memory_mb: {medchron: 1024, demand: 512}\n"


def test_smoke_counts_the_authored_caps(tmp_path: Path) -> None:
    done = _run_smoke(tmp_path, _PILOT)
    assert done.returncode == 0, done.stderr


def test_smoke_reads_the_caps_in_the_new_word_too(tmp_path: Path) -> None:
    # FALSIFIER: hand the caps the file as written and the defaults are counted, which do not fit.
    done = _run_smoke(tmp_path, _PILOT.replace("lane_memory_mb", "work_memory_mb"))
    assert done.returncode == 0, done.stderr


def test_smoke_counts_the_code_defaults_when_unauthored(tmp_path: Path) -> None:
    # FALSIFIER: the 2560 + 1024 MiB defaults do not fit 2048 - 512.
    done = _run_smoke(tmp_path, "machine:\n  memory_mb: 2048\n")
    assert done.returncode == 1 and "gateway reserve" in done.stderr


def test_smoke_fails_an_authored_cap_that_does_not_fit(tmp_path: Path) -> None:
    done = _run_smoke(tmp_path, "machine:\n  memory_mb: 2048\n  lane_memory_mb: {medchron: 1536, demand: 512}\n")
    assert done.returncode == 1 and "gateway reserve" in done.stderr


def test_smoke_counts_the_shared_cgroup_when_only_litigation_is_staged(tmp_path: Path) -> None:
    # FALSIFIER: the litigation kind writes the demand cgroup (litigation_work_kind.MEMORY_ENV
    # is in WORK_KIND_ENVS["demand"]), so a seat staging only litigation-firm.yaml must
    # count the 1024 MiB default; 1024 - 512 leaves 512, so this exits non-zero.
    cfg = tmp_path / "var/lib/smd-config"
    (cfg / "litigation").mkdir(parents=True)
    (tmp_path / "sys/fs/cgroup").mkdir(parents=True)
    (cfg / "customer.yaml").write_text("machine:\n  memory_mb: 1024\n")
    (cfg / "litigation" / "litigation-firm.yaml").write_text("{}\n")
    env = {**os.environ, "SMD_SEAT_ROOT": str(tmp_path)}
    done = subprocess.run([sys.executable, str(_PROBE)], capture_output=True, text=True, env=env)  # noqa: S603 - repo-authored program
    assert done.returncode == 1 and "gateway reserve" in done.stderr


def test_smoke_live_cgroup_still_wins_over_the_authored_cap(tmp_path: Path) -> None:
    done = _run_smoke(tmp_path, _PILOT, live={"medchron": 2560 * MIB})
    assert done.returncode == 1 and "gateway reserve" in done.stderr
