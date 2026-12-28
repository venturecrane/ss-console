"""A seat whose image lacks the shared settings reader must not read as a client that set nothing.

Each routine that reads customer.yaml before it runs is started with ``shared`` unimportable, the settings file in
place, and what it says is held against the same run with no file at all.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

OPERATOR = Path(__file__).resolve().parents[1]
SKILLS = OPERATOR / "skills"
HELPED = sorted(p.parent.name for p in SKILLS.glob("*/skill_helpers.py"))
GATED = sorted(
    p.parent.name
    for p in SKILLS.glob("*/pre_run.py")
    if p.read_bytes() == (OPERATOR / "templates/pre_run_gate.py").read_bytes()
)


def _load(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"no_reader_{path.parent.name}_{path.stem}".replace("-", "_"), path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def seat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "customer.yaml"
    path.write_text("customer_id: a-seat\nroutine_names: {some-skill: Our name}\n")
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(path))
    monkeypatch.setenv("CUSTOMER_SLUG", "a-seat")
    return path


def _no_reader(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "shared", None)


@pytest.mark.parametrize("skill", HELPED)
def test_the_helpers_raise_without_the_reader_and_read_with_it(
    skill: str, seat: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    helpers = _load(SKILLS / skill / "skill_helpers.py")
    assert helpers.read_customer_yaml() == helpers.load_customer_yaml(None) != {}
    _no_reader(monkeypatch)
    for read in (helpers.read_customer_yaml, helpers.load_customer_yaml):
        with pytest.raises(ImportError):
            read(str(seat))


def test_a_file_that_cannot_be_decoded_is_a_crash_to_the_loaders_and_unauthored_routing_to_the_envelope(
    seat: Path,
) -> None:
    helpers = _load(OPERATOR / "templates/skill_helpers.py")
    seat.write_bytes(b"\xff\xfe\xff")
    assert helpers.load_customer_yaml(None) == {}
    with pytest.raises(UnicodeDecodeError):
        helpers.read_customer_yaml()


@pytest.mark.parametrize("skill", HELPED)
def test_a_routine_without_the_reader_records_a_crash(
    skill: str, seat: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pre_run = _load(SKILLS / skill / "pre_run.py")
    said: list[str] = []
    for name in ("_blind_wake", "_emit_wake", "_wake_row", "_row", "_heartbeat", "_quiet", "_silent"):
        if hasattr(pre_run, name):
            monkeypatch.setattr(pre_run, name, lambda *a, **k: said.append(json.dumps([a, k], default=str)) or 0)
    _no_reader(monkeypatch)
    assert pre_run.main() == 0
    assert any("pre_run_crashed" in line for line in said), said
    assert "failed" in capsys.readouterr().err


@pytest.mark.parametrize("skill", GATED)
def test_a_gated_routine_without_the_reader_wakes_with_no_facts(
    skill: str, seat: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    gate = _load(SKILLS / skill / "pre_run.py")
    assert gate.routine_label("some-skill") == "Our name"
    monkeypatch.setenv("SMD_CONNECTOR_VENV_PYTHON", sys.executable)
    _no_reader(monkeypatch)
    assert gate.fetch_memo_facts("some-skill") == (None, None)
    assert "memo-facts pull failed" in capsys.readouterr().err
