"""One matter, and one conversation, is worked by one route at a time while a workspace still has both.

The older route's rows are claims in ``~/finisher/claims/`` (ops-machine/bin/ops-finisher-claim), each with the keys of
what it is on: hashes of the matter's number and of the conversation, made as ops-machine/finisher/candidates.py
``claim_keys`` makes them. A pass keeps the same keys in its own file, where that claim looks before it starts a row.

- A row waits while a pass at work here shares a key with it, unless that pass is itself behind a row.
- A pass starts no run of the Lead while a row at work here shares a key with it and the seat still has that row as this
  workspace's. A row back with SMD, or closed, holds nothing. One waiting to hear from the firm holds nothing either.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from control.workspace.home import NotLaid, Pass, read_json
from workrunner_adapters import still_ours

HANDED = "as_asked"
#: A claim's states while its row is worked, and how one ends that hands the row to its lead (ops-workrunner-run).
AT_IT, TO_ITS_LEAD = ("running", "continue", "retry"), ("to_monitor", "staged_for_check")


def key(tag: str, value: str) -> str:
    return tag + hashlib.sha256(f"{tag}:{value}".encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Older:
    claims: Path
    seat: Callable[[str, dict[str, Any]], dict[str, Any]]  # the seat's reads

    def keep_keys(self, p: Pass) -> None:
        """What the pass is on, in its file. The matter's number is asked of the seat once."""
        matter, known = str(p.get("matter_id") or ""), p.get("numbered") or {}
        if matter and known.get("matter_id") != matter:
            got = self.seat("matter_record", {"matter_id": matter})
            if not got.get("ok"):
                raise NotLaid("matter_record")
            known = {"matter_id": matter, "number": str((got.get("record") or {}).get("matter_number") or "").strip()}
        on = [key("m", known["number"])] if matter and known.get("number") else []
        on += dict.fromkeys(key("t", e["conversation_id"]) for e in p["emails"] if e.get("conversation_id"))
        if on != p.get("keys") or known != p.get("numbered"):
            p.save(keys=on, numbered=known)

    def ahead(self, p: Pass) -> str:
        """The row at work here that the pass must wait for, or nothing."""
        self.keep_keys(p)
        mine, over = set(p["keys"]), list(p.get("rows_over") or [])
        found = ""
        for path in sorted(self.claims.glob("*.json")):
            claim = read_json(path) or {}
            theirs, row = claim.get("keys"), path.stem
            if claim.get("kind") != HANDED or not self._live(claim) or row in over:
                continue
            if theirs is not None and not mine & set(theirs):
                continue
            got = still_ours.read(self.seat, row)
            if isinstance(got, str) and got.removeprefix("handover_row_") in still_ours.CLOSED:
                over.append(row)
                continue
            found = row  # still the workspace's, or the seat did not say
            break
        if over != (p.get("rows_over") or []) or found != (p.get("behind") or ""):
            p.save(rows_over=over, behind=found)
        return found

    @staticmethod
    def _live(claim: dict[str, Any]) -> bool:
        ended = str(claim.get("reason") or "").partition(":")[0]
        return claim.get("state") in AT_IT or (claim.get("state") == "done" and ended in TO_ITS_LEAD)


__all__ = ["Older", "key"]
