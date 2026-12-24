"""Finished requests' row homes, invented and built in code, by each route; and the readers that would have read them."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from bench import replay
from bench.run import How
from bench.slots import Slot, load
from control import pricing
from control.live.seat import SystemClock
from control.supervisor_inputs import Eyes
from control.tests import test_flow_joined as joined
from control.tests import test_supervisor
from control.tests.parts import LIMITS
from control.tests.test_items_reasoning_inputs import CHECKER

ROW = "01J8ZQ4M7T9V2XKCB5D3GHN6PW"
AT = 1_900_000_000.0
SETTINGS = {
    "pack": "law_ca", "checker": CHECKER, "limits": asdict(LIMITS),
    "supervisor": {"model_key": "third", "usd": 1.0, "wall_s": 60, "rounds": 1},
}  # fmt: skip
REPLY = joined.MESSAGE
MAIL = {
    "request": {"sender": "bell@yard.example", "received_at": "2030-01-02T09:00:00Z", "subject": "Gate",
                "text": "Please draft the letter to the caretaker."},
    "thread": [],
}  # fmt: skip


def slot(klass: str) -> Slot:
    return next(s for s in load() if s.klass == klass and s.kind and not s.waiting_on_kinds_list)


def eyes(_pack: str) -> Eyes:
    return test_supervisor.eyes()


def readers(_home: Path) -> Any:
    clock: Any = SystemClock()
    return joined.Readers(clock, (joined.nothing,))


HOW = How(eyes=f"{__name__}:eyes")
PAID = How(eyes=HOW.eyes, reasoner=f"{__name__}:readers", paid=True, account="b")


def models(_name: str) -> Any:
    every = dict.fromkeys(("first", LIMITS.second_model, "third"), sorted(pricing.table())[0])
    return SimpleNamespace(models=lambda: every)


def use_invented_models(monkeypatch: Any) -> None:
    monkeypatch.setattr(replay, "packs", SimpleNamespace(load=models))


def lay(path: Path, said: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(said if isinstance(said, str) else json.dumps(said), encoding="utf-8")
    return path


LISTING = {"name": "log.pdf", "ext": ".pdf", "folder": "Letters", "size": 3}


def control_row(root: Path, *paras: str, read: Callable[..., Any] = joined.nothing, **over: Any) -> Path:
    """A request the control itself did and delivered, its readers' answers kept in it."""
    office = joined.Office(root / "homes" / ROW, read)
    home = office.home
    lay(home / "case-files" / "listing.json", [{"file_id": "f1", "id": "f1", **LISTING}])
    head = "From: bell@yard.example\nReceived: 2030-01-02T09:00:00Z\nSubject: Gate\n\n"
    lay(home / "inputs" / "request" / "request.txt", f"{head}Please draft the letter to the caretaker.")
    office.row |= {"conversation_ids": ["c1"]}
    lay(home / "row.json", office.row)
    office.done(*(paras or joined.LETTER))
    office.run(**over)
    shas = [joined.sha(Path(f["path"]).read_bytes()) for f in office.result["files"]]
    made = {"items": [{"sha256": s} for s in shas], "reply_text": REPLY}
    lay(root / "passes" / f"{ROW}.json", {"accepted": AT, "manifest": made})
    return home


def old_row(root: Path) -> Path:
    """The same request as the older route leaves it once delivered: no request, no lines, its filings kept."""
    done = control_row(root / "made")
    home = root / "workrunner" / ROW
    for name in ("library", "prepared"):
        shutil.copytree(done / name, home / name)
    lay(home / "case-files" / "listing.json", [{"id": "f1", "folderId": "d1", **LISTING, "folder": "Sent/letters"}])
    data = (done / "work" / "a.docx").read_bytes()
    for path in (home / "files" / "a.docx", home / "staged" / "filed" / "0-a.docx"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    file = {"path": str(home / "files" / "a.docx"), "name": "a.docx", "folder_name": "letters"}
    lay(home / "result.json", {"form": "document", "files": [file], "message": REPLY})
    lay(home / "staged" / "staged.json", {"matter_id": "m1"})
    lay(
        home / "staged" / "dry-manifest.json",
        {"filings": [{"name": "a.docx", "kept": "0-a.docx", "folder_name": "letters"}]},
    )
    lay(home / "finish" / "finish-filed.json", {"0": {"file_id": "x1", "sha256": joined.sha(data)}})
    lay(home / "finish" / "record-sent.json", {"message": REPLY})
    lay(home / "delivered.json", {"owed_id": ROW, "at": AT})
    lay(home / ".DELIVERED", "2030-03-17\n")
    return home
