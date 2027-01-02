"""Record a firm rule a client asked for in writing, as SMD (2026-11-23).

    python -m workspace_broker.rule_record --sender <attorney> --message-id <mailbox id> \\
      --text "<the rule, verbatim from that email>" --doc-kinds discovery_response \\
      [--output-class work_product] [--property voice] [--attorney "<name>"] \\
      --by <smd address> --reason "<why>" --dry-run
    ... the same, with --confirm <digest> in place of --dry-run
    python -m workspace_broker.rule_record --probe <proposal_id> [--specs /var/lib/smd-config/specs]

Run the way ``ops_close`` is run (its docstring names the seat's interpreter):
root only, on the seat; the broker refuses ``rule_record_by_smd`` and
``rule_record_probe`` from any other uid. ``--text`` may be given as
``--text-file`` instead, which keeps an apostrophe out of the shell's way.

The rule's text must be the client's own words. The broker checks the email in
the mailbox itself (rostered sender, a received message from that sender in the
Inbox, recorded arriving, the rule's text in what he wrote)
and records the rule through the path a confirmed "yes" takes. The dry run
prints what will be recorded and a digest; the live run repeats it with
``--confirm``. Duplicates are the broker's to decide.

``--probe`` prints the rule's state, its install run, ``installed_at``, and
whether ``classes/work_product/wording.json`` (the store the drafting and
demand kinds read) carries it under a manifest that vouches for the file. A
rule the store carries is installed, and the item SMD owed for it is closed
(``owed_closed``, ``rule_owed_close``).

The dry run prints each property's count of installed rules and what this one
makes it (``adjustments``); one past the applier's limit is refused before
anything is written.

MORE THAN ONE PIECE. A rule that says what the client asked only with other words
of the email (the heading over a list, the line after it, the sentence "this"
points to) is given with them: ``--text`` or ``--text-file`` once for each piece,
in the order they stand. They are joined in that order. Read the dry run's text as
someone who never sees the email: it must say what the client asked by itself.

SET TYPES AND REPLACING (2026-12-02). ``--set-types form_interrogatories,...``
limits a discovery_response rule to those served sets, only when the sender
named them. A record that restates an installed rule of his narrower
replaces it automatically; ``--replaces <id,...>`` names others. The dry run
prints each replaced rule with its reach, and the slots the property has left.

Exit status: 0 recorded (or a clean dry run, or already recorded), 2 refused,
3 the broker could not be reached.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from workspace_broker import ops_close, seat_layout
from core.knowledge_base.rule_store_read import WORDING_REL, wording_rules  # noqa: F401 - re-exported: the tests and --probe read them here

VERB = "rule_record_by_smd"
PROBE = "rule_record_probe"


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="workspace_broker.rule_record", description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--probe", metavar="PROPOSAL_ID", help="print where a recorded rule stands, and exit")
    ap.add_argument("--specs", default=seat_layout.SPECS, help="the seat's spec store (read by --probe)")
    ap.add_argument("--sender", help="the attorney who asked, as the email's sender")
    ap.add_argument("--message-id", help="the email's id in the seat's mailbox (requests index vendor_message_id)")
    ap.add_argument("--text", action="append", help="the rule, verbatim from the email; again for each further piece")
    ap.add_argument("--text-file", dest="text", action="append", type=lambda path: Path(path).read_text("utf-8"))
    ap.add_argument("--output-class", default="work_product")
    ap.add_argument("--property", default="voice", choices=("voice", "format"))
    ap.add_argument("--doc-kinds", help="comma-separated kinds, named_in_the_rule, or operator_emails alone")
    ap.add_argument("--attorney", help="only this attorney's documents (optional)")
    ap.add_argument("--set-types", help="comma-separated served sets he named, e.g. form_interrogatories")
    ap.add_argument("--replaces", help="comma-separated ids of installed rules this one takes the place of")
    ap.add_argument("--by", dest="recorded_by", help="the SMD address recording it")
    ap.add_argument("--reason", help="why SMD records it (kept off the ledger)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--confirm", help="the digest the dry run printed")
    ap.add_argument("--socket", default=os.environ.get(ops_close.SOCKET_ENV, ops_close.DEFAULT_SOCKET))
    return ap


def _call(request: dict[str, Any], socket_path: str) -> dict[str, Any] | None:
    try:
        return ops_close.call_broker(request, socket_path)
    except (OSError, ValueError) as exc:
        print(f"UNREACHABLE: could not talk to the broker at {socket_path}: {exc}", file=sys.stderr)
        return None


def _probe(a: argparse.Namespace) -> int:
    reply = _call({"action": PROBE, "proposal_id": a.probe.strip().lower()}, a.socket)
    if reply is None:
        return 3
    if not reply.get("ok"):
        print(f"REFUSED: {reply.get('message') or reply.get('error')}", file=sys.stderr)
        return 2
    rules, why = wording_rules(a.specs)
    in_store = None if rules is None else any(r.get("rule_id") == reply.get("proposal_id") for r in rules)
    print(json.dumps({**reply, "in_wording_store": in_store, "wording_store": why}, indent=1, sort_keys=True))
    return 0


def _print_counts(adjustments: Any, replaces: Any) -> None:
    """Every property's installed rule count, the rules this one replaces with
    their reach, what this record makes its property's count, and the slots the
    installed property has left after it."""
    if not isinstance(adjustments, dict):
        return
    for key, count in (adjustments.get("installed") or {}).items():
        print(f"rules installed: {key} {'unreadable' if count is None else count}", file=sys.stderr)
    for old in replaces or ():
        reach = json.dumps(old.get("subject"), sort_keys=True) if old.get("subject") else "not held by the broker"
        print(f"replaces rule {old.get('proposal_id')} (reach: {reach})", file=sys.stderr)
    key, cap = adjustments.get("property"), adjustments.get("cap")
    print(f"{key} after this record: {adjustments.get('after')} of {cap}", file=sys.stderr)
    print(f"slots left on {key} after this record: {adjustments.get('slots_left')} of {cap}", file=sys.stderr)


def _listed(value: str | None) -> list[str]:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


def _request(a: argparse.Namespace) -> dict[str, Any]:
    subject: dict[str, Any] = {
        "output_class": a.output_class,
        "property": a.property,
        "doc_kinds": _listed(a.doc_kinds),
    }
    if a.attorney:
        subject["attorney"] = a.attorney
    if a.set_types:
        subject["set_types"] = _listed(a.set_types)
    request = {
        "action": VERB,
        "sender": a.sender,
        "message_id": a.message_id,
        "text": a.text,
        "subject": subject,
        "recorded_by": a.recorded_by,
        "reason": a.reason,
        "dry_run": bool(a.dry_run),
        "confirm": a.confirm or "",
    }
    if a.replaces:
        request["replaces"] = [r.lower() for r in _listed(a.replaces)]
    return request


def main(argv: list[str] | None = None) -> int:
    a = _parser().parse_args(argv)
    if a.probe:
        return _probe(a)
    missing = [f for f in ("sender", "message_id", "text", "doc_kinds", "recorded_by", "reason") if not getattr(a, f)]
    if missing or not (a.dry_run or a.confirm):
        print("REFUSED: need --" + ", --".join(m.replace("_", "-") for m in missing) + " and --dry-run or --confirm")
        return 2
    reply = _call(_request(a), a.socket)
    if reply is None:
        return 3
    if not reply.get("ok") or not reply.get("accepted"):
        print(f"REFUSED: {reply.get('reason') or reply.get('message') or reply.get('error')}", file=sys.stderr)
        return 2
    print(json.dumps(reply, indent=1, sort_keys=True))
    if a.dry_run:
        _print_counts(reply.get("adjustments"), reply.get("replaces"))
        print(f"dry run: nothing was written; record it with --confirm {reply['digest']}", file=sys.stderr)
    elif reply.get("already_recorded"):
        print(f"already recorded as rule {reply['proposal_id']}; nothing was written", file=sys.stderr)
    else:
        print(f"recorded rule {reply['proposal_id']}, install run {reply['run_id']}; probe it with --probe")
    return 0


if __name__ == "__main__":
    sys.exit(main())
