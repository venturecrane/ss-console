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


def _old(root: Path) -> tuple[Path, bytes]:
    """The same request on the older route: what both a delivered row and an undelivered one hold."""
    done = control_row(root / "made")
    home = root / "workrunner" / ROW
    for name in ("library", "prepared"):
        shutil.copytree(done / name, home / name)
    lay(home / "case-files" / "listing.json", [{"id": "f1", "folderId": "d1", **LISTING, "folder": "Sent/letters"}])
    lay(home / "matter", "m1\n")
    lay(home / "requester", "bell@yard.example\n")
    return home, (done / "work" / "a.docx").read_bytes()


def put(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def finished(home: Path, *files: tuple[str, bytes, dict[str, Any]], message: str = REPLY) -> None:
    """The finish's two records and the checked bytes, in the layout a delivered row was read to have on 2026-12-23:
    no ``result.json``, no ``staged/``, one folder a file named by its sha256. The third of each: ``revises``."""
    filed, named = {}, []
    for n, (name, data, more) in enumerate(files):
        put(home / "checked" / joined.sha(data) / name, data)
        one = {"file_id": f"x{n}", "name": name, "bytes": len(data), "sha256": joined.sha(data)}
        filed[str(n)] = {"folder_id": "d1", **one, "dry_file_id": f"staged-{n}"}
        named.append({**one, "revises": None, **more})
    sent = dict(answer=[], files=named, form="document", message=message, owed_id=ROW)
    lay(home / "finish" / "finish-filed.json", filed)
    lay(home / "finish" / "record-sent.json", sent)
    lay(home / "delivered.json", {"owed_id": ROW, "at": AT, "from": str(home / "staged")})
    lay(home / ".DELIVERED", "2030-03-17\n")


def old_row(root: Path) -> Path:
    """Delivered, with everything else such a row holds beside what a case is made of."""
    home, data = _old(root)
    finished(home, ("a.docx", data, {}))
    sha = joined.sha(data)
    lay(home / "check.json", {"ok": True, "repeat": False, "sha256": [sha], "findings": [], "notes": [], "skipped": []})
    for name in ("checked.json", "check-seen.json", "voice_laid.json"):
        lay(home / name, {})
    for name in ("clients.json", "firm.json", "scope.json"):
        lay(home / "case-files" / name, {})
    lay(home / f"{ROW}.task", "")
    shelf = home / "library" / "letters"
    lay(home / "library" / "asked.json", [["letters", "letters"]])
    lay(home / "library" / "attorney-marks.json", [])
    lay(shelf / "examples" / "choice.json", {"attorney": {"name": "Pat Bell"}, "examples": [], "base": []})
    lay(shelf / "examples" / "voice.json", {})
    lay(shelf / "rules.txt", "")
    lay(home / "exhibits.txt", "")
    lay(home / "pages" / "log" / "1.txt", "=== log.pdf | page 1 ===\nThe log.")
    lay(home / "pages" / "log" / "1.laid", "0" * 64)
    lay(home / "pages" / f"filed-{sha[:16]}" / "1.txt", "=== a.docx | page 1 ===\nThe letter.")
    return home


def undelivered_row(root: Path) -> Path:
    """Held for its finish and never delivered, so with its ``result.json`` and ``staged/``."""
    home, data = _old(root)
    held = put(home / "checked" / joined.sha(data) / "a.docx", data)
    put(home / "staged" / "filed" / "0-a.docx", data)
    file = {"path": str(held), "name": "a.docx", "folder_name": "letters"}
    lay(home / "result.json", {"form": "document", "files": [file], "message": REPLY})
    lay(home / "staged" / "staged.json", {"matter_id": "m1"})
    held_filing = {"name": "a.docx", "kept": "0-a.docx", "folder_name": "letters"}
    lay(home / "staged" / "dry-manifest.json", {"filings": [held_filing]})
    return home


def job_row(root: Path) -> Path:
    """A delivered row of the older job frame: no request for a document."""
    home = root / "workrunner" / "01J8ZQ4M7T9V2XKCB5D3GHN6PX"
    cut = put(home / "cuts" / "b.pdf", b"cut")
    one = {"folder_id": "d1", "file_id": "x1", "name": "b.pdf", "bytes": 3, "sha256": joined.sha(b"cut")}
    lay(home / "filed.json", {"c1": {**one, "document": str(cut), "role": "record", "echo": ""}})
    lay(home / "pull.json", {})
    put(home / "state" / "state.db", b"")
    lay(home / "delivered.json", {"job": "job-1", "at": AT})
    return home
