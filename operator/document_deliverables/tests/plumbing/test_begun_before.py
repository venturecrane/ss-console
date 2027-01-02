"""A request begun when the package and its venv had other names is finished by this code, once.

Each step is a new agent, told what to run by the code that starts it, and what is kept on disk says no module's name.
So a request stopped between two steps, its checkout then moved, goes on. FALSIFIER: keep an agent's brief, or the
python it was told, in the request's record and start the next step from it.
"""

from __future__ import annotations

import fnmatch
import json
import subprocess
import time
from pathlib import Path

import pytest

from document_deliverables.coordinator import agents, coordinator, take
from document_deliverables.coordinator.finish import Route
from document_deliverables.runs.core import store
from document_deliverables.runs.tests import _support
from document_deliverables.tests.stand import Stand, stand
from document_deliverables.tests.test_eight import STEPS, dies_once, fixed_once

__all__ = ["stand"]  # the fixture
NOW = "runners/tasks/.venv/bin/python -m document_deliverables.tool"
BEFORE = "runners/jobs/.venv/bin/python -m eight.tool"
AGENTS = ("lead", "worker", "checker", "supervisor")
SETTINGS = json.loads((agents.SYSTEM / "settings.json").read_text(encoding="utf-8"))["permissions"]
#: What an agent was told before the pages moved into their agents' folders, and is told still.
TOLD = "operator/document_deliverables/pages/{agent}.md"


def refused(rule: str, act: str) -> list[str]:
    """The deny rules of ``rule`` (Bash, Read) that take this command or path."""
    rules = [d[len(rule) + 1 : -1] for d in SETTINGS["deny"] if d.startswith(f"{rule}(")]
    return [r for r in rules if fnmatch.fnmatchcase(act, r.replace("~", "/home/ops").replace("//", "/"))]


@pytest.mark.parametrize("agent", AGENTS)
def test_an_agent_opens_its_page_every_way_it_could_before_it_moved(agent: str) -> None:
    """Told before the move or after it: one path, and the file tool and a shell both open it.
    FALSIFIER: tell an agent ``worker/worker.md``, whose folder is closed to a shell; or move a page and leave no link."""
    repo = agents.SYSTEM.parents[1]
    told = str(agents.page(agent).relative_to(repo))
    assert told == TOLD.format(agent=agent)
    assert (repo / told).resolve() == agents.SYSTEM / agent / f"{agent}.md"
    for at in (told, str(repo / told), f"document_deliverables/pages/{agent}.md", f"pages/{agent}.md"):
        assert [refused("Bash", f"{how} {at}") for how in ("cat", "head -50", "sed -n 1,80p", "grep -n step")] == [
            []
        ] * 4
    for at in (repo / told, (repo / told).resolve()):  # the file tool is held to a link and to what it leads to
        assert refused("Read", str(at)) == []
    said = subprocess.run(["/bin/cat", told], cwd=repo, capture_output=True, check=True).stdout  # noqa: S603 - no shell: cat and a page of this repo
    assert said == (agents.SYSTEM / agent / f"{agent}.md").read_bytes() != b""


@pytest.mark.parametrize("last", STEPS)
def test_a_request_stopped_after_any_step_goes_on_by_todays_command(
    stand: Stand, monkeypatch: pytest.MonkeyPatch, last: str
) -> None:
    fixed_once(stand)
    with monkeypatch.context() as then:
        then.setattr(coordinator, "PYTHON", "runners/jobs/.venv/bin/python")
        then.setattr(Route, "TOOLS", Route.TOOLS.replace("document_deliverables", "eight"))
        dies_once(monkeypatch, stand, lambda now: last in now.get("said", {}))
    begun = len(stand.ran)
    assert all(BEFORE in told and NOW not in told and "/pages/" in told for _step, told in stand.ran)
    _says_no_module(stand.home)
    assert stand.go() == "filed" and stand.steps() == STEPS
    assert all(NOW in told and BEFORE not in told for _step, told in stand.ran[begun:])
    assert stand.sent().count("send_file") == 1 and stand.replies() == ["It is there."]
    assert take.route(stand.row_home)
    _says_no_module(stand.home)


def test_what_a_run_keeps_says_no_modules_name(tmp_path: Path) -> None:
    from document_deliverables.runs.core.runner import Runner

    rt = _support.make_runtime(tmp_path)
    task = _support.submit(rt, "scripted", {"label": "a"})
    runner = Runner(rt, slots=1)
    runner.start()
    try:
        for _ in range(600):
            runner.tick()
            time.sleep(0.05)
            if store.task(rt.store.conn, task)["state"] == "finished":
                break
        assert store.task(rt.store.conn, task)["state"] == "finished"
    finally:
        runner.close()
    _says_no_module(tmp_path, but="kinds")


def _says_no_module(at: Path, but: str = "") -> None:
    names = [b"workrunner_adapters", b"workrunner.core", b"eight.", b"document_deliverables", b".venv"]
    held = [p for p in at.rglob("*") if p.is_file() and (not but or but not in p.relative_to(at).parts)]
    assert held
    assert [(p.name, n) for p in held for n in names if n in p.read_bytes()] == []
