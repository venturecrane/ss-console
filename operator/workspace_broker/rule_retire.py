"""Retire an installed firm rule as a duplicate of another, as SMD (2026-12-02).

    python -m workspace_broker.rule_retire <rule id> --duplicate-of <rule id> \\
      --by <smd address> --reason "<why it is a duplicate>"            # a dry run
    ... the same with --confirm                                          # retire it
    python -m workspace_broker.rule_retire <rule id> --duplicate-of <rule id> --probe [--run <run id>]

Run the way ``ops_close`` is run (its docstring names the seat's interpreter):
root only, on the seat; the broker refuses ``rule_retire_by_smd`` and
``rule_retire_probe`` from any other uid.

Without ``--confirm`` nothing is written: the broker prints both rules' reach
and what would be retired. With it, the broker checks again and spools the
retire for the root intake, which removes the rule from the seat's store.
``--probe`` (a minute or two after) prints whether the store no longer carries
the retired rule and still carries the other; ``--run`` adds the intake's
answer while it waits. The checks are the broker's (``rule_retire_verbs``).

Exit status: 0 retired, spooled, or a clean dry run or probe; 2 refused;
3 the broker could not be reached.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from . import ops_close

VERB = "rule_retire_by_smd"
PROBE = "rule_retire_probe"


def build_request(a: argparse.Namespace) -> dict[str, Any]:
    """The one request this tool sends. Validation is the broker's, not ours."""
    ids = {"proposal_id": a.rule_id.strip().lower(), "duplicate_of": a.duplicate_of.strip().lower()}
    if a.probe:
        return {"action": PROBE, **ids, **({"run_id": a.run} if a.run else {})}
    return {"action": VERB, **ids, "retired_by": a.retired_by, "reason": a.reason, "confirm": a.confirm}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="workspace_broker.rule_retire", description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("rule_id", help="the duplicate rule's id (the XXXX in [rule XXXX])")
    ap.add_argument("--duplicate-of", required=True, help="the id of the rule that stays")
    ap.add_argument("--by", dest="retired_by", help="the SMD address retiring it")
    ap.add_argument("--reason", help="why it is a duplicate (SMD's own words, kept on the audit row)")
    ap.add_argument("--confirm", action="store_true", help="retire it; without this, a dry run that writes nothing")
    ap.add_argument("--probe", action="store_true", help="print where the retire stands, and exit")
    ap.add_argument("--run", help="with --probe: the run id the retire printed")
    ap.add_argument("--socket", default=os.environ.get(ops_close.SOCKET_ENV, ops_close.DEFAULT_SOCKET))
    a = ap.parse_args(argv)
    if not a.probe and not (a.retired_by and a.reason):
        ap.error("--by and --reason are required to retire a rule")
    request = build_request(a)
    try:
        reply = ops_close.call_broker(request, a.socket)
    except (OSError, ValueError) as exc:
        print(f"UNREACHABLE: could not talk to the broker at {a.socket}: {exc}", file=sys.stderr)
        return 3
    if not reply.get("ok") or reply.get("accepted") is False:
        why = reply.get("reason") or reply.get("message") or reply.get("error") or "unknown refusal"
        print(f"REFUSED: {why}", file=sys.stderr)
        return 2
    print(json.dumps(reply, indent=1, sort_keys=True))
    if a.probe:
        state = "retired" if reply.get("retired") else "not retired yet"
        print(f"rule {request['proposal_id']}: {state}", file=sys.stderr)
    elif reply.get("dry_run"):
        print(f"dry run: rule {request['proposal_id']} would be retired; nothing was written", file=sys.stderr)
    else:
        print(f"retire of rule {request['proposal_id']} spooled on run {reply.get('run_id')}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
