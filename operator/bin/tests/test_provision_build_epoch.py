"""Guard `provision-customer.sh --build` against an older volume layout (2026-12-10).

`--build` deploys this checkout straight onto a seat, outside `fleet release`
and its epoch rule. Hermes v1.0 migrates each seat's state.db one way (volume
epoch 3), so a checkout from before that bump, built onto a seat already on an
epoch-3 image, would boot a v0.22.5 gateway on a migrated store. These tests pin:

  1. `fleet build-epoch`: a checkout epoch LOWER than the seat's image is
     refused (exit 4); equal or higher passes; a seat with no Machine passes; an
     image no release row names counts as epoch 1; Fly unreadable is exit 3.
  2. lib/build-epoch-guard.sh maps those exits: 0 passes, 4 refuses with no
     override, 3 refuses unless SS_ALLOW_UNREAD_BUILD_EPOCH=1.
  3. provision-customer.sh runs the guard on the --build path, before step 7.

Run::

    cd operator && python -m pytest bin/tests/test_provision_build_epoch.py -v
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from bin.lib.fleet import cli
from bin.lib.fleet.runner import ToolingError
from bin.tests.fleet_fakes import FakeFly, FakeR2, FakeStore, release

_BIN = Path(__file__).resolve().parents[1]
_LIB = _BIN / "lib" / "build-epoch-guard.sh"
_SCRIPT = _BIN / "provision-customer.sh"
SEAT_IMAGE = "registry.fly.io/hermes-scott:deployment-OLD"


def _ctx(tmp_path: Path, checkout_epoch: int | None, running_epoch: int | None, fly: FakeFly | None = None) -> cli.Ctx:
    if checkout_epoch is not None:
        (tmp_path / "operator/fleet").mkdir(parents=True, exist_ok=True)
        (tmp_path / "operator/fleet/volume-epoch").write_text(f"{checkout_epoch}\n")
    store = FakeStore()
    if running_epoch is not None:
        store.insert_release(release(image_ref=SEAT_IMAGE, image_digest=None, volume_epoch=running_epoch))
    return cli.Ctx(tmp_path, None, store, FakeR2(), fly or FakeFly(), log=lambda m: None)  # type: ignore[arg-type]


def test_a_lower_checkout_epoch_is_refused(tmp_path: Path) -> None:
    assert cli.main(["build-epoch", "scott"], ctx=_ctx(tmp_path, 2, 3)) == 4


def test_falsifier_an_equal_or_higher_checkout_epoch_passes(tmp_path: Path) -> None:
    assert cli.main(["build-epoch", "scott"], ctx=_ctx(tmp_path, 3, 3)) == 0
    assert cli.main(["build-epoch", "scott"], ctx=_ctx(tmp_path, 3, 2)) == 0


def test_a_seat_with_no_machine_passes(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path, 2, 3)
    ctx.fly.no_machine.add("hermes-scott")  # type: ignore[attr-defined]
    assert cli.main(["build-epoch", "scott"], ctx=ctx) == 0


def test_an_unrecorded_image_counts_as_epoch_1(tmp_path: Path) -> None:
    assert cli.main(["build-epoch", "scott"], ctx=_ctx(tmp_path, None, None)) == 0  # no file is epoch 1 too


def test_fly_unreadable_is_could_not_tell(tmp_path: Path) -> None:
    class DownFly(FakeFly):
        def machines(self, app: str) -> list[dict]:
            raise ToolingError("fly machines list timed out")

    assert cli.main(["build-epoch", "scott"], ctx=_ctx(tmp_path, 3, 3, DownFly())) == 3


def _guard(tmp_path: Path, fleet_rc: int, allow: str | None = None) -> subprocess.CompletedProcess[str]:
    stub = tmp_path / "fleet"
    stub.write_text(f'#!/usr/bin/env bash\n[ "$1" = build-epoch ] || exit 99\nexit {fleet_rc}\n')
    stub.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "SS_ALLOW_UNREAD_BUILD_EPOCH"}
    if allow is not None:
        env["SS_ALLOW_UNREAD_BUILD_EPOCH"] = allow
    script = f'source "{_LIB}"; assert_build_epoch_not_lower "{tmp_path}" s'
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30, env=env)  # noqa: S603 - literal bash argv; the repo's own lib plus this test's stub


def test_guard_passes_on_exit_0(tmp_path: Path) -> None:
    assert _guard(tmp_path, 0).returncode == 0


@pytest.mark.parametrize("allow", [None, "1"])
def test_guard_refuses_a_lower_epoch_even_with_the_override(tmp_path: Path, allow: str | None) -> None:
    out = _guard(tmp_path, 4, allow)
    assert out.returncode != 0 and "volume epoch is lower" in out.stderr


def test_guard_fails_closed_when_the_epoch_cannot_be_read(tmp_path: Path) -> None:
    out = _guard(tmp_path, 3)
    assert out.returncode != 0 and "SS_ALLOW_UNREAD_BUILD_EPOCH=1" in out.stderr


def test_guard_override_lets_an_unread_epoch_through(tmp_path: Path) -> None:
    out = _guard(tmp_path, 3, "1")
    assert out.returncode == 0 and "building anyway" in out.stderr


def test_guard_refuses_any_other_exit(tmp_path: Path) -> None:
    assert _guard(tmp_path, 2, "1").returncode != 0


def test_provision_runs_the_guard_on_the_build_path_before_deploying() -> None:
    code = "\n".join(
        "" if line.lstrip().startswith("#") else line for line in _SCRIPT.read_text(encoding="utf-8").splitlines()
    )
    guard = code.index('assert_build_epoch_not_lower "${BIN_DIR}" "${SLUG}"')
    assert code.rfind('if [ "${BUILD_FROM_SOURCE}" = 1 ]; then', 0, guard) != -1
    assert guard < code.index("fly deploy --config"), "the guard must run before any deploy"
