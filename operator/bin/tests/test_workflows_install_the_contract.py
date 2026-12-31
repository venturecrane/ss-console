"""A scheduled run that installs the operator tree has the package that tree imports.

The broker's files import ``records_contract``, a package of its own; ``-e ./operator`` alone does not bring it, and a
run without it dies at import, unseen until its next hour (found 2026-12-30 in the hourly work-health run)."""

from __future__ import annotations

import shlex
from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parents[3] / ".github" / "workflows"


def _installed(workflow: Path) -> dict[str, set[str]]:
    """What each job of the workflow installs with pip, by job."""
    jobs = yaml.safe_load(workflow.read_bytes())["jobs"]
    return {
        f"{workflow.name}:{name}": {
            word
            for step in job.get("steps", [])
            for line in str(step.get("run") or "").replace("\\\n", " ").splitlines()
            if "pip install" in line
            for word in shlex.split(line, comments=True)
        }
        for name, job in jobs.items()
    }


def test_every_job_that_installs_the_tree_installs_the_contract() -> None:
    jobs = {name: said for w in WORKFLOWS.glob("*.yml") for name, said in _installed(w).items() if "./operator" in said}
    assert len(jobs) >= 5
    assert not [name for name, said in jobs.items() if "./operator/connectors/_contract" not in said]
