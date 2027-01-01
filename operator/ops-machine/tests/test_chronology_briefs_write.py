"""Every chronology brief names the one way its result may be written, and that way is one the wall allows.

On a firm's practice run (2026-12-07) a read batch's agent tried ways of writing read.json the wall refused,
and finished without it. A brief now gives each file it asks for by its full path in the run's out folder
(``{out_dir}``, filled in by the worker's prompt) and the tool to write it with: the Write tool, or for the
Word file a python3 script behind the no-network runner. Both are read here from the walls' own lists, the
walled wrapper's (ops-machine/bin/walled-agent) and the runner's own command (worker_cli), never from a
copy of their words.

Each brief is checked at its own newest version, as a run planned at that version is sent it: a brief newer
than the code's ``BRIEFS`` is served to no task yet (``common.BriefTooNew``), but its words are already the
ones the release that raises ``BRIEFS`` will send, so they are held to the same wall now. The gap brief is
sent joined to the facts brief and writes the facts run's file (``facts.briefs.gap``), so it is checked as
joined."""

from __future__ import annotations

import fnmatch
import importlib.machinery
import importlib.util
import re
from pathlib import Path

import pytest

from packs.law_ca.chronology import common
from packs.law_ca.chronology.facts import briefs as FB
from document_deliverables.support import worker_cli

OPERATOR = Path(__file__).resolve().parents[2]
AGENT = OPERATOR / "ops-machine" / "bin" / "walled-agent"
TASK = "/home/walled/jobs/wr-x"
OUT = f"{TASK}/out"
NAMES = sorted({p.stem.rsplit("_", 1)[0] for p in common.BRIEF_DIR.glob("*_v*.txt")})


def _newest(name: str) -> str:
    """The newest version of brief ``name`` this code holds."""
    held = [p.stem.rsplit("_", 1)[1] for p in common.BRIEF_DIR.glob(f"{name}_v*.txt")]
    return max((v for v in held if v[1:].isdigit()), key=lambda v: int(v[1:]))


def _sent(name: str, version: str) -> str:
    """Brief ``name`` as a run planned at ``version`` is given it."""
    return FB.gap(version) if name == "gap" else common.brief(name, version)


def _agent():
    loader = importlib.machinery.SourceFileLoader("workrunner_agent_briefs", str(AGENT))
    spec = importlib.util.spec_from_loader("workrunner_agent_briefs", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def _walls() -> dict[str, tuple[list[str], list[str]]]:
    """Each wall's (allowed, refused) rules for a run whose out folder is OUT."""
    argv = _agent()._argv(TASK)
    i, j = argv.index("--allowedTools"), argv.index("--disallowedTools")
    walled = (argv[i + 1 : j], [a for a in argv[j + 1 :] if "(" in a])
    task = {
        "brief": "",
        "inputs_dir": f"{TASK}/inputs",
        "out_dir": OUT,
        "limits": {"max_cost_micros": 1, "timeout_s": 1},
    }
    cmd = worker_cli.default_command(task)  # type: ignore[arg-type]
    k = cmd.index("--allowedTools")
    own = cmd[k + 1 : cmd.index("--add-dir")]
    return {"walled": walled, "runner": (own, [])}


def _allows(rules: list[str], tool: str, path: str) -> bool:
    """Whether a rule ``tool(//abs/**)`` (Claude's absolute-path form) covers ``path``."""
    for rule in rules:
        if rule.startswith(f"{tool}(") and rule.endswith(")"):
            pattern = rule[len(tool) + 1 : -1]
            pattern = pattern[1:] if pattern.startswith("//") else pattern
            if fnmatch.fnmatch(path, pattern):
                return True
    return False


def _method(text: str, at: int) -> str:
    """The tool the brief names for the file at ``at``: whichever it names first after the path."""
    window = text[at : at + 300]
    found = {m: window.find(m) for m in ("the Write tool", "python3")}
    named = {m: i for m, i in found.items() if i != -1}
    assert named, f"no way to write it named after: {window[:80]!r}"
    return min(named, key=lambda m: named[m])


@pytest.mark.parametrize("name", NAMES)
def test_each_brief_names_a_write_the_wall_allows_at_its_exact_path(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    version = _newest(name)
    if int(version[1:]) > int(common.BRIEFS[1:]):
        monkeypatch.setattr(common, "BRIEFS", version)  # as the release that serves it will plan tasks
    text = _sent(name, version)
    assert re.search(r"(?<![\w}/])out/", text) is None  # no folder named only by a relative "out/"
    asked = list(re.finditer(re.escape(worker_cli.OUT_DIR) + r"/([\w.-]+)", text))
    assert asked, f"{name}: the brief names no file in its out folder"
    task = {
        "brief": text,
        "inputs_dir": f"{TASK}/inputs",
        "out_dir": OUT,
        "limits": {"max_cost_micros": 1, "timeout_s": 1},
    }
    for wall, (allowed, refused) in _walls().items():
        offline = worker_cli.WALLED_OFFLINE if wall == "walled" else worker_cli.OFFLINE
        rendered = worker_cli.prompt(task, offline)  # type: ignore[arg-type]
        for m in asked:
            path = f"{OUT}/{m.group(1)}"
            assert path in rendered, (name, wall, path)  # the exact path the run is given
            if _method(text, m.start()) == "the Write tool":
                assert _allows(allowed, "Write", path) and not _allows(refused, "Write", path), (name, wall, path)
            else:
                assert f"Bash({offline} python3 *)" in allowed, (name, wall)
                assert f"`{offline} python3`" in rendered, (name, wall)  # the fence's way to run it


def test_a_brief_from_before_the_paths_is_left_as_it_was() -> None:
    """A task planned with an earlier brief version reads it unchanged, so its settled runs still replay."""
    assert worker_cli.OUT_DIR not in common.brief("sort", "v2")
