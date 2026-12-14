"""A sweep whose job children run another checkout's code says so and never passes (readiness_code.py).

The workspace's jobs venv installs ``jobs``, ``records_contract`` and ``operator_connector_sdk`` editable from the
main checkout, so a sweep from a PR branch's clone ran main's job code with no sign of it. A fake interpreter
here answers the probe as such a venv would; every path is invented.
"""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from workrunner_adapters import readiness_sweep
from workrunner_adapters.readiness_code import code_roots

REPO = Path(__file__).resolve().parents[3]


def _fake_python(tmp: Path, where: dict[str, str | None]) -> str:
    """An interpreter that answers the probe with ``where``, whatever it is asked."""
    script = tmp / "python"
    script.write_text("#!/bin/sh\necho '" + json.dumps(where) + "'\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def test_packages_imported_from_another_checkout_are_named(tmp_path: Path) -> None:
    other = "/home/ops/dev/ss-console/operator"
    python = _fake_python(tmp_path, {"jobs": f"{other}/runners/jobs/jobs/__init__.py",
                                     "records_contract": f"{other}/connectors/_contract/records_contract/__init__.py",
                                     "packs": str(REPO / "operator" / "packs" / "__init__.py"), "workrunner": None})  # fmt: skip
    roots = code_roots(REPO, python)
    assert roots["outside_repo"] == ["isolated_child:jobs", "isolated_child:records_contract",
                                     "runner_child:jobs", "runner_child:records_contract"]  # fmt: skip
    assert roots["runner_child"]["packs"].startswith(str(REPO))  # this checkout's own: not named


def test_a_sweep_on_another_checkouts_code_is_marked_loudly_and_never_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    python = _fake_python(tmp_path, {"jobs": "/home/ops/dev/ss-console/operator/runners/jobs/jobs/__init__.py"})
    got = readiness_sweep.code_from(python)
    assert got["code_from"] == "other_checkout"
    assert "CODE_FROM=OTHER_CHECKOUT" in capsys.readouterr().out
    report = {"kinds": {"memo": {"verdict": "reached_filing"}}, **got}
    assert not readiness_sweep.passed(report)


def test_this_checkouts_code_passes_and_a_failed_probe_is_unknown_never_a_pass(tmp_path: Path) -> None:
    mine = _fake_python(tmp_path, {"jobs": str(REPO / "operator" / "runners" / "jobs" / "jobs" / "__init__.py")})
    assert readiness_sweep.code_from(mine)["code_from"] == "this_checkout"
    broken = tmp_path / "broken"
    broken.mkdir()
    got = readiness_sweep.code_from(_fake_python(broken, {}).replace("python", "absent"))
    assert got["code_from"] == "unknown"
    assert not readiness_sweep.passed({"kinds": {"memo": {"verdict": "reached_filing"}}, **got})
