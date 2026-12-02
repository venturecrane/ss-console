"""Record a firm rule a client asked for in writing, as SMD (2026-11-23).

    python -m workspace_broker.rule_record --sender <attorney> --message-id <graph id> \\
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
Inbox and not a forward, recorded arriving, the rule's text in what he wrote)
and records the rule through the path a confirmed "yes" takes. The dry run
prints what will be recorded and a digest; the live run repeats it with
``--confirm``. Duplicates are the broker's to decide.

``--probe`` prints the rule's state, its install run, ``installed_at``, and
whether ``classes/work_product/wording.json`` (the store the drafting and
demand lanes read) carries it under a manifest that vouches for the file. A
rule the store carries is installed, and the item SMD owed for it is closed
(``owed_closed``, ``rule_owed_close``).

The dry run prints each property's count of installed rules and what this one
makes it (``adjustments``); one past the applier's ceiling is refused before
anything is written.

A RULE THAT MAY NOT STAND ALONE (2026-12-02). A rule whose first word is
"this", "that", "these", "it" or "same" may point at a sentence before it and
mean nothing by itself. The dry run warns; ``--confirm`` then needs
``--stands-alone "<why it reads alone>"``, kept on the rule's
``RULE_RECORDED_BY_SMD`` audit row. A warning, never a refusal: "This firm
never ..." is a whole rule.

Exit status: 0 recorded (or a clean dry run, or already recorded), 2 refused,
3 the broker could not be reached.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from . import ops_close, seat_layout
from .rule_store_read import WORDING_REL, wording_rules  # noqa: F401 - re-exported: the tests and --probe read them here

VERB = "rule_record_by_smd"
PROBE = "rule_record_probe"
#: First words that may point at an earlier sentence ("this", "same" ...).
POINTING_WORDS = frozenset({"this", "that", "these", "it", "same"})
_FIRST_WORD = re.compile(r"[A-Za-z]+")


def may_not_stand_alone(text: str) -> bool:
    """True when the rule opens with a word that may point elsewhere."""
    first = _FIRST_WORD.match(text.strip())
    return bool(first) and first.group(0).casefold() in POINTING_WORDS


def _read_arg(value: str | None, path: str | None, name: str) -> str:
    if path:
        return Path(path).read_text("utf-8")
    if value is None:
        raise SystemExit(f"--{name} or --{name}-file is required")
    return value


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="workspace_broker.rule_record", description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--probe", metavar="PROPOSAL_ID", help="print where a recorded rule stands, and exit")
    ap.add_argument("--specs", default=seat_layout.SPECS, help="the seat's spec store (read by --probe)")
    ap.add_argument("--sender", help="the attorney who asked, as the email's sender")
    ap.add_argument("--message-id", help="the email's Graph id (requests index vendor_message_id)")
    ap.add_argument("--text", help="the rule, verbatim from the email")
    ap.add_argument("--text-file")
    ap.add_argument("--output-class", default="work_product")
    ap.add_argument("--property", default="voice", choices=("voice", "format"))
    ap.add_argument("--doc-kinds", help="comma-separated document kinds, e.g. discovery_response")
    ap.add_argument("--attorney", help="only this attorney's documents (optional)")
    ap.add_argument("--by", dest="recorded_by", help="the SMD address recording it")
    ap.add_argument("--reason", help="why SMD records it (kept off the ledger)")
    ap.add_argument("--stands-alone", help="why a rule opening 'this'/'that'/'it'... reads by itself (audited)")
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


def _print_counts(adjustments: Any) -> None:
    """Every property's installed rule count, and what this record makes its own."""
    if not isinstance(adjustments, dict):
        return
    for key, count in (adjustments.get("installed") or {}).items():
        print(f"rules installed: {key} {'unreadable' if count is None else count}", file=sys.stderr)
    print(
        f"{adjustments.get('property')} after this record: {adjustments.get('after')} of {adjustments.get('cap')}",
        file=sys.stderr,
    )


def main(argv: list[str] | None = None) -> int:
    a = _parser().parse_args(argv)
    if a.probe:
        return _probe(a)
    missing = [f for f in ("sender", "message_id", "doc_kinds", "recorded_by", "reason") if not getattr(a, f)]
    if missing or not (a.dry_run or a.confirm):
        print("REFUSED: need --" + ", --".join(m.replace("_", "-") for m in missing) + " and --dry-run or --confirm")
        return 2
    text = _read_arg(a.text, a.text_file, "text")
    pointing = may_not_stand_alone(text)
    if pointing and a.confirm and not (a.stands_alone or "").strip():
        print(
            'REFUSED: this rule may not stand alone; confirm it with --stands-alone "<why it reads by itself>"',
            file=sys.stderr,
        )
        return 2
    kinds = [k.strip() for k in a.doc_kinds.split(",") if k.strip()]
    subject: dict[str, Any] = {"output_class": a.output_class, "property": a.property, "doc_kinds": kinds}
    if a.attorney:
        subject["attorney"] = a.attorney
    request = {
        "action": VERB,
        "sender": a.sender,
        "message_id": a.message_id,
        "text": text,
        "subject": subject,
        "recorded_by": a.recorded_by,
        "reason": a.reason,
        "dry_run": bool(a.dry_run),
        "confirm": a.confirm or "",
    }
    if a.stands_alone:
        request["stands_alone"] = a.stands_alone
    reply = _call(request, a.socket)
    if reply is None:
        return 3
    if not reply.get("ok") or not reply.get("accepted"):
        print(f"REFUSED: {reply.get('reason') or reply.get('message') or reply.get('error')}", file=sys.stderr)
        return 2
    print(json.dumps(reply, indent=1, sort_keys=True))
    if a.dry_run:
        _print_counts(reply.get("adjustments"))
        if pointing:
            print(
                "WARNING: this rule opens with a word that may point at an earlier sentence, so it may not "
                'stand alone; if it reads by itself, add --stands-alone "<why>" to --confirm',
                file=sys.stderr,
            )
        print(f"dry run: nothing was written; record it with --confirm {reply['digest']}", file=sys.stderr)
    elif reply.get("already_recorded"):
        print(f"already recorded as rule {reply['proposal_id']}; nothing was written", file=sys.stderr)
    else:
        print(f"recorded rule {reply['proposal_id']}, install run {reply['run_id']}; probe it with --probe")
    return 0


if __name__ == "__main__":
    sys.exit(main())
