"""A worker's finished files, laid out as a staged hand-over for the one finish (handover_staged.py, its
``StagedSeat`` and ``stage``; nothing else, no checks of its own). The monitor agent's brief calls it.

    python -m workrunner_adapters.handover_from_worker <row id> <result.json> --seat-app hermes-<slug>
        --repo <checkout> [--home ~/workrunner]

``result.json``: ``{"form": "new_document" | "revision" | "answer", "files": [...], "answer": [...]}``, each file
``{"path", "name", "folder_name"}`` for a new document, or ``{"path", "file_id", "base_sha256"}`` for a new
version of a filed file (the finish refuses it if the live file is no longer at ``base_sha256``). Prints
``STAGED <row> <ending>``: ``staged_for_check`` is ready for the finish command it wrote into ``staged.json``.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from workrunner_adapters import handover_staged
from workrunner_adapters.seat_calls import SeatCall


def stage_result(seat: SeatCall, home: Path, owed_id: str, result: dict[str, Any]) -> str:
    """Hold each file through a staged seat, then ``stage`` it: the record and manifest the finish reads. A
    result staged again (the worker sent back) replaces the last one, until the finish has begun."""
    if (home / handover_staged.FINISH_HOME).exists():
        return "finish_begun"
    shutil.rmtree(home / handover_staged.OUT, ignore_errors=True)
    (home / "hand-work.task").touch()  # the agent holds this row: stage() leaves no pending-* task for SMD
    held = handover_staged.hold(seat, home)
    row = held("handover_row", {"owed_id": owed_id})
    if not row.get("ok"):
        return f"handover_row_{row.get('error') or 'unread'}"
    matter = str(row["row"].get("matter_id") or "")

    def deliver(s: SeatCall, _home: Path, _owed: str) -> str:
        files = []
        for f in result.get("files") or []:
            if f.get("file_id"):
                args = {"matter_id": matter, "file_id": f["file_id"], "base_sha256": f["base_sha256"]}
                got = s("file_version", {**args, "path": f["path"]})
            else:
                args = {"matter_id": matter, "folder_id": "", "folder_name": f["folder_name"], "name": f["name"]}
                got = s("file", {**args, "path": f["path"]})
            keys = ("file_id", "name", "bytes", "sha256")
            files.append({k: got[k] for k in keys} | ({"revises": f["file_id"]} if f.get("file_id") else {}))
        record = {"owed_id": owed_id, "form": result["form"], "files": files, "answer": result.get("answer") or []}
        got = s("handover_deliver", {"record": record})
        return f"deliver_{got.get('error')}"

    def could_not(_s: SeatCall, _home: Path, _owed: str, code: str, why: str) -> str:
        return f"not_staged:{code}:{why}"  # nothing ended on the seat: the agent leaves the row for a person

    return handover_staged.stage(held, home, owed_id, matter, deliver, could_not)


def main(argv: list[str] | None = None) -> int:
    from workrunner_adapters.seat_calls import RealSeat

    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.handover_from_worker")
    ap.add_argument("owed_id")
    ap.add_argument("result")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--home", default=str(Path.home() / "workrunner"))
    a = ap.parse_args(argv)
    home = Path(a.home) / a.owed_id
    seat = RealSeat(a.seat_app, Path(a.repo), log=lambda line: print(line, file=sys.stderr), scratch=home / "readback")
    end = stage_result(seat, home, a.owed_id, json.loads(Path(a.result).read_text(encoding="utf-8")))
    print(f"STAGED {a.owed_id} {end}")
    return 0 if end == handover_staged.ENDING else 1


if __name__ == "__main__":
    raise SystemExit(main())
