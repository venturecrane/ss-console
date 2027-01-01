"""A delivered form set's answer values, saved so a change request revises them.

At delivery every form unit writes ``form-answers.json`` in its data dir: the
checked list, the form and revision, the responding party, whether requests
for admission were served, the definition boxes, the filed draft's name, and
every answer value with its verified cites. The drafting kind of work copies the
task's records into its run dir store (``drafting_work_kind.FORM_ANSWERS``, one
file per delivered task, ``<run dir>/drafting-form-answers/<job id>.json``)
when the task is delivered, and into a revise task's data dir as
``prior-form-answers.json`` when the broker queues a revision of that task
(``revise_stage``). The values are text read from the matter file; the store
goes with the run dir.

A response task's record also carries its frozen served sets (the requests as
served, verbatim) and what each was filed as (``SERVED_FILES``), and is kept
for those alone when it filed no form set: a revision of every filed response
(``revise/set_run.py``) pins each file's responses to the request numbers
served, long after the task dir is gone. The same purge removes them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from records_contract import both_names


UNIT_FILE = "form-answers.json"
#: In a revise task's data dir: the prior task's saved units.
PRIOR = "prior-form-answers.json"


#: The kind's store of delivered form sets' records, under its run dir.
STORE = "drafting-form-answers"


def _matter_of(data: Path) -> str:
    """The task's matter id, from its ``job.json`` beside the data dir; "" when unread."""
    p = Path(data).parent / "job.json"
    try:
        doc = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except ValueError:
        doc = {}
    return str(doc.get("matter_id") or "") if isinstance(doc, dict) else ""


#: A response task's frozen served sets and what each was filed as
#: (``served.PLAN``, ``served.OUTCOMES``), kept beside its form records so a
#: revision pins each filed response to its request numbers (``revise/set_run``).
SERVED_FILES = {"served": "served-plan.json", "served_outcomes": "served-outcomes.json"}


def _served_of(data: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, name in SERVED_FILES.items():
        p = Path(data) / name
        try:
            sets = both_names.read_json(p).get("sets") if p.is_file() else None
        except (ValueError, AttributeError):
            sets = None
        if isinstance(sets, list):
            out[key] = sets
    return out


def keep(run_dir: Path, task_id: str, data: Path, *, units: bool = True) -> bool:
    """A delivered task's form records and served sets into the kind's store
    (root, ``drafting_work_kind._report``). ``units`` False keeps the served sets
    alone: a set SMD filed by hand (``deliver_by_smd``) is pinned to the request
    numbers served, but the task's own form values are not what was filed."""
    recs, served = task_records(data) if units else [], _served_of(data)
    if not recs and not served:
        return False
    d = Path(run_dir) / STORE
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f".{task_id}.json.tmp"
    doc = {"task_id": task_id, "matter_id": _matter_of(data), "units": recs, **served}
    tmp.write_text(json.dumps(both_names.stored(doc), indent=1), encoding="utf-8")
    tmp.replace(d / f"{task_id}.json")
    return True


def purge(run_dir: Path, *, task: str | None = None, matter: str | None = None) -> list[str]:
    """Remove the store's records for one task or one matter; the names removed."""
    d = Path(run_dir) / STORE
    gone: list[str] = []
    for p in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            doc = both_names.read_json(p)
        except ValueError:
            doc = {}
        doc = doc if isinstance(doc, dict) else {}
        if (task and (p.stem == task or doc.get("task_id") == task)) or (matter and doc.get("matter_id") == matter):
            p.unlink()
            gone.append(p.name)
    return gone


def main(argv: list[str] | None = None) -> int:
    """``python -m tasks.drafting.forms.saved purge --task <id> | --matter <id> [--run-dir <dir>]``."""
    import argparse
    import os

    from ...daemon import DEFAULT_RUN_DIR, RUN_DIR_ENV

    ap = argparse.ArgumentParser(prog="python -m tasks.drafting.forms.saved")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pp = sub.add_parser("purge", help="remove a task's or a matter's saved form answers from the kind's store")
    who = pp.add_mutually_exclusive_group(required=True)
    who.add_argument("--task", "--job")
    who.add_argument("--matter")
    pp.add_argument("--run-dir", default=os.environ.get(RUN_DIR_ENV) or DEFAULT_RUN_DIR)
    a = ap.parse_args(argv)
    gone = purge(Path(a.run_dir), task=a.task, matter=a.matter)
    print(f"removed {len(gone)} record(s) from {Path(a.run_dir) / STORE}" + "".join(f"\n  {n}" for n in gone))
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())


def hand_to(run_dir: Path, prior_task_id: str, data: Path) -> bool:
    """A revise task's copy of the prior task's records (root, ``drafting_work_kind._write_job``)."""
    src = Path(run_dir) / STORE / f"{prior_task_id}.json"
    if not src.is_file():
        return False
    Path(data).mkdir(parents=True, exist_ok=True)
    (Path(data) / PRIOR).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    return True


#: In a set revision's data dir: each prior task's stored record, by task id.
PRIOR_RECORDS = "prior-records"


def hand_all(run_dir: Path, prior_task_ids: list[str], data: Path) -> list[str]:
    """A set revision's copies of every prior task's record it names (root,
    ``drafting_work_kind._write_job``); the ids copied."""
    out = []
    for jid in dict.fromkeys(prior_task_ids):
        src = Path(run_dir) / STORE / f"{jid}.json"
        if src.is_file():
            dest = Path(data) / PRIOR_RECORDS
            dest.mkdir(parents=True, exist_ok=True)
            (dest / f"{jid}.json").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
            out.append(jid)
    return out


def task_records(data: Path) -> list[dict[str, Any]]:
    """Every form unit's saved record in a task's data dir (root, then ``set-*``)."""
    paths = [Path(data) / UNIT_FILE, *sorted(Path(data).glob(f"*/{UNIT_FILE}"))]
    out = []
    for p in paths:
        if p.is_file():
            rec = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(rec, dict) and isinstance(rec.get("answers"), list):
                out.append(rec)
    return out
