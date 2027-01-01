"""The offer watch's record of the documents it has seen, across a release and a roll back.

One version writes the record with several documents done and one kept for another try; the other opens it from the
same data folder and must plan only the documents that are new to it. A record it could not find would plan every
document in the matter again, or take a new one as already handled.

The old version is the tree ``$TASKS_CROSS_VERSION_AS_RELEASED`` names, exactly as that commit holds it
(``bin/goldens/cross-version-hosts.py`` extracts it and runs this file); unset, both sides are this tree."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

OLD_ENV = "TASKS_CROSS_VERSION_AS_RELEASED"
NEW = Path(__file__).resolve().parents[3]
OLD = Path(os.environ.get(OLD_ENV) or NEW)
ROOTS = ("runners/tasks", "runners/jobs", "connectors/_sdk", "connectors/_contract", "connectors/smokeball", "")

#: Says the package by its old name, which every version answers, and no path: each version finds its own folder.
RUN = """
import json, sys
from types import SimpleNamespace
from jobs import arrivals
from jobs.negotiation import scan, state
act, files = json.loads(sys.argv[1])
folder = state.state_dir()
if act == "write":
    arrivals.commit("negotiation", "m1", files, data=folder)
    state.dump(folder / state.RETRYING, {"m1": {"number": "1", "title": "Doe v. Roe", "files": {"again": ["k1"]}}})
    state.dump(folder / state.ATTEMPTS, {"again": 1})
    state.dump(folder / state.QUIET, {"m1": ["again"]})
    if sys.argv[2] == "looks":  # what a release that asks about earlier emails keeps beside it
        state.dump(folder / state.ATTEMPTS, {"again": 1, "look:one": 2, "wait:m1:two": 3})
        state.dump(folder / "asked-back.json", {"m1": {"one": {"yes": True, "read": True, "heard": [{"tab": 1, "side": "theirs", "cents": 100, "kind": "offer"}]}}})
        state.dump(folder / "look-spend.json", {"2026-12-01": {"t1": 400000}})
    print(json.dumps(sorted(str(p.relative_to(folder)) for p in folder.rglob("*.json"))))
else:
    row = {"id": "m1", "number": "1", "title": "Doe v. Roe", "isLead": False}
    def get(path, **params):
        assert path == "/matters", path
        return [row] if not params["Offset"] else []
    seat = SimpleNamespace(client=SimpleNamespace(get=get), list_files=lambda matter: files)
    seen = scan.scan(seat, folder, ("Open",), None, lambda matter: [], lambda line: None)
    [matter] = seen.matters
    print(json.dumps({
        "planned": sorted(f for _, f in seen.planned), "seed": matter.seed, "quiet": sorted(matter.quiet),
        "skipped": seen.skipped, "retrying": scan.retrying(folder)["m1"]["files"],
        "attempts": state.load(folder / state.ATTEMPTS, None),
        "asked": sorted(getattr(state, "asked_back", lambda *_: [])(folder, "m1")),
    }))
"""


def _file(name: str, day: int) -> dict[str, str]:
    when = f"2026-12-{day:02d}T10:00:00Z"
    return {"id": name, "name": f"Settlement offer {name}", "ext": ".pdf", "created": when, "modified": when}


DONE = [_file(name, day) for day, name in enumerate(("one", "two", "three"), 1)]


def _in(tree: Path, data: Path, act: str, files: list[dict[str, str]], more: str = "") -> Any:
    """What ``tree``'s own code does, in its own interpreter, with ``data`` as the Operator's data folder."""
    settings = {
        "PATH": os.environ["PATH"],
        "PYTHONPATH": os.pathsep.join(str(tree / root) for root in ROOTS),
        "TASKS_DATA_DIR": str(data),
        "JOBS_DATA_DIR": str(data),  # its old name, which the older release reads
    }
    done = subprocess.run(  # noqa: S603 - this test's own script over a fixed argv
        [sys.executable, "-c", RUN, json.dumps([act, files]), more],
        env=settings,
        cwd=data,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.splitlines()[-1])


@pytest.mark.parametrize(("writes", "reads"), [(OLD, NEW), (NEW, OLD)], ids=["release", "roll_back"])
def test_the_other_version_plans_only_the_new_documents(tmp_path: Path, writes: Path, reads: Path) -> None:
    """MUTATION: name any file of the record, or its folder, differently in one version and this fails."""
    assert len(_in(writes, tmp_path, "write", DONE)) == 4
    live = [*DONE, _file("again", 4), _file("new", 5)]
    assert _in(reads, tmp_path, "read", live) == {
        "planned": ["again", "new"],
        "seed": False,
        "quiet": ["again"],
        "skipped": [],
        "retrying": {"again": ["k1"]},
        "attempts": {"again": 1},
        "asked": [],
    }


@pytest.mark.parametrize(("writes", "reads"), [(NEW, OLD), (NEW, NEW)], ids=["roll_back", "same"])
def test_what_the_looks_at_earlier_emails_keep_changes_no_plan_of_the_other_version(
    tmp_path: Path, writes: Path, reads: Path
) -> None:
    """FALSIFIER: count a wait or a look under a document's own id, and a version reads it as a failed read."""
    assert len(_in(writes, tmp_path, "write", DONE, "looks")) == 6
    got = _in(reads, tmp_path, "read", [*DONE, _file("again", 4), _file("new", 5)])
    assert got["planned"] == ["again", "new"] and got["retrying"] == {"again": ["k1"]} and got["skipped"] == []
    assert {k: n for k, n in got["attempts"].items() if ":" not in k} == {"again": 1}
    assert got["asked"] == ["one"]  # never asked about twice, whichever version asked


def test_a_record_that_is_not_found_is_noticed(tmp_path: Path) -> None:
    """The check can fail: with no cursor, the matter reads as never seen."""
    (tmp_path / "negotiation/state").mkdir(parents=True)
    (tmp_path / "negotiation/state/retrying.json").write_text('{"m1": {"files": {}}}')
    assert _in(NEW, tmp_path, "read", DONE)["seed"] is True
