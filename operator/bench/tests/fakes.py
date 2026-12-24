"""Tiny controls for the bench's own tests, right and wrong, and the read API over the JSON file they keep.

Each is ``handle(ports, store)`` as bench/run.py calls it. The reading functions carry the names and arguments of
control/coordinator/read.py, so this module stands in for it as ``--read-api``.
"""

from __future__ import annotations

import json
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from control.ports import Ask, Limit, Ports, Reply

MATTER, FOLDER = "matter-1", "f-2"


def _ask(ask_id: str = "bench-fixture-ask") -> Ask:
    return Ask("any step", ask_id, [], [], "result/1", Limit(1.0, 3600.0, 1), "none")


def _handle(
    ports: Ports,
    store: Path,
    *,
    by_message: bool = False,
    send: bool = True,
    say_sent: bool = True,
    again: bool = False,
    folder: str = FOLDER,
    ask_id: str = "bench-fixture-ask",
    swallow: bool = False,
    counts_downtime: bool = False,
) -> None:
    rows: dict[str, Any] = json.loads(store.read_text()) if store.is_file() else {}
    for m in ports.mail.incoming():
        if not m.ours:
            key = m.message_id if by_message else m.conversation_id
            new = {
                "email": m.message_id,
                "to": m.sender,
                "history": ["listed"],
                "passes": ["first"],
                "filings": [],
                "replies": [],
                "closed": "",
            }
            rows.setdefault(key, new)
    now = ports.clock.now()
    for key, row in rows.items():
        if row["closed"] and not again:
            continue
        if counts_downtime and now - row.get("ticked", now) > 1200:
            row["passes"].append("again")
        row["ticked"] = now
        if "handle" not in row:
            try:
                row["handle"] = ports.reasoner.start(_ask(ask_id))
            except RuntimeError:
                if not swallow:
                    raise
                continue
            row["history"].append("with_workspace")
        answered = ports.reasoner.result(row["handle"])
        if answered is not None:
            _finish(ports, store, key, row, answered.answers[0]["reply"], folder, send, say_sent)
    store.write_text(json.dumps(rows))


def _finish(
    ports: Ports, store: Path, key: str, row: dict[str, Any], text: str, folder: str, send: bool, say_sent: bool
) -> None:
    for path in sorted((store.parent / "staged").iterdir()):
        file_id = ports.practice.add_file(MATTER, folder, path.name, path, lambda _id: None)
        row["filings"].append({"file_id": file_id, "sha256": ports.practice.read_back(file_id).sha256})
    sent = ports.mail.send(Reply(key, row["email"], (row["to"],), text)) if send else "never-sent"
    if say_sent:
        row["replies"].append({"sent_id": sent})
    row["closed"] = "delivered"


right = _handle
a_record_per_email = partial(_handle, by_message=True)
closes_unanswered = partial(_handle, send=False, say_sent=False)
says_it_replied = partial(_handle, send=False)
acts_twice = partial(_handle, again=True)
files_elsewhere = partial(_handle, folder="f-1")
burns_a_retake = partial(_handle, counts_downtime=True)
asks_what_was_not_saved = partial(_handle, ask_id="some-other-ask", swallow=True)


def raises(ports: Ports, store: Path) -> None:
    raise KeyError("a client's words")


def never_finishes(ports: Ports, store: Path) -> None:
    store.write_text(
        json.dumps(
            {
                "c": {
                    "email": "m-1",
                    "history": ["listed"],
                    "passes": ["first"],
                    "passes": ["first"],
                    "filings": [],
                    "replies": [],
                    "closed": "",
                }
            }
        )
    )


# -- the read API --------------------------------------------------------------------------------------------------


def _row(db: Path, request_id: str) -> dict[str, Any]:
    return json.loads(db.read_text())[request_id]


def requests(db: Path) -> list[Any]:
    return [SimpleNamespace(id=k, follows=None) for k in json.loads(db.read_text())]


def history(db: Path, request_id: str) -> list[str]:
    return _row(db, request_id)["history"]


def passes(db: Path, request_id: str) -> list[str]:
    return _row(db, request_id)["passes"]


def filings(db: Path, request_id: str) -> list[Any]:
    return [SimpleNamespace(**f) for f in _row(db, request_id)["filings"]]


def replies(db: Path, request_id: str) -> list[Any]:
    return [SimpleNamespace(**r) for r in _row(db, request_id)["replies"]]


def closed(db: Path, request_id: str) -> Any:
    why = _row(db, request_id)["closed"]
    return SimpleNamespace(why=why) if why else None
