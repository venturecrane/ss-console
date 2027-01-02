"""THE RAILS (2027-01-01): the ending of each program that runs past work again at $0, as it was before the system's code
moved, kept in rails_endings.json. Each runs here whole, on requests and a matter invented in this repo: no seat, no
model, no money. A move that changes what one ends on fails.

What it cannot hold is the firm's own past requests: those programs are run on the firm's workspace for that. And of
litigation_dry.py only its own half is here, the scratch and the doors it gives the child: the child's ending is held in
runners/tasks/tests/test_rails_litigation_ending.py, which needs the task runner's own python.

After a deliberate change: ``RAILS_WRITE=1`` and this file, in one process, writes the endings there are now.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import check_agent, chron_page_store, chron_replay, dry_sitting, litigation_dry
from document_deliverables.seat.calls import seat_calls, seat_chron_task
from document_deliverables.support.tests import test_dry_sitting as sitting
from document_deliverables.support.tests.check_support import Confirm, bill, claim, doc, home_of, world
from document_deliverables.tests import test_replay_agents as agents, test_replay_saved as before
from document_deliverables.tests.stand import Stand, stand

__all__ = ["stand", "world"]  # the fixtures
ENDINGS = Path(__file__).with_name("rails_endings.json")


@pytest.fixture(autouse=True)
def own_page_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The pages a run read are kept in the home folder for the next one, which then asks less: no ending may turn on that."""
    real, mine = chron_page_store.open_store, tmp_path / "page-store"
    monkeypatch.setattr(chron_page_store, "open_store", lambda root=mine, **how: real(root, **how))


def held(name: str, got: Any) -> None:
    kept = json.loads(ENDINGS.read_text(encoding="utf-8")) if ENDINGS.is_file() else {}
    if os.environ.get("RAILS_WRITE"):
        ENDINGS.write_text(json.dumps({**kept, name: got}, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    else:
        assert json.loads(json.dumps(got)) == kept[name]


def test_replay_saved_on_requests_saved_before_the_agents(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    saved = before.Saved(tmp_path)
    before.mixed(saved)
    before.later_drafts(saved, before.THREE)
    held("replay_saved/before the agents", before.go(saved, capsys))


@pytest.mark.parametrize("shape", agents.SHAPES, ids=lambda s: s.__name__)
def test_replay_saved_on_a_request_the_agents_made(
    stand: Stand, shape: Callable[[Stand], None], capsys: pytest.CaptureFixture[str]
) -> None:
    agents.made(stand, shape)
    held(f"replay_saved/{shape.__name__}", agents.go(stand, capsys))


def _words(at: Path) -> str:
    data = at.read_bytes()
    return hashlib.sha256(sitting.kind.text_of(data).encode() if at.suffix == ".docx" else data).hexdigest()


def test_dry_sitting_on_the_invented_matter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The law pack's real chronology: what it files, word for word, its score, and each kind of line it would send."""
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", sitting.FixtureTools)
    out = tmp_path / "dry"
    line = dry_sitting.run(sitting._args(out), sitting.FixtureSeat(), lambda: sitting.KindAgents("new"))
    sent = re.findall(
        r"(-m \S+(?: (?:take|progress|release|end)\b)?|^file) ", (out / "seat-writes.log").read_text(), re.M
    )
    score = {k: v for k, v in line["score"].items() if not k.startswith("wall_s")}
    filed = {at.name: _words(at) for at in (out / "filed").iterdir()}
    held("dry_sitting", {"ending": line["ending"], "score": score, "filed": filed, "sent": sorted(set(sent))})


def test_litigation_dry_lays_an_invented_list(tmp_path: Path) -> None:
    past, data, out = tmp_path / "past" / "data" / "m" / "m-1", tmp_path / "litigation-data", tmp_path / "dry"
    for at, names in ((past, ("read1.json", "read3.json", "other.json")), (data, ("state.db",))):
        at.mkdir(parents=True)
        for name in names:
            (at / name).write_text("{}", encoding="utf-8")
    got = litigation_dry.lay_scratch(out / "home", out, data, tmp_path / "past")
    with pytest.raises(litigation_dry.OutsideScratch):
        litigation_dry.lay_scratch(tmp_path / "home", out, data, None)
    laid = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    doors = {k: v.replace(str(out), "OUT") for k, v in litigation_dry.child_doors(out, "stub").items()}
    held("litigation_dry", {"got": got, "laid": laid, "doors": doors})


@pytest.mark.parametrize("reshaped", [True, False])
def test_chron_replay_on_the_invented_matter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reshaped: bool) -> None:
    """A chronology made and delivered here, then run again on its own recorded answers."""
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", sitting.FixtureTools)
    assert sitting._real(tmp_path, sitting.FixtureSeat(), lambda: sitting.KindAgents("new")) == "delivered"
    monkeypatch.setattr(seat_calls, "RealSeat", lambda *_a, **_k: sitting.FixtureSeat())
    words = ["--job", sitting.TASK, "--from", str(tmp_path / "real" / sitting.TASK), "--out", str(tmp_path / "again")]
    monkeypatch.setattr(chron_replay, "run", _with(chron_replay.run, sitting.FixtureTools()))
    words += ["--seat-app", "invented", "--repo", "/nowhere", *(["--serve-reshaped"] if reshaped else [])]
    assert chron_replay.main(words) == 0
    got = json.loads((tmp_path / "again" / "replay.json").read_text())
    for unit in got["units"]:
        visits = (tmp_path / "again" / unit / "visits-new.json").read_bytes()
        got["units"][unit]["visits"] = hashlib.sha256(visits).hexdigest()
    held(f"chron_replay/reshaped served: {reshaped}", got)


def _with(run: Callable[..., Any], tools: Any) -> Callable[[argparse.Namespace], Any]:
    return lambda args: run(args, tools)


def test_check_dry_on_an_invented_letter(tmp_path: Path, world: Confirm, capsys: pytest.CaptureFixture[str]) -> None:
    pages = ["Cover.", "Harbor Imaging billed 1,840.00 on 03/04/2025.", "Quarry Clinic billed 310.00."]
    home = home_of(tmp_path, {"acct.pdf": pages}, "Please draft a letter.")
    made = home / "Letter.docx"
    made.write_bytes(doc("Harbor Imaging billed $1,840.00 on March 4, 2025.", "Quarry Clinic billed $310.00."))
    (home / "row.json").write_text(json.dumps({"id": "owed-7", "envelope": {"work_kind": "medchron"}}))
    result = {
        "files": [{"path": str(made), "name": made.name, "folder_name": "Work"}],
        "bills": [bill("$1,840.00", "acct.pdf", 2)],
        "claims": [claim("Quarry Clinic billed $310.00.", "acct.pdf", 3)],
    }
    (home / "result.json").write_text(json.dumps({"form": "new_document", "message": "It is made.", **result}))
    (home / "key.json").write_text(json.dumps([{"line": 1, "sentence": "Quarry Clinic billed $310.00.", "file": "acct.pdf", "page": 3}]))  # fmt: skip
    code = check_agent.main(["dry", str(home), "--key", str(home / "key.json")])
    held("check_dry", [code, capsys.readouterr().out.splitlines()])
