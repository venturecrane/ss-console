"""What a litigation task ends with: the coded reason, the exceptions that carry
it, and the verdict the kind of work reads.

* ``held``: a PERSON must decide before the firm sees a list (a gate refused
  what the reads produced, an unexplained divergence from the last list, the
  filing folder is not ours to write). Final for this task; nothing filed.
* ``failed``: OUR machinery (a limit, a read that did not finish, a fetch a
  retry can fix, a short read-back). Resumable; SMD is alerted. Since
  2026-10-13 two failures page SMD by their own code: ``review_held`` (the
  pre-delivery review of the built workbook found a must-fix; nothing filed)
  and ``readback_mismatch`` (the file on the matter is not the bytes built).

A delivered verdict carries the ``proof`` block the daemon requires
(``tasks.proof.gate``): the workbook read back by id, size and sha256, and
the review's status (``code_only``: code checks, no model) and spend.

The verdict is ONE JSON object, the only line on stdout, and the same JSON in
``verdict.json`` (the kind of work prefers the file). Exit 0 delivered, 1 held,
2 failed.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

REASON_CODES = (
    "envelope_invalid",
    "config_missing",
    "scope_empty",
    "inventory_unreadable",
    "fetch_unfinished",
    # 2026-10-23: the files still to fetch do not fit on the volume.
    "disk_short",
    "read_incomplete",
    "gate_refused",
    "leak_found",
    "parity_hold",
    "filing_refused",
    "readback_mismatch",
    "review_held",
    "stage_unfinished",
    "limit",
    "no_verdict",
    "unexpected",
    "rehearsal",
    # 2026-10-15, the staff reassignment: a name the staff list cannot settle
    # (unknown, more than one person, or the person to move to is inactive).
    "staff_unresolved",
    # 2026-12-28: a case the person named to leave or to keep to that is not
    # exactly one of the outgoing person's cases; and the list of what would
    # move, which waits for an administrator's yes. Nothing was written.
    "case_unresolved",
    "awaiting_go",
    # 2026-10-24, a people scope (``people.py``): "my cases" from an address no
    # staff record carries (the firm's answer); a roster name the staff list
    # cannot place (ours); a matter list that carries no originating staff on
    # any row, so a person's files would be under-counted (ours).
    "requester_unresolved",
    "people_unresolved",
    "roles_unlisted",
    # A people scope whose matters' Staff tags (read per matter) could not be
    # read after every retry, or carried no tags list at all (ours).
    "staff_tags_unlisted",
    # 2026-10-24: the billing cycle's included status lists are used, or the
    # authored cap cannot be read. Written by the kind of work before the child starts
    # (``litigation_work_kind.LitigationWorkKind._allowance_hold``); nothing was spent.
    "list_allowance",
    # 2026-11-22: a model request too large for its model, never sent and never
    # billed (``request_size.py``): failed, resumable, SMD told, the firm not.
    "request_too_large",
)
REASON = re.compile(r"^(" + "|".join(REASON_CODES) + r"): ")
EXIT = {"delivered": 0, "held": 1, "failed": 2}


class LitigationHold(RuntimeError):
    """A person decides: held, nothing filed."""


class LitigationFailed(RuntimeError):
    """Our machinery: failed, resumable."""


@dataclass
class Verdict:
    verdict: str
    stage: str
    cents: int = 0
    matters_total: int = 0
    matters_reread: int = 0
    flags_new: int = 0
    files: list[dict[str, Any]] = field(default_factory=list)
    folder_id: str = ""
    reason: str | None = None
    proof: dict[str, Any] | None = None
    #: A deadlines report's named counts (``deadlines/book.py``); integers only.
    counts: dict[str, int] = field(default_factory=dict)
    #: A staff reassignment's wake detail (``reassign/run.py``): staff names,
    #: matter numbers and counts, never a client's name. Rides as ``reassign``.
    detail: dict[str, Any] = field(default_factory=dict)
    #: A staff reassignment's writes (``reassign/write.py``): method, path, status, and the staff ids each replaced.
    writes: list[dict[str, Any]] = field(default_factory=list)
    #: A staff reassignment's list of what would move (``reassign/run.py`` ``_list``), from its first run only.
    plan: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> str:
        """The interface's verdict. ``reason`` rides only when the run did not
        deliver (the kind records it on the ledger row, never on the wake)."""
        d: dict[str, Any] = {
            "verdict": self.verdict,
            "stage": self.stage,
            "cents": int(self.cents),
            "matters_total": int(self.matters_total),
            "matters_reread": int(self.matters_reread),
            "flags_new": int(self.flags_new),
            "files": list(self.files),
            "folder_id": self.folder_id,
        }
        if self.counts:
            d["counts"] = {str(k): int(v) for k, v in self.counts.items()}
        if self.detail:
            d["reassign"] = dict(self.detail)
        if self.writes:
            d["writes"] = list(self.writes)
        if self.plan:
            d["plan"] = dict(self.plan)
        if self.reason and self.verdict != "delivered":
            d["reason"] = self.reason[:500]
        if self.proof is not None and self.verdict == "delivered":
            d["proof"] = dict(self.proof)
        return json.dumps(d)

    @property
    def exit_code(self) -> int:
        return EXIT.get(self.verdict, 2)
