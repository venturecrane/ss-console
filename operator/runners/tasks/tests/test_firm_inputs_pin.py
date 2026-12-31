"""A task keeps the firm-inputs version it started on when the applier swaps the live one.

The seat's live inputs path is a symlink the root firm-inputs applier re-points
when a firm's configuration is republished (overlay firm_inputs_applier).
Demand and drafting read pinned files lazily, stage by stage, so every kind's
``resolve_dir`` resolves the link ONCE and each kind of work hands its child the
resolved path. FALSIFIER: drop ``pin`` from a kind's ``resolve_dir`` (or hand
the child ``self.inputs_dir`` raw) and the read after the swap sees the new
version.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tasks.demand import firm as demand_firm
from tasks.drafting import firm as drafting_firm
from tasks.firm_inputs import pin, pin_env
from tasks.litigation import firm as litigation_firm
from tasks.medchron import config as medchron_config

WORK_KIND_MODULES = {
    "demand": demand_firm,
    "drafting": drafting_firm,
    "litigation": litigation_firm,
}


def _versions(tmp_path: Path, work_kind: str) -> tuple[Path, Path, Path]:
    a, b = tmp_path / f"{work_kind}.vaaaaaaaa", tmp_path / f"{work_kind}.vbbbbbbbb"
    for d, word in ((a, "old"), (b, "new")):
        d.mkdir()
        (d / "voice.md").write_text(word)
    live = tmp_path / work_kind
    os.symlink(a.name, live)
    return live, a, b


def _swap(live: Path, target: Path) -> None:
    tmp = live.with_name(f".{live.name}.link")
    os.symlink(target.name, tmp)
    os.replace(tmp, live)


@pytest.mark.parametrize("work_kind", sorted(WORK_KIND_MODULES))
def test_each_work_kind_resolves_the_live_link_once(tmp_path: Path, work_kind: str) -> None:
    live, a, b = _versions(tmp_path, work_kind)
    root = WORK_KIND_MODULES[work_kind].resolve_dir(str(live))
    assert root == a.resolve()
    _swap(live, b)
    # The task that resolved before the swap still reads its own version.
    assert (root / "voice.md").read_text() == "old"
    assert WORK_KIND_MODULES[work_kind].resolve_dir(str(live)) == b.resolve()


def test_the_env_default_is_pinned_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    live, a, _ = _versions(tmp_path, "demand")
    monkeypatch.setenv(demand_firm.ENV_DIR, str(live))
    assert demand_firm.resolve_dir() == a.resolve()


def test_the_chronology_file_is_pinned(tmp_path: Path) -> None:
    a = tmp_path / "medchron-firm.vaaaaaaaa.yaml"
    a.write_text("old")
    live = tmp_path / "medchron-firm.yaml"
    os.symlink(a.name, live)
    assert medchron_config.resolve_path(str(live)) == a.resolve()


def test_pin_passes_none_and_plain_paths(tmp_path: Path) -> None:
    assert pin_env(None) is None and pin_env("") is None
    assert pin(tmp_path) == tmp_path.resolve()
