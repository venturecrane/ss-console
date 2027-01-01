"""A task that stopped tells SMD, never the firm (Captain, 2026-11-06).

THE CALL. While a kind of work is still being refined and watched, a task of a kind in
``SILENT_KINDS`` that held, failed or waited on its kind's proof run sends the
requester NOTHING: no note, no held reply, no word from the model. SMD is paged
instead (the runner's ``tasks/task_notes.tell``, one ``job_stopped`` alert per
``attempt:state``, naming the state, the class below and the task's reason).

This reverses the same day's #3816, which sent the attorney a fixed "we are
checking it" note for these states. The Captain's words: SMD should know, the
firm should not. Only a delivered task's reply reaches the requester.

WHERE IT BITES. ``reply_binding._verify_task`` refuses the bind for every such
state (failed: ``job_failed``, waiting: ``not_ended``, held: ``job_held``), so
neither the gateway's DELIVER turn nor the broker's own ``task_note_send`` can
send one; the seat's ``task_reply`` treats those codes as SMD's already, not as
an undelivered reply. Kept out of ``reply_binding.py``, which sits at its
module size ceiling.

THE EXCEPTION (2026-12-28). A staff reassignment moves nothing until an
administrator says yes to its list, so the held task that carries the list, or
that could not settle a name, does write to its requester (``litigation_asks``).

ONE LIST. ``SILENT_KINDS`` is the kinds of work marked ``silent_stops`` in
operator/contracts/work-kinds.yaml, generated into this tree's ``work_kinds`` and
the runner's: the runner arms no reply watch on a held task the broker refuses
here (``tasks/proof/watch.arm_reply_watch``), so it never pages
``reply_unproven`` for a reply nobody may send.

HOW A KIND LEAVES. Drop ``silent_stops`` from its kind of work in work-kinds.yaml and
regenerate (operator/bin/gen-work-kinds.py); its held reply binds as
it did before 2026-11-06 (drafting: ``delivered_matter.drafting``'s held words;
litigation: its hold class's fixed wording); failed
and waiting tasks were never replied on before #3816 either way.
"""

from __future__ import annotations

from typing import Any

from .work_kinds import SILENT_STOP_TASK_KINDS

#: The task kinds whose stopped states the requester is told nothing about.
#: Litigation joined the same day (the Captain's same words), its held
#: replies included: until then a held list was replied on in its hold
#: class's fixed wording.
SILENT_KINDS = frozenset(SILENT_STOP_TASK_KINDS)

#: A drafting hold whose cause is in the request or the file: SMD's page says
#: so, because the firm would have been asked for it (``delivered_matter.drafting``).
#: ``request_incomplete`` left 2026-11-23: what code cannot settle in a request is
#: SMD's to finish, never a question for the firm (``drafting/endings.py``).
DRAFTING_FIRM_HOLDS = frozenset({"no_readable_documents", "record_unreadable", "gate_refused"})
#: The reason a task waiting on its kind's proof run carries (``work_kind_proof.HOLD_PREFIX``).
WORK_KIND_UNPROVEN = ("task_for_workspace", "lane_unproven")  # as noted now, and before 2026-12-30
#: A failed drafting task whose draft exists and the review held with nothing
#: filed (the kind records ``failed``, since its ``held`` is final).
DRAFTING_CHECKING = ("review_held", "refused: review_held")


def _drafting(row: dict[str, Any]) -> str | None:
    state = row.get("state")
    reason = str(row.get("reason") or "").strip()
    if state == "failed":
        return "review_held" if reason.startswith(DRAFTING_CHECKING) else "failed"
    if state == "submitted" and reason.startswith(WORK_KIND_UNPROVEN):
        return "waiting"
    if state == "held":
        if row.get("revise_of"):
            return "held_revision"
        return "held_firm_cause" if reason.split(":", 1)[0].strip() in DRAFTING_FIRM_HOLDS else "held"
    return None


#: A litigation hold whose class is the firm's answer (``hold_class``): which
#: staff, whose files, or a scope with no case. SMD's page says so, because the
#: firm was asked for it before 2026-11-06 and is not now.
LITIGATION_FIRM_HOLDS = frozenset({"nothing_in_scope", "staff_unresolved", "requester_unresolved"})


def _litigation(row: dict[str, Any]) -> str | None:
    from . import hold_class

    state = row.get("state")
    reason = str(row.get("reason") or "").strip()
    if state == "failed":
        return "failed"
    if state == "submitted" and reason.startswith(WORK_KIND_UNPROVEN):
        return "waiting"
    if state == "held":
        cls = hold_class.classify("litigation", reason)[0]
        return "held_firm_cause" if cls in LITIGATION_FIRM_HOLDS else "held"
    return None


_CLASSIFIERS = {"drafting_task": _drafting, "litigation_task": _litigation}


def stop_class(kind: str, row: dict[str, Any] | None) -> str | None:
    """The class SMD's page names for a silent kind's stopped task, or None
    (the task has not stopped, its kind is not silent, or it is a staff
    reassignment's question to the person who asked, ``litigation_asks``)."""
    from . import litigation_asks

    if kind not in SILENT_KINDS or not row or litigation_asks.asks(kind, row):
        return None
    return _CLASSIFIERS[kind](row)


def held_silent(kind: str, row: dict[str, Any]) -> bool:
    """A held task whose requester is told nothing (the bind refuses ``job_held``)."""
    return row.get("state") == "held" and stop_class(kind, row) is not None


def refusal(kind: str, noun: str, ident: str, row: dict[str, Any], replyable: frozenset[str]) -> tuple[str, str] | None:
    """``(message, code)`` the bind refuses with: a failed task of any kind (as
    since before 2026-11-06), or a silent kind's held task; None otherwise. A
    held chronology keeps its own branch in ``reply_binding``."""
    if row.get("state") == "failed":
        return (
            f"{noun} task {ident} failed on SMD's side; the requester is told nothing until it is "
            f"{' or '.join(sorted(replyable))}, and SMD has been alerted. Send nothing to anyone.",
            "job_failed",
        )
    if held_silent(kind, row):
        return (
            f"{noun} task {ident} stopped and SMD is finishing it; the requester hears nothing until it is "
            "delivered, and SMD has been alerted. Send nothing to anyone.",
            "job_held",
        )
    return None


__all__ = [
    "DRAFTING_CHECKING",
    "DRAFTING_FIRM_HOLDS",
    "WORK_KIND_UNPROVEN",
    "LITIGATION_FIRM_HOLDS",
    "SILENT_KINDS",
    "held_silent",
    "refusal",
    "stop_class",
]
