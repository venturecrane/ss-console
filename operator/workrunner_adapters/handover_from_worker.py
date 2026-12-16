"""A worker's finished files, checked by code and laid out as a staged hand-over for the one finish
(handover_staged.py, its ``StagedSeat`` and ``stage``). bin/ops-monitor calls it on the
lead's result.

    python -m workrunner_adapters.handover_from_worker <row id> <result.json> --seat-app hermes-<slug>
        --repo <checkout> [--home ~/workrunner] [--pack law_ca]

CHECK FIRST (result_check.py): before anything is held, code's checks run on the result and write
``<home>/check.json``. A result that fails holds nothing, leaves no ``staged/``, prints
``STAGED <row> check_failed`` and exits nonzero; the monitor sends the worker back with check.json's path.
What is held is the check's own bytes (the filing scrub's), never the worker's raw files. ``stage_result`` is
the only way ``staged/`` is made, so a staged result proves the check passed.

``result.json``: ``{"form": "new_document" | "revision" | "answer", "files": [{"path", "revises"?}], "answer": [...],
"claims": [...], "bills"?: [...], "rows"?: [...], "message"?: "<the reply the lead wrote>"}`` (result_check.py says what each is). A new document's name and
folder, and a revision's file id and base sha256, are code's, never the worker's (result_check ``resolve``). Prints
``STAGED <row> <ending>``: ``staged_for_check`` is ready for the finish command it wrote into ``staged.json``.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from workrunner_adapters import handover_staged, result_check
from workrunner_adapters.lead_seat import MESSAGE
from workrunner_adapters.seat_calls import SeatCall


CHECK_FAILED = "check_failed"
try:  # the finish's own name for the lock (handover_finish.py), one home
    from workrunner_adapters.handover_finish import STAGE_LOCK  # pyright: ignore[reportAttributeAccessIssue] - #4713
except ImportError:  # pragma: no cover - until the finish lands beside this
    STAGE_LOCK = ".stage.lock"


def stage_result(seat: SeatCall, home: Path, owed_id: str, result: dict[str, Any], pack: str = "law_ca") -> str:
    """Check the result (result_check), then hold each checked file through a staged seat and ``stage`` it: the
    record and manifest the finish reads. A result staged again (the worker sent back) replaces the last one,
    until the finish has begun. A result that fails the check holds nothing and ends ``check_failed``.

    All of it under the row's stage lock (``<home>/.stage.lock``, handover_finish ``STAGE_LOCK``), which the finish
    takes too, with the finish re-tested once the lock is held: a stage and a finish never interleave. Any error
    leaves check.json failed (``check_crashed``) and nothing staged."""
    home.mkdir(parents=True, exist_ok=True)
    with open(home / STAGE_LOCK, "a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return "stage_busy"
        done = False
        try:
            end = _stage_locked(seat, home, owed_id, result, pack)
            done = True
            return end
        finally:
            if not done:
                shutil.rmtree(home / handover_staged.OUT, ignore_errors=True)
                result_check.crashed(home)
            fcntl.flock(lock, fcntl.LOCK_UN)


def _stage_locked(seat: SeatCall, home: Path, owed_id: str, result: dict[str, Any], pack: str) -> str:
    if (home / handover_staged.FINISH_HOME).exists():
        return "finish_begun"
    shutil.rmtree(home / handover_staged.OUT, ignore_errors=True)
    shutil.rmtree(home / result_check.CHECKED, ignore_errors=True)
    (home / "hand-work.task").touch()  # the agent holds this row: stage() leaves no pending-* task for SMD
    row = seat("handover_row", {"owed_id": owed_id})  # a read: the staged seat passes it through as it is
    if not row.get("ok"):
        return f"handover_row_{row.get('error') or 'unread'}"
    checked = result_check.run(home, row["row"], result, pack=pack, owed=owed_id)
    if not checked.ok:
        return CHECK_FAILED
    result = {**result, "files": checked.files}  # code's names and the checked bytes, never the worker's
    held = handover_staged.hold(seat, home)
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
        if str(result.get(MESSAGE) or "").strip():  # the lead's own reply; with none the seat sends its sentence
            record[MESSAGE] = str(result[MESSAGE])
        from workrunner_adapters import handover_job

        chronology_record = getattr(handover_job, "chronology_record", None)  # the seat's page allowance
        if chronology_record is not None:
            chron = chronology_record(home, row["row"])
            if isinstance(chron, str):
                return f"not_staged:chronology:{chron}"
            record |= chron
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
    ap.add_argument("--pack", default="law_ca")
    a = ap.parse_args(argv)
    home = Path(a.home) / a.owed_id
    seat = RealSeat(a.seat_app, Path(a.repo), log=lambda line: print(line, file=sys.stderr), scratch=home / "readback")
    end = stage_result(seat, home, a.owed_id, json.loads(Path(a.result).read_text(encoding="utf-8")), a.pack)
    print(f"STAGED {a.owed_id} {end}")
    return 0 if end == handover_staged.ENDING else 1


if __name__ == "__main__":
    raise SystemExit(main())
