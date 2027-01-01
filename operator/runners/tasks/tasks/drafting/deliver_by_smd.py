"""Record a document SMD drafted and filed by hand as the drafting task's delivery.

    python -m tasks.drafting.deliver_by_smd <task_id> <record.json> --by <you> [--notify] --dry-run
    python -m tasks.drafting.deliver_by_smd <task_id> <record.json> --by <you> [--notify] --confirm <digest>

RECORDING SENDS NO EMAIL (2026-11-24). By default this records the delivery
and arms NO wake: the attorney is not emailed. ``--notify`` arms the kind's
DELIVER wake, so the Operator emails him in his request thread naming the
recorded files, and it is refused unless every file is on the matter in
Smokeball now and was filed today (or the record carries ``filed_at`` within
24 hours): ``tasks/hand_notify.py``. ``--quiet`` is still accepted and changes
nothing. The dry run says in one line whether an email will be sent.

Root only, on the seat, with the tasks venv's python. It talks to the broker and
reads the task dirs exactly as the runner daemon does, from the same environment
names (`ENV` below, each taken from its home: `daemon`, `seat_config`,
`drafting_work_kind`); any of those the shell does not set is read from the running
daemon's own environment, by name only (`hand_delivery.daemon_env`), so a bare
root shell needs nothing exported.

WHY THIS EXISTS (2026-11-19). Twice in one evening an attorney asked for a
change to a document SMD had drafted and filed by hand for a request the
Operator could not finish. The seat's own task for that request had been stopped
by SMD, so the task store held no DELIVERED draft of that class on the matter.
The broker's revise routing (`drafting_verbs._route`) reads exactly that, so the
change request queued a fresh full draft, and the reply told the attorney how
the earlier draft was made. After this tool the task store says what happened:
the draft was delivered, as these files, and the next request in that thread
revises them in place.

What it writes, in the drafting kind's own order (`drafting_work_kind._report`:
the proof before the record), so the row is never delivered without its proof:

  1. one `DELIVERY_PROVEN` row with each file's id, size and sha256, in the same
     order as the files, which is what `DraftingLedger.proven_files` pairs by;
  2. the ledger row moves `failed` -> `running` -> `delivered`, with the folder
     and the files (name, size, role);
  3. the task's daemon state goes terminal (`delivered`), with no wake; with
     `--notify` (and its checks passed), the kind's own DELIVER wake pending
     (the daemon dispatches it and arms the reply watch).

A run cut short is finished by running it again: a `running` row, or a
`delivered` row carrying exactly this record's folder and files while the
daemon state still says the task ended, is taken as this tool's own write. The
proof row is written again then (the ledger reads the last one).

Without ``--notify`` it verifies nothing against Smokeball: the filing step
already read each file back by id, and the record carries what that read-back
said. With ``--notify`` it reads each file by id from the matter first.

The wake says the delivery was SMD's, by hand, and that no firm-rules check
ran unless the record carries ``"firm_rules_checked": true``; the DELIVER reply
never says the document was checked against the firm's rules otherwise.

What it refuses (nothing is written): a HELD task (withdraw it first with
`tasks.stop`: a held row may move only to failed, and a failed row that SMD did
not write would show the firm's portal "Could not finish drafting a document"
at the moment SMD records the delivery); a task still running or queued; a task
already delivered, with a wake still to go, or with a delivered reply already
claimed; another live task for the same request email and class (the ledger's
unique index would refuse the move part way); a task dir with no envelope; a
record missing its folder or any file's id, name, size or sha256. The live run
must repeat the dry run's digest.

THE ANSWERS MATCH THE SERVED SET (2026-12-02). Every record is checked
against the task's served sets before anything is written, and what was not
checked is stored and printed: ``filed_answers.py``. A stopped task that gets
no hand filing at all is recorded so with ``--no-hand-filing <reason>``:
``no_hand_filing.py``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from records_contract import order

from records_contract import both_names

from .. import (
    budget,
    daemon as daemon_mod,
    drafting_work_kind,
    hand_delivery,
    hand_notify,
    run_record,
    seat_config,
    spend,
)
from ..broker_client import BrokerError
from ..hand_delivery import Refused
from ..proof import watch
from . import no_hand_filing
from .forms import saved as form_saved
from .filed_answers import NO_FILING_REASONS, _Answers, check_answers

REPLY_KIND = "drafting_task"
#: The ledger state a hand delivery is recorded from: a task that failed, or one
#: SMD stopped (`tasks.stop` records it `failed` with a `stopped_by_smd:` reason).
RECORDABLE_FROM = frozenset({"failed"})
#: Daemon states of a task that has ended (the stop's own is `stopped_by_smd`).
ENDED_DAEMON = frozenset({"failed", "stopped_by_smd"})
#: The roles the kind files under (`drafting/finish.py`); the revise path keys on them.
#: An exhibit PDF and an exhibit index filed beside the responses (2026-12-07: the work
#: runner cuts them in code) keep their own roles, as the kind's own build files them
#: (``exhibit_stage``, ``exhibit_change``): a change request's units are its drafts only
#: (``drafting_revise_units.collect``), and the broker holds a change to a delivery
#: with exhibits for SMD (``drafting_route._exhibits_by_smd``).
#: A court's form code filled on the firm's own copy (form interrogatories, 2026-12-13) keeps its own role
#: ``form``: never a unit a change request revises (``drafting_revise_units.collect`` takes drafts only), and the
#: task's document where it filed no Word draft (``DOCUMENT_ROLES``).
ROLES = ("draft", "attorney_notes", "exhibit", "exhibit_index", "form")
#: The roles a first draft's record must name one of: a Word draft, or a court form when that was all it made.
DOCUMENT_ROLES = ("draft", "form")
QUIET = hand_notify.NO_WAKE
#: What the tool needs from the daemon's environment (`daemon.build`, `drafting_work_kind.build_work_kind`).
#: The rate card is one of them: without it a task's spend is priced from a path the seat does not
#: have, and the record falls back to the row's own cents (seen on the firm seat, 2026-11-20).
ENV = (
    daemon_mod.SOCKET_ENV,
    seat_config.SLUG_VAR,
    daemon_mod.RUN_DIR_ENV,
    drafting_work_kind.QUEUE_ENV,
    budget.PRICING_ENV,
)


def parse_record(rec: Any, *, revision: bool = False) -> dict[str, Any]:
    """The folder and the filed files, each complete. A first draft's record names a draft. A revision's
    (``revision``) may name none when it changed only exhibits: then every file is a new version of a
    delivered one (``revises``), and nothing else is filed (2026-12-08: an exhibit-only revision was filed
    and could never be recorded or answered)."""
    if not isinstance(rec, dict):
        raise Refused("the record must be a JSON object")
    folder_id = str(rec.get("folder_id") or "").strip()
    if not folder_id:
        raise Refused("record.folder_id is required: the folder the documents were filed in")
    files = rec.get("files")
    if not isinstance(files, list) or not files:
        raise Refused("record.files must list every filed document as read back from the matter")
    out: list[dict[str, Any]] = []
    for f in files:
        clean = hand_delivery.checked_file(f, need_sha=True, need_name=True)
        role = str(f.get("role") or "draft")
        if role not in ROLES:
            raise Refused(f"record.files role must be one of {list(ROLES)}")
        out.append({**clean, "role": role})
    versions_only = all(isinstance(f, dict) and f.get("revises") for f in files)
    if not any(f["role"] in DOCUMENT_ROLES for f in out) and not (revision and versions_only):
        raise Refused(
            "record.files must name at least one filed draft (role draft) or court form (role form), or, for a "
            "revision, only new versions of delivered files (each with revises)"
        )
    if len({f["file_id"] for f in out}) != len(out):
        raise Refused("record.files names one file id twice")
    checked = rec.get("firm_rules_checked", False)
    if not isinstance(checked, bool):
        raise Refused("record.firm_rules_checked must be true or false: whether a firm-rules check ran on these files")
    return {"folder_id": folder_id, "files": out, "firm_rules_checked": checked, "coverage": _coverage(rec)}


def _coverage(rec: dict[str, Any]) -> list[str]:
    """A planned task's reply lines (who its sets cover, and who not and why), each one the request planner's
    fixed words can make (records_contract.order ``checked_reply_lines``); [] when the record carries none."""
    if rec.get("coverage") is None:
        return []
    try:
        return order.checked_reply_lines(rec["coverage"])
    except ValueError as exc:
        raise Refused(f"record.coverage: {exc}") from None


def _twin(d: Any, row: dict[str, Any]) -> str | None:
    """Another live task (not failed) for this task's request email and class:
    the ledger's unique index (request_ref, document_class) would refuse the
    failed -> running move after the proof had landed."""
    client = hand_delivery.client(d)
    for other in client._request({"action": "drafting_task_status"}).get("jobs") or []:
        oid = str(other.get("id") or "")
        if oid == row.get("id") or other.get("state") == "failed":
            continue
        if other.get("document_class") != row.get("document_class"):
            continue
        full = client._request({"action": "drafting_task_status", "task_id": oid}).get("job") or {}
        if full.get("request_ref") and full.get("request_ref") == row.get("request_ref"):
            return oid
    return None


def _stored_files(row: dict[str, Any]) -> list[Any] | None:
    try:
        return (json.loads(row.get("delivery_json") or "{}") or {}).get("files")
    except ValueError:
        return None


def plan(
    d: Any,
    task_id: str,
    rec: dict[str, Any],
    *,
    notify: bool = False,
    quiet: bool = False,
    seat_factory: Any = None,
    now: Any = None,
    unchecked_reason: str | None = None,
    by: str | None = None,
) -> dict[str, Any]:
    """Every check, and what would be written. Raises Refused. No wake unless
    ``notify``; ``quiet`` is the old flag and changes nothing. ``by``: who at
    SMD filed it, on the delivered row's audit (``smd:<by>``)."""
    del quiet
    facts = parse_record(rec, revision=_is_revision(d, task_id))
    files = [{"name": f["name"], "size": f["bytes"], "role": f["role"]} for f in facts["files"]]
    row = _recordable_row(d, task_id, facts, files)
    answers = check_answers(d.task_dir(task_id), rec, unchecked_reason=unchecked_reason)
    stored = {k: v for k, v in answers.items() if k != "why"}  # codes and SMD's reason; the lines are printed only
    cents = spend.recorded_cents(d.task_dir(task_id), d.WORK_KIND, int(row.get("cents") or 0))
    records: list[tuple[str, dict[str, Any]]] = []
    if row.get("state") == "failed":
        records.append(("running", {}))
    if row.get("state") != "delivered":
        delivered = {
            "cents": cents,
            "folder_id": facts["folder_id"],
            "delivery": {
                "files": files,
                "cents": cents,
                "answers": stored,
                **({"coverage": facts["coverage"]} if facts["coverage"] else {}),
            },
            **run_record.fields_for(d, "hand_delivery", by="smd", with_release=True),
            **({"by": f"smd:{by.strip()[:120]}"} if by and by.strip() else {}),
        }
        records.append(("delivered", delivered))
    email = hand_notify.gate(
        d.task_dir(task_id),
        rec,
        facts["files"],
        notify=notify,
        ref_key="message_ref",
        now=now,
        **({"seat_factory": seat_factory} if seat_factory else {}),
    )
    wake_fields = {
        "cents": cents,
        "folder_id": facts["folder_id"],
        "files": files,
        "delivered_by": "smd",
        "firm_rules_checked": facts["firm_rules_checked"],
    }
    task = d._compose_wake(task_id, "delivered", wake_fields)
    return {
        "task_id": task_id,
        "from_state": row.get("state"),
        "answers": answers,  # whether the served-set answer check covered every draft, and why not
        **email,
        "proof_first": True,
        "records": records,
        "proof": hand_delivery.proof_request(
            d, task_id, facts["files"], review="released", attempt=watch._attempt(d, task_id)
        ),
        "state": {
            "state": "delivered",
            "delivered_by": "smd",
            "reason": None,
            "wake": hand_notify.wake(task, notify),
        },
    }


def _is_revision(d: Any, task_id: str) -> bool:
    """Whether the task's envelope is a revision's (its ``revise`` block); unreadable is not one, and
    ``_recordable_row`` refuses that task anyway."""
    try:
        env = both_names.read_json(Path(d.task_dir(task_id)) / "envelope.json")
    except (OSError, ValueError):
        return False
    return isinstance(env, dict) and bool(env.get("revise"))


def _recordable_row(d: Any, task_id: str, facts: dict[str, Any], files: list[dict[str, Any]]) -> dict[str, Any]:
    """The task's ledger row, when this tool may record it. Raises Refused."""
    first = d.broker.status(task_id)
    if first is not None and first.get("state") == "held":
        raise Refused(
            f"task {task_id} is held. Withdraw it first (operator/bin/work-kind-proof.sh <seat> withdraw drafting "
            f"{task_id} --by <you> --why '<reason>'), then record the delivery; nothing was written"
        )

    def ours(row: dict[str, Any]) -> bool:
        return row.get("folder_id") == facts["folder_id"] and _stored_files(row) == files

    row, _st, _env = hand_delivery.check_task(
        d,
        task_id,
        noun="drafting",
        recordable=RECORDABLE_FROM,
        resumable_daemon=ENDED_DAEMON,
        refused_why="only a failed or withdrawn task is recorded as delivered by SMD",
        requester_keys=("requester", "message_ref"),
        reply_kind=REPLY_KIND,
        finishable=ours,
    )
    twin = _twin(d, row)
    if twin is not None:
        raise Refused(
            f"task {twin} is live for the same request email and document class; recording {task_id} "
            "would collide with it. Nothing was written"
        )
    return row


def apply(d: Any, p: dict[str, Any]) -> None:
    """The served sets kept first, as the kind of work keeps a delivery's
    (``drafting_work_kind._report``): a later change pins each filed set to the
    request numbers served (``revise/set_run.py``), never renumbers unchecked."""
    form_saved.keep(d.run_dir, p["task_id"], d.task_dir(p["task_id"]) / "data", units=False)
    hand_delivery.apply(d, p)


#: A served set SMD owed on a delivered response task (``served_deliver.py``).
from .served_deliver import apply_set, apply_told, plan_set, plan_told  # noqa: E402 - served_deliver imports names defined above, so it loads after them


def _run_none(d: Any, a: Any) -> int:
    """``--no-hand-filing``: one audit row, after a confirmed dry run."""
    return hand_delivery.run_cli(
        d,
        lambda work_kind: no_hand_filing.plan(work_kind, a.task_id, a.no_hand_filing),
        dry_run=a.dry_run,
        confirm=a.confirm,
        use_digest=True,
        partial=(BrokerError,),
        done=f"recorded {a.task_id}: no hand filing ({a.no_hand_filing}); a note in its thread now goes on",
        applier=no_hand_filing.apply,
    )


def _run_set(d: Any, a: Any) -> int:
    """``--set``: the dry run and the confirmed live run, as for a whole task;
    with ``--told``, the attorney was told and the set is marked so."""
    if a.told:
        return hand_delivery.run_cli(
            d,
            lambda work_kind: plan_told(work_kind, a.task_id, a.set_label),
            dry_run=a.dry_run,
            confirm=a.confirm,
            use_digest=True,
            partial=(BrokerError,),
            done=f"marked {a.set_label} told on {a.task_id}",
            applier=apply_told,
        )
    seen = _Answers()
    return seen.say(
        hand_delivery.run_cli(
            d,
            lambda work_kind: seen.keep(
                plan_set(
                    work_kind,
                    a.task_id,
                    hand_delivery.read_record(a.record),
                    a.set_label,
                    quiet=a.quiet,
                    unchecked_reason=a.unchecked_reason,
                )
            ),
            dry_run=a.dry_run,
            confirm=a.confirm,
            use_digest=True,
            partial=(BrokerError,),
            done=f"recorded {a.set_label} on {a.task_id}; "
            + (
                "no reply (--quiet)"
                if a.quiet
                else "now send the reply line above to the attorney as an SMD note, then run this again with --told"
            ),
            applier=apply_set,
        )
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tasks.drafting.deliver_by_smd", description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("task_id")
    ap.add_argument("record", nargs="?", help="JSON: folder_id, files [{file_id, name, bytes, sha256, role}]")
    ap.add_argument(
        "--notify",
        action="store_true",
        help="arm the DELIVER wake so the Operator emails the attorney (refused unless every file is on the "
        "matter and filed today)",
    )
    ap.add_argument("--quiet", action="store_true", help="accepted for older commands; recording sends no email anyway")
    ap.add_argument("--dry-run", action="store_true", help="print what would be written and its digest; write nothing")
    ap.add_argument("--confirm", default=None, help="the digest the dry run printed")
    ap.add_argument("--by", default="", help="who at SMD filed the documents (required to record a whole task)")
    ap.add_argument("--set", dest="set_label", default=None, help="a served set SMD owed on a delivered response task")
    ap.add_argument("--told", action="store_true", help="with --set: the attorney was told the set is filed")
    ap.add_argument(
        "--unchecked-reason",
        default=None,
        help="file a form interrogatory set whose checked boxes are not on record; says what was checked by "
        "hand, and the record keeps it",
    )
    ap.add_argument(
        "--no-hand-filing",
        choices=NO_FILING_REASONS,
        default=None,
        help="record that this stopped task gets no hand filing, and why (no record file)",
    )
    a = ap.parse_args(argv)
    if a.no_hand_filing and (a.record or a.set_label or a.notify):
        ap.error("--no-hand-filing takes the task id only")
    if not a.record and not (a.set_label and a.told) and not a.no_hand_filing:
        ap.error("the record is required (only --set ... --told takes none)")
    if a.notify and (a.quiet or a.set_label):
        ap.error("--notify is for a whole task's record, and never with --quiet")
    if a.record and not a.set_label and not a.by.strip():
        ap.error("--by is required: who at SMD filed the documents")
    names = (*ENV, *hand_notify.ENV_NAMES) if a.notify else ENV
    for k, v in hand_delivery.daemon_env([n for n in names if not os.environ.get(n)]).items():
        os.environ[k] = v
    d = drafting_work_kind.build_work_kind(daemon_mod.build())
    if a.no_hand_filing:
        return _run_none(d, a)
    if a.set_label:
        return _run_set(d, a)
    after = (
        "the daemon dispatches its DELIVER wake on its next tick and the Operator emails the attorney"
        if a.notify
        else "no wake and no email (tell the attorney by hand, or record with --notify)"
    )
    seen = _Answers()
    return seen.say(
        hand_delivery.run_cli(
            d,
            lambda work_kind: seen.keep(
                plan(
                    work_kind,
                    a.task_id,
                    hand_delivery.read_record(a.record),
                    notify=a.notify,
                    unchecked_reason=a.unchecked_reason,
                    by=a.by,
                )
            ),
            dry_run=a.dry_run,
            confirm=a.confirm,
            use_digest=True,
            partial=(BrokerError,),
            done=f"recorded {a.task_id} delivered; {after}",
            applier=apply,
        )
    )


__all__ = ["ENV", "REPLY_KIND", "Refused", "apply", "main", "parse_record", "plan"]


if __name__ == "__main__":
    sys.exit(main())
