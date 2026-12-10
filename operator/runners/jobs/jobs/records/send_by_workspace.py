"""The seat sends what the firm's workspace settled for one records request: dry run, then confirm.

    python -m jobs.records.send_by_workspace <job_id> <record.json> --by workrunner --dry-run
    python -m jobs.records.send_by_workspace <job_id> <record.json> --by workrunner --confirm <digest> --plan <plan>

The record (``send_record``) is ids, hashes and outcome tokens per item: what the workspace's
reads named and code settled (``records_contract.picks``). The seat takes none of it on its word: it reads
the request's matter again, checks the person who asked, every item's words and every file, reads the
pages from the words (``send_plan``), cuts the attachments through the connector's one preparation path,
writes every word of the reply in code, and sends it once (``send_apply``). Every lane's seat writer rule
holds (``jobs.workspace_write``): the plan is saved before the first write, a repeat of the same confirm finishes it and never re-plans, one
record per job, ever.

EXIT: 0 done, a dry run printed, or already sent; 2 refused (nothing written: SMD looks); 3 a write failed
partway or a read failed for now (the same command again finishes it); 5 the seat changed since the
workspace read it (a file's bytes): nothing written, it reads again.
"""

from __future__ import annotations

import sys
from typing import Any

from .. import workspace_write
from . import send_apply, send_plan, send_record
from .workspace_job import BINDING, build


def shown(plan: dict[str, Any]) -> dict[str, Any]:
    """What would be sent, in counts and tokens: never the words or the bytes."""
    return {
        "verdict": plan["verdict"],
        "attachments": len(plan["cuts"]),
        "pages": sum(int(c["page_count"]) for c in plan["cuts"]),
        "items": plan["items"],
    }


WRITER = workspace_write.Writer(
    binding=BINDING,
    parse=send_record.parse,
    digest=send_record.digest,
    plan=send_plan.plan,
    apply=send_apply.apply,
    shown=shown,
    verb="send",
)


def main(argv: list[str] | None = None) -> int:
    prog, about = "jobs.records.send_by_workspace", (__doc__ or "").split("\n\n")[0]
    return workspace_write.main(argv, WRITER, build, prog, about)


__all__ = ["WRITER", "main", "shown"]


if __name__ == "__main__":
    sys.exit(main())
