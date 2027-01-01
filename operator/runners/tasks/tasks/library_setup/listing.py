"""``tasks library-list --kind demand_letter``: what the firm's Document Library
holds for one kind of document, as the tasks read it. Reads only.

It reads the seat's installed library ledger through the SDK
(``operator_connector_sdk.library.read_installed``), the same answer the demand
task's ``library_pick`` reads, and prints one JSON object: the ledger's status
and, for each accepted file of the kind (every variant of it), its slot, its
contract (``prototypes`` the old house reference, ``example`` a finished
document), whose it is (an attorney key or ``firm``), its file id and version,
and who accepted it as a code (``smd`` or ``firm``). For each variant it also
says whether a finished example is there, which is what the demand task needs
(``example_needed`` otherwise).

Codes, ids and kind names only: never a file name (a file name carries its
client's) and never a word of a document. Run in the client's workspace::

    tasks library-list --kind demand_letter [--spec-dir DIR]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from operator_connector_sdk.library import UNUSABLE, read_installed


def _who(accepted_by: str) -> str:
    return "smd" if accepted_by.startswith("smd:") else "firm"


def listing(spec: Path, kind: str, variants: tuple[str, ...] = ()) -> dict[str, Any]:
    read = read_installed(spec)
    out: dict[str, Any] = {"kind": kind, "ledger": read.status, "files": [], "examples_by_slot": {}}
    if read.status == UNUSABLE or read.ledger is None:
        out["reason_code"] = "ledger_unreadable" if read.status == UNUSABLE else "ledger_absent"
        return out
    for e in read.ledger.entries:
        if e.kind != kind and not e.kind.startswith(f"{kind}."):
            continue
        out["files"].append(
            {
                "slot": e.kind,
                "contract": e.contract,
                "attorney": e.attorney or "firm",
                "set_type": e.set_type,
                "file_id": e.file_id,
                "version": e.version,
                "accepted_by": _who(e.accepted_by),
            }
        )
    for slot in variants or sorted({f["slot"] for f in out["files"]}):
        out["examples_by_slot"][slot] = sum(1 for f in out["files"] if f["slot"] == slot and f["contract"] == "example")
    return out


def cmd(args: argparse.Namespace) -> int:
    from ..drafting.firm_rules import _spec_dir

    variants: tuple[str, ...] = ()
    if args.kind == "demand_letter":
        from .stock import DEMAND_KINDS

        variants = DEMAND_KINDS
    print(json.dumps(listing(_spec_dir(args.spec_dir), args.kind, variants), indent=2, sort_keys=True))
    return 0


def add_parser(sub: Any) -> None:
    p = sub.add_parser("library-list", help="what the firm's Document Library holds for one kind; reads only")
    p.add_argument("--kind", required=True, help="a document kind, e.g. demand_letter (every variant of it)")
    p.add_argument("--spec-dir", default=None, help="the seat's spec store (default: the tasks' own)")
    p.set_defaults(fn=cmd)


__all__ = ["add_parser", "cmd", "listing"]
