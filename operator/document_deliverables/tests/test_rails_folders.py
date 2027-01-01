"""THE RAILS (2027-01-01): a folder of the Document Deliverables System that is made, moved or renamed stays closed to its
agents and stays tested. Both are read from the folders there are, so nobody has to remember either list.
"""

from __future__ import annotations

import fnmatch
import importlib.util
import json
from pathlib import Path

import yaml

OPERATOR = Path(__file__).resolve().parents[2]
SYSTEM = OPERATOR / "document_deliverables"
WORKFLOW = OPERATOR.parent / ".github" / "workflows" / "operator-substrate.yml"
#: Folders with no rule of their own, each with why. The agents' one tool is a file, ``tool.py``, and needs no line here.
NO_RULE = {"tests": "stand-ins and fake seats: nothing in it reaches a seat"}


def rules_for(folder: str) -> list[str]:
    """Every rule a folder needs: each way a command line can say it, from outside the package and from inside it."""
    inside = [f"*-m {folder}*", f"*from {folder} import*", f"*import {folder}.*"]
    inside += [f"*{python} {at}{folder}/*" for python in ("python", "python3") for at in ("", "./")]
    return [f"Bash({r})" for r in (f"*document_deliverables.{folder}*", f"*document_deliverables/{folder}*", *inside)]


def unruled(folders: list[str], deny: list[str]) -> dict[str, list[str]]:
    """Folder -> the lines settings.json lacks for it, to be pasted in as they are."""
    lacks = {f: [r for r in rules_for(f) if not any(_takes(d, r) for d in deny)] for f in folders if f not in NO_RULE}
    return {f: lines for f, lines in lacks.items() if lines}


def _takes(held: str, needed: str) -> bool:
    """Whether the rule held is the one needed, or a wider one: it matches the needed one's own words."""
    return held == needed or (held.startswith("Bash(") and fnmatch.fnmatchcase(needed[5:-1].strip("*"), held[5:-1]))


def _folders_of_code() -> list[str]:
    return sorted(
        {p.relative_to(SYSTEM).parts[0] for p in SYSTEM.rglob("*.py") if len(p.relative_to(SYSTEM).parts) > 1}
    )


def test_every_folder_of_the_system_is_closed_to_its_agents() -> None:
    deny = json.loads((SYSTEM / "settings.json").read_text(encoding="utf-8"))["permissions"]["deny"]
    folders = _folders_of_code()
    assert {"plumbing", "support"} <= set(folders) or len(folders) > 5, "the folders were not found"
    assert unruled(folders, deny) == {}, "add these lines to permissions.deny in document_deliverables/settings.json"
    assert set(NO_RULE) <= set(folders), "an excuse for a folder that is gone"
    # FALSIFIER: a folder made today, and one whose rules name only the package's dotted spelling.
    assert unruled(["brand_new"], deny) == {"brand_new": rules_for("brand_new")}
    assert len(unruled(["lead"], [*deny, "Bash(*document_deliverables.lead*)"])["lead"]) == len(rules_for("lead")) - 1


def _runner_half() -> tuple[str, list[str]]:
    """The folder whose tests the ``runner`` job takes, and the names pytest collects by there (bin/runner-half.py)."""
    spec = importlib.util.spec_from_file_location("rails_runner_half", OPERATOR / "bin" / "runner-half.py")
    assert spec and spec.loader
    half = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(half)
    return half.TESTS.relative_to(OPERATOR).as_posix(), half.python_files()


def untested(folders: list[str], run: list[str]) -> list[str]:
    return [f for f in folders if not any(f == r or f.startswith(f"{r}/") for r in run)]


def test_every_folder_of_tests_is_run_by_the_workflow() -> None:
    """bin/tests/test_ci_coverage_conformance.py leaves out all of runners/, so a test put there outside ``tests`` ran
    nowhere and nothing said so."""
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    suites = [s for p in jobs["substrate-tests"]["strategy"]["matrix"]["include"] for s in p["suites"].split()]
    runner, patterns = _runner_half()
    assert any("bin/runner-half.py" in s.get("run", "") for s in jobs["runner-half"]["steps"])
    found = sorted(
        {
            p.parent.relative_to(OPERATOR).as_posix()
            for top in (SYSTEM, OPERATOR / "runners" / "tasks")
            for p in top.rglob("*.py")
            if ".venv" not in p.parts and any(fnmatch.fnmatch(p.name, pattern) for pattern in patterns)
        }
    )
    assert len(found) >= 4, "the folders of tests were not found"
    assert untested(found, [*suites, runner]) == [], (
        "name each in the matrix of substrate-tests and in operator/pytest.ini"
    )
    # FALSIFIER: a folder of tests nobody named, and today's folders against a workflow that lost one.
    assert untested(["document_deliverables/brand_new/tests"], [*suites, runner]) != []
    assert untested(found, suites) == [f for f in found if f.startswith("runners/")] != []
