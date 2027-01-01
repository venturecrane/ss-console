"""The eight states, the transition table as data, and the runner's own codes.

``store.transition()`` is the only writer of ``jobs.state`` and refuses any
(from, to, event) absent here. Every row has a scenario in
reference/scenarios; tests/test_store.py checks the table against them.
"""

from __future__ import annotations

STATES = ("queued", "running", "waiting_client", "waiting_approval", "waiting_help", "finished", "could_not", "stopped")
TERMINAL = ("finished", "could_not", "stopped")
WAITING = ("waiting_client", "waiting_approval", "waiting_help")
REASON_REQUIRED = ("could_not", "stopped")

# The "from" of a task's creation: the only row that inserts rather than updates.
NEW = ""

# (from, to, event). The event is the one recorded with the change; any other
# event a decision records (wait_expired before could_not, say) is a plain event.
TRANSITIONS: frozenset[tuple[str, str, str]] = frozenset(
    {
        (NEW, "queued", "submitted"),
        ("queued", "running", "claimed"),
        # Startup recovery under the lock; an effect to try again; a drain at should_pause().
        ("running", "queued", "recovered"),
        ("running", "queued", "requeued"),
        ("running", "queued", "paused_for_release"),
        # A work run that did no work (usage limit, no time left): back to the queue, not an attempt.
        ("running", "queued", "step_deferred"),
        # The second agent sent a step that asked for help back to run again with its note (core/second.py).
        ("running", "queued", "second_cleared"),
        ("running", "waiting_client", "question_asked"),
        ("running", "waiting_approval", "approval_requested"),
        # A helper's handed-back act that still needs a person's check is held like any other.
        ("queued", "waiting_approval", "approval_requested"),
        ("running", "waiting_help", "help_requested"),
        # An effect found unknown, or a read-back mismatch, while the task is not claimed.
        ("queued", "waiting_help", "help_requested"),
        ("running", "finished", "finished"),
        # A signal resolving a wait moves the task to queued; it is claimed later (D8).
        ("waiting_client", "queued", "answered"),
        ("waiting_client", "queued", "cost_yes"),
        ("waiting_approval", "queued", "approved"),
        # A re-run withdraws the open question or approval and starts the walk again.
        ("waiting_client", "queued", "rerun_applied"),
        ("waiting_approval", "queued", "rerun_applied"),
        ("waiting_help", "queued", "help_cleared"),
        ("waiting_help", "queued", "step_in_result"),
        # "Could not" is reached only through a wait refused or expired, or help failing.
        ("waiting_client", "could_not", "could_not"),
        ("waiting_approval", "could_not", "could_not"),
        ("waiting_help", "could_not", "could_not"),
        # A stop ends the task from anywhere it is not already ended; during a wait it cancels the wait.
        ("queued", "stopped", "stopped"),
        ("running", "stopped", "stopped"),
        ("waiting_client", "stopped", "stopped"),
        ("waiting_approval", "stopped", "stopped"),
        ("waiting_help", "stopped", "stopped"),
        # A re-run of an ended task, stopped included, starts a new generation (D11).
        ("finished", "queued", "rerun_started"),
        ("could_not", "queued", "rerun_started"),
        ("stopped", "queued", "rerun_started"),
    }
)

# The runner's own reason codes for an ending. A kind may give one its own words
# in ``[reasons.<code>]``; it cannot add a code.
REASON_CODES: dict[str, str] = {
    "cost_declined": "the client chose not to go over the limit",
    "not_approved": "the approver refused the act",
    "approval_expired": "no approval came before the deadline",
    "question_unanswered": "the client did not answer the question in time",
    "step_in_unanswered": "the helper's step-in did not come back in time",
    "stop_requested": "a person asked for the task to stop",
}
STOPPED_REASONS = ("stop_requested",)

# Stop codes the runner itself opens help with. A kind's own stop codes (the
# ones a plug-in passes to NeedHelp) are declared in its ``[stops.<code>]``.
RUNNER_STOP_CODES: dict[str, str] = {
    "check_failed": "a step's result failed its check twice",
    "attempts_exhausted": "a step used up max_attempts",
    "kind_defect": "the kind did something its declaration or the level forbids",
    "kind_missing": "the task's kind has no loadable declaration at claim",
    "kind_version_incompatible": "the task's saved version is not resumable on the new declaration",
    "effect_unknown": "an act's outcome cannot be known",
    "readback_mismatch": "an act's read-back did not match",
    "presumed_spend_at_cap": "the cap was reached while presumed spend is above zero",
    "runner_defect": "the runner itself failed on this task; never a kind's fault",
    "usage_limit": "a step's work runs kept meeting the usage limit of every account the worker could use",
}


class TransitionRefused(Exception):
    """A state change absent from the table, or an ending without its reason."""


def check(frm: str, to: str, event: str, reason: str | None) -> None:
    if (frm, to, event) not in TRANSITIONS:
        raise TransitionRefused(f"no transition {frm or '(new)'} -> {to} on {event}")
    if to in REASON_REQUIRED:
        allowed = STOPPED_REASONS if to == "stopped" else tuple(c for c in REASON_CODES if c not in STOPPED_REASONS)
        if reason not in allowed:
            raise TransitionRefused(f"{to} needs a reason code from {allowed}, got {reason!r}")
    elif reason is not None:
        raise TransitionRefused(f"{to} carries no reason code, got {reason!r}")
