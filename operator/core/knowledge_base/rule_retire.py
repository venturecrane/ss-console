"""Retire an installed firm rule as a duplicate of another, as SMD (2026-12-02).

    python -m workspace_broker.rule_retire <rule id> --duplicate-of <rule id> \\
      --by <smd address> --reason "<why it is a duplicate>"            # a dry run
    ... the same with --confirm --expect <fingerprint>                   # retire it
    python -m workspace_broker.rule_retire <rule id> --duplicate-of <rule id> --probe [--run <run id>]

Run the way ``ops_close`` is run (its docstring names the seat's interpreter):
root only, on the seat; the broker refuses ``rule_retire_by_smd`` and
``rule_retire_probe`` from any other uid. Root reads the firm's drafting file
(``rules_without_code``) here and sends it, because the broker cannot read it.

Without ``--confirm`` nothing is written: the broker prints both rules' reach,
how they match (``same_words``, the only proof) and the retired rule's
fingerprint. With it, and ``--expect`` naming that fingerprint, the broker
checks again and spools the retire for the root intake, which removes the rule
from the seat's store.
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

from workspace_broker import ops_close

VERB = "rule_retire_by_smd"
PROBE = "rule_retire_probe"


#: The firm's drafting file, which only root can read (root:tasks 0640).
FIRM_FILE_NAME = "drafting-firm.yaml"


def uncoded(directory: str | None = None) -> list[Any] | None:
    """The firm file's ``rules_without_code``, or None when the seat has no
    drafting file. A file that cannot be read or parsed raises: the broker must
    never be told "nothing listed" when the list could not be read."""
    import yaml  # the broker venv's; imported here so --probe needs none

    from workspace_broker import seat_layout

    path = os.path.join(directory or seat_layout.DRAFTING_INPUTS, FIRM_FILE_NAME)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        try:
            data = yaml.safe_load(fh)
        except yaml.YAMLError as exc:
            raise ValueError(f"{path}: not valid YAML ({type(exc).__name__})") from exc
    listed = data.get("rules_without_code") if isinstance(data, dict) else None
    if listed is not None and not isinstance(listed, list):
        raise ValueError(f"{path}: rules_without_code is not a list")
    return listed or []


def build_request(a: argparse.Namespace, listed: list[Any] | None = None) -> dict[str, Any]:
    """The one request this tool sends. Validation is the broker's, not ours."""
    ids = {"proposal_id": a.rule_id.strip().lower(), "duplicate_of": a.duplicate_of.strip().lower()}
    if a.probe:
        return {"action": PROBE, **ids, **({"run_id": a.run} if a.run else {})}
    req = {"action": VERB, **ids, "retired_by": a.retired_by, "reason": a.reason, "confirm": a.confirm}
    return req | {"uncoded": listed, **({"expect": a.expect} if a.expect else {})}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="workspace_broker.rule_retire", description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("rule_id", help="the duplicate rule's id (the XXXX in [rule XXXX])")
    ap.add_argument("--duplicate-of", required=True, help="the id of the rule that stays")
    ap.add_argument("--by", dest="retired_by", help="the SMD address retiring it")
    ap.add_argument("--reason", help="why it is a duplicate, in SMD's own words; the firm's audit export carries it")
    ap.add_argument("--confirm", action="store_true", help="retire it; without this, a dry run that writes nothing")
    ap.add_argument("--probe", action="store_true", help="print where the retire stands, and exit")
    ap.add_argument("--run", help="with --probe: the run id the retire printed")
    ap.add_argument("--expect", help="with --confirm: the fingerprint the dry run printed")
    ap.add_argument("--socket", default=os.environ.get(ops_close.SOCKET_ENV, ops_close.DEFAULT_SOCKET))
    a = ap.parse_args(argv)
    if not a.probe and not (a.retired_by and a.reason):
        ap.error("--by and --reason are required to retire a rule")
    if a.confirm and not a.expect:
        ap.error("--confirm needs --expect <the fingerprint the dry run printed>")
    try:
        listed = None if a.probe else uncoded()
    except (OSError, ValueError) as exc:
        print(f"REFUSED: the firm's drafting file could not be read: {exc}", file=sys.stderr)
        return 2
    request = build_request(a, listed)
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
        print(
            f"dry run: rule {request['proposal_id']} would be retired ({reply.get('match')}); nothing was written. "
            f"To retire it: --confirm --expect {reply.get('fingerprint')}",
            file=sys.stderr,
        )
    else:
        print(f"retire of rule {request['proposal_id']} spooled on run {reply.get('run_id')}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
