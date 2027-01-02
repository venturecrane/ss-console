"""A litigation task's $0 dry sitting (dry_sitting.py): the child's doors and the scratch it runs in.

The litigation sitting (litigation_sitting.py) runs the task runner's own task in a CHILD process that opens its
own seat and its own model client, so the parent's DrySeat and stub never reach it. A dry sitting therefore
gives the child two other doors (``child_doors``):

* ``TASKS_SEAT=dry`` (runners/tasks/tasks/dry_seat.py): the real seat for reads; every write (the folder, each
  workbook, any connector request other than a read) logged in ``<out>/seat-writes.log`` as the command it
  would send, answered in its success shape, each filing copied into ``<out>/filed/`` and read back from there;
* ``TASKS_MODEL_CLIENT=stub`` on the stub worker (runners/tasks/tasks/paid/stub_client.py): no model is called;
  every call gets the reply that says nothing, and the process's own model clients are shut.

And it runs in the dry sitting's own scratch (``lay_scratch``), never the workspace's: the task homes are under
``<out>/home``, so the kind's data (its state and its store of paid text, ``litigation-data``) is
``<out>/home/litigation-data``, laid as a COPY of the workspace's (read only, never written), else read from the
seat as a first list would. What a past run of the list paid for is served from its saved reads: each matter's
``read1.json``, ``read2.json`` and ``read3.json`` laid in the dry task's own data folder, which the task's own
resume never asks a model for again.

Nothing here names a firm, a matter or a value from a file.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from document_deliverables.support import litigation_sitting as ls

#: Where the workspace keeps the kind's data: beside the workspace's task homes (litigation_sitting ``DATA``).
WORKSPACE_DATA = Path.home() / "workrunner" / ls.DATA
#: A matter's saved reads: what a run paid a model for, by matter (tasks/litigation/passes.py).
READS = ("read1.json", "read2.json", "read3.json")


class OutsideScratch(RuntimeError):
    """A dry sitting asked to run a litigation task outside its own out folder: refused, nothing written."""


def child_doors(out: Path, model_client: str) -> dict[str, str]:
    """The child's seat and model doors in a dry sitting (module docstring)."""
    from tasks import dry_seat  # pyright: ignore[reportMissingImports] - the task runner
    from document_deliverables.seat.wire import seat
    from tasks.paid import session  # pyright: ignore[reportMissingImports] - the task runner

    return {seat.SEAT_ENV: "dry", dry_seat.DRY_OUT_ENV: str(out), session.CLIENT_ENV: model_client}


def saved_reads_root(answers: Path) -> Path | None:
    """The folder of per-matter reads in a past litigation run: its home's task dir, a task dir, or its data."""
    for root in (answers / ls.TASK / "data" / "m", answers / "data" / "m", answers / "m"):
        if root.is_dir():
            return root
    return None


def lay_scratch(home: Path, out: Path, data_from: Path | None, answers_from: Path | None) -> dict[str, Any]:
    """The dry task's scratch: the kind's data copied in once, and the saved reads laid. Counts only."""
    base = out.resolve()
    if base not in home.resolve().parents:
        raise OutsideScratch(f"a dry litigation task runs only under its out folder ({out}), not {home}")
    got: dict[str, Any] = {"data": "seat", "reads_laid": 0}
    dest = ls.data_root(home)
    if dest.exists():
        got["data"] = "kept"
    elif data_from is not None and data_from.is_dir():
        shutil.copytree(data_from, dest, symlinks=True)
        got["data"] = "copied"
    reads = saved_reads_root(answers_from) if answers_from is not None else None
    if reads is not None:
        into = home / ls.TASK / "data" / "m"
        for matter in sorted(p for p in reads.iterdir() if p.is_dir()):
            for name in READS:
                src = matter / name
                if src.is_file() and not (into / matter.name / name).exists():
                    (into / matter.name).mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, into / matter.name / name)
                    got["reads_laid"] += 1
    return got


__all__ = ["READS", "WORKSPACE_DATA", "OutsideScratch", "child_doors", "lay_scratch", "saved_reads_root"]
