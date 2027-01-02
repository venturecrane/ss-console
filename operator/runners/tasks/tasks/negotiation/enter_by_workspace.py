"""The seat enters what the firm's workspace read for one negotiation watch run: dry run, then confirm.

    python -m tasks.negotiation.enter_by_workspace <task_id> <record.json> --by workrunner --dry-run
    python -m tasks.negotiation.enter_by_workspace <task_id> <record.json> --by workrunner --confirm <digest> --plan <plan>

The record (``enter_record``) is what the workspace's readers listed for each matter of the run
``plan_by_workspace`` gave it. The seat takes no reader's word: it works the run out again, fetches each file
again and checks its bytes, and decides every event in code (``enter_plan``); then it writes the rows, moves
each matter's cursor only past what was handled, sends the firm one email per notice and ends the task
delivered (``enter_apply``). Every kind's seat writer rule holds (``tasks.workspace_write``): the plan is
saved before the first write, a repeat of the same confirm finishes it and never re-plans, one record per
task. A dry run and a confirm print ``outcomes``: one object per event decided or
question raised (``enter_outcomes``).

A HOLD-AND-CHECK RUN of given documents has no task: ``<task_id>`` is a name that is not a task id (such as
``dry-sitting-negotiation-1``), ``--dry-run`` only, and the record's documents are files of any matter
(``plan_by_workspace --files`` or ``--held``). It prints ``digest`` and ``outcomes`` and writes nothing.

EXIT: 0 done, a dry run printed, or already entered; 2 refused (nothing written: SMD looks); 3 a write
failed partway or a read failed for now (the same command again finishes it); 5 the seat changed since the
workspace read it (a file's bytes, the tabs, the run's documents): nothing written, it reads again.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from .. import hand_delivery, retention, workspace_take, workspace_write
from document_deliverables.seat.wire.broker_client import BrokerError
from ..hand_delivery import Refused
from ..workspace_write import Changed, Transient
from . import enter_apply, enter_plan, enter_record, plan_budget
from .workspace_task import BINDING, build

_ULID = re.compile(r"\A[0-9A-HJKMNP-TV-Z]{26}\Z")
_DRY_NAME = re.compile(r"\A[a-z][a-z0-9-]{0,63}\Z")


def outcomes(plan: dict[str, Any]) -> list[dict[str, Any]]:
    return [o for mp in plan["matters"] for o in mp["outcomes"]]


def shown(plan: dict[str, Any]) -> dict[str, Any]:
    """What would be written, in counts, and every decided event (``outcomes``)."""
    groups = [g for mp in plan["matters"] for g in mp["groups"]]
    return {
        "matters": len(plan["matters"]),
        "rows": sum(len(g["entries"]) for g in groups),
        "notices": sum(len(mp["notices"]) for mp in plan["matters"]),
        "held": sum(len(mp["held"]) for mp in plan["matters"]),
        "kept_new": sum(len((mp["retrying"] or {}).get("files") or {}) for mp in plan["matters"]),
        "outcomes": outcomes(plan),
    }


def apply(work_kind: Any, task_id: str, plan: dict[str, Any]) -> None:
    """The confirmed plan written (``enter_apply.apply``), then the plan read's kept reads removed: the task
    is delivered (``plan_budget.forget``). A write that failed partway keeps them for its own finish."""
    enter_apply.apply(work_kind, task_id, plan)
    plan_budget.forget(work_kind, task_id)


WRITER = workspace_write.Writer(
    binding=BINDING,
    parse=enter_record.parse,
    digest=enter_record.digest,
    plan=enter_plan.plan,
    apply=apply,
    shown=shown,
    verb="enter",
)


def dry_given(work_kind: Any, name: str, rec: Any, by: str) -> int:
    """A hold-and-check run of given documents: decided, printed, nothing written."""
    try:
        if by != workspace_write.DOCUMENT_DELIVERABLES:
            raise Refused(
                f"only the Document Deliverables System writes this way (--by {workspace_write.DOCUMENT_DELIVERABLES})"
            )
        if work_kind is None:
            raise Refused(f"this seat runs no {BINDING.noun} kind of work")
        fields = enter_record.parse({**rec, "task": name} if isinstance(rec, dict) else rec, name, {})
        with retention.workspace_scratch(work_kind, f"enter-{name}") as tmp:
            plan = enter_plan.dry_given(work_kind, fields, Path(tmp))
    except Changed as exc:
        print(json.dumps({"ok": False, "changed": True, "reason": str(exc)}))
        return workspace_write.CHANGED
    except Transient as exc:
        print(json.dumps({"ok": False, "retry": True, "reason": str(exc)}))
        return workspace_write.PARTWAY
    except (Refused, OSError, ValueError, BrokerError) as exc:
        print(json.dumps({"ok": False, "refused": str(exc)}))
        return workspace_write.REFUSED
    digest = hand_delivery.digest({"given": name, **{k: fields[k] for k in ("asks", "documents", "matters")}})
    print(json.dumps({"dry_run": True, "task_id": name, "digest": digest, "outcomes": outcomes(plan)}))
    return workspace_write.DONE


def main(argv: list[str] | None = None) -> int:
    prog, about = "tasks.negotiation.enter_by_workspace", (__doc__ or "").split("\n\n")[0]
    args = list(sys.argv[1:] if argv is None else argv)
    a = workspace_write.parser(prog, about).parse_args(args)
    if _ULID.match(a.task_id):
        return workspace_write.main(args, WRITER, build, prog, about)
    if not a.dry_run or not _DRY_NAME.match(a.task_id):
        print(json.dumps({"ok": False, "refused": "a name that is not a task id is a hold-and-check dry run only"}))
        return workspace_write.REFUSED
    workspace_write.exit_on_signals()
    workspace_take.daemon_env(BINDING)
    try:
        rec = hand_delivery.read_record(a.record)
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "refused": f"the record cannot be read: {exc}"}))
        return workspace_write.REFUSED
    return dry_given(build(), a.task_id, rec, a.by.strip())


__all__ = ["WRITER", "apply", "dry_given", "main", "outcomes", "shown"]


if __name__ == "__main__":
    sys.exit(main())
