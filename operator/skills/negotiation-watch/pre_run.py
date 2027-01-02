#!/usr/bin/env python3
"""negotiation-watch pre-run: submit this slot's scheduled negotiation watch job.

Class N (ADR 0050): no model composes anything and no turn is woken. The
weekday cron rows for this skill (the firm's enable act) run this script, which
makes ONE broker call, ``negotiation_task_submit`` with the envelope
``{"trigger": "scheduled"}``, and prints ``wakeAgent: false``. The broker fills
the requester from the skill's authored ``scheduled_recipients``, refuses unless
a cron row is live, and queues at most one job per cron slot (Pacific date and
hour) and one at a time: an earlier slot still queued or running gives way to
the next (one that began entering its offers is finished by the seat first),
and a re-run of this script in the same slot queues nothing. The run is made on
the firm's workspace; each new offer it enters gets its own completion wake,
which sends that offer's one email.

WHAT STDOUT CARRIES. Hermes injects stdout into a woken turn's prompt; this
script never wakes one, and stdout carries the verdict, a status word and the
job id only. Never a matter, never a name.

EVERY RUN LEAVES A ROW. The outcome (queued, refused with the broker's reason
code, or the broker unreachable) is written as a SUPPRESSED_WAKE heartbeat row
through the agent-uid verb, so a scheduled slot with no run is never traceless.

The scheduler stages this file ALONE into the profile's scripts dir, so it
imports nothing beside it: the submit, the row and the verdict are
``shared/task_starter.py``, installed in the interpreter that runs this.

Exit code is 0 whenever a verdict line was printed.
"""

from __future__ import annotations

from shared import task_starter

SKILL = "negotiation-watch"
#: What the broker's refusal says, and the word recorded for it. First match wins.
REFUSALS = (
    ("already queued", "already_queued_this_slot"),
    ("already underway", "already_underway"),
    ("not enabled", "not_enabled"),
    ("budget", "budget"),
    ("scheduled_recipients", "recipient_unauthored"),
    ("not switched on", "initiation_off"),
)


def main() -> int:
    return task_starter.start(
        SKILL, verb="negotiation_task_submit", queued="negotiation_task_queued", refusals=REFUSALS
    )


if __name__ == "__main__":
    raise SystemExit(main())
