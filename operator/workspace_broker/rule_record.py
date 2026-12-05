"""Record a firm rule a client asked for in writing, as SMD (2026-11-23).

    python -m workspace_broker.rule_record --sender <attorney> --message-id <graph id> \\
      --text "<the rule, verbatim from that email>" --doc-kinds discovery_response \\
      [--kind <kind>] [--output-class work_product] [--property voice] [--attorney "<name>"] \\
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
never ..." is a whole rule. ``--refers-to "<the sentence before it>"`` records
the two as one rule instead (both must be in the email, that one first).

SET TYPES AND REPLACING (2026-12-02). ``--set-types form_interrogatories,...``
limits a discovery_response rule to those served sets; the sender's own words
must name each. A record that restates an installed rule of his narrower
replaces it automatically; ``--replaces <id,...>`` names others. The dry run
prints each replaced rule with its reach, and the slots the property has left.

THE KIND OF RULE (2026-12-03). The seat's intake sorts every rule into its kind
(written, word_search, layout, judgment, exhibits, none: how a job applies it)
from its words. ``--kind`` is optional: it may pick between kinds the words
bear (``judgment`` over ``written``) or say ``none``, and is never stored where
the words do not bear it. The dry run prints the kind that will be stored and
one line saying what it makes a job do (``rule_record_kind``). A rule of kind
``none`` on discovery responses stops such a job before any spend, and is
listed for SMD once installed (``rule_owed_close``).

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

from . import ops_close, rule_record_kind, seat_layout
from .rule_reach import RULE_KINDS
from .rule_record_words import POINTING_WORDS, may_not_stand_alone  # noqa: F401 - one rule, the verb's; the CLI warns early
from .rule_store_read import WORDING_REL, wording_rules  # noqa: F401 - re-exported: the tests and --probe read them here

VERB = "rule_record_by_smd"
PROBE = "rule_record_probe"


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
    ap.add_argument(
        "--kind", choices=RULE_KINDS, help="the kind of rule, when SMD knows it (optional; the seat sorts it)"
    )
    ap.add_argument(
        "--set-types", help="comma-separated served sets, e.g. form_interrogatories (his words must name each)"
    )
    ap.add_argument("--refers-to", help="the sentence before the rule that it points at, verbatim from the email")
    ap.add_argument("--refers-to-file")
    ap.add_argument("--replaces", help="comma-separated ids of installed rules this one takes the place of")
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


def _print_kind(a: argparse.Namespace, reply: dict[str, Any]) -> None:
    """The kind the seat's intake will store, after its checks, and what it makes a job do."""
    got = reply.get("subject")
    subject: dict[str, Any] = got if isinstance(got, dict) else {}
    kind, why = rule_record_kind.stored_kind(a.kind, str(reply.get("text") or ""), a.property)
    print(f"kind after the checks: {kind if kind else f'not computed ({why})'}", file=sys.stderr)
    print(rule_record_kind.consequence(kind, subject), file=sys.stderr)


def _listed(value: str | None) -> list[str]:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


def _request(a: argparse.Namespace, text: str, refers_to: str) -> dict[str, Any]:
    subject: dict[str, Any] = {
        "output_class": a.output_class,
        "property": a.property,
        "doc_kinds": _listed(a.doc_kinds),
    }
    if a.attorney:
        subject["attorney"] = a.attorney
    if a.kind:
        subject["kind"] = a.kind
    if a.set_types:
        subject["set_types"] = _listed(a.set_types)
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
    if refers_to:
        request["refers_to"] = refers_to
    if a.replaces:
        request["replaces"] = [r.lower() for r in _listed(a.replaces)]
    return request


def main(argv: list[str] | None = None) -> int:
    a = _parser().parse_args(argv)
    if a.probe:
        return _probe(a)
    missing = [f for f in ("sender", "message_id", "doc_kinds", "recorded_by", "reason") if not getattr(a, f)]
    if missing or not (a.dry_run or a.confirm):
        print("REFUSED: need --" + ", --".join(m.replace("_", "-") for m in missing) + " and --dry-run or --confirm")
        return 2
    text = _read_arg(a.text, a.text_file, "text")
    refers_to = _read_arg(a.refers_to, a.refers_to_file, "refers-to") if (a.refers_to or a.refers_to_file) else ""
    pointing = may_not_stand_alone(f"{refers_to} {text}" if refers_to else text)
    if pointing and a.confirm and not (a.stands_alone or "").strip():
        print(
            "REFUSED: this rule may not stand alone; give the sentence it points at with --refers-to, or "
            'confirm it with --stands-alone "<why it reads by itself>"',
            file=sys.stderr,
        )
        return 2
    reply = _call(_request(a, text, refers_to), a.socket)
    if reply is None:
        return 3
    if not reply.get("ok") or not reply.get("accepted"):
        print(f"REFUSED: {reply.get('reason') or reply.get('message') or reply.get('error')}", file=sys.stderr)
        return 2
    print(json.dumps(reply, indent=1, sort_keys=True))
    if a.dry_run:
        _print_counts(reply.get("adjustments"), reply.get("replaces"))
        _print_kind(a, reply)
        if pointing:
            print(
                "WARNING: this rule opens with a word that may point at an earlier sentence, so it may not "
                "stand alone; give that sentence with --refers-to, or if it reads by itself, add "
                '--stands-alone "<why>" to --confirm',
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
