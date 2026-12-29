"""The firm config check runs with pyyaml alone (2026-12-06).

The firm-inputs publish check validates a firm's ``medchron-firm.yaml`` with
``tasks.medchron.config.load`` in an environment that has pyyaml and nothing
else. When the validator reached the visit check stage for two lists of class
names, it pulled in the seat's connector and httpx, and a one-line budget
change could not be published. This runs ``load`` in a fresh interpreter where
any import outside the standard library, pyyaml and ``jobs`` itself fails.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import yaml
from jobs_testkit import FIRM_CONFIG

_CHILD = """
import sys

ALLOWED = set(sys.stdlib_module_names) | {"yaml", "_yaml", "tasks"}


class Blocker:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] not in ALLOWED:
            raise ImportError(f"blocked for this test: {name}")
        return None


sys.meta_path.insert(0, Blocker())
from tasks.medchron import config

cfg = config.load(sys.argv[1])
print("ok", cfg.monthly_budget_usd)
"""


def test_the_firm_config_loads_with_only_pyyaml_importable(tmp_path: Path) -> None:
    firm = tmp_path / "firm.yaml"
    firm.write_text(yaml.safe_dump(FIRM_CONFIG, sort_keys=False), encoding="utf-8")
    proc = subprocess.run(  # noqa: S603 - argv is this interpreter and a fixed script; no shell
        [sys.executable, "-I", "-c", _CHILD, str(firm)], capture_output=True, text=True, check=False, timeout=60
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert proc.stdout.split() == ["ok", str(float(FIRM_CONFIG["budget"]["monthly_budget_usd"]))]
