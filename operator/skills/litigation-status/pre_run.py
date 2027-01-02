#!/usr/bin/env python3
"""litigation-status pre-run: submit today's scheduled litigation status job.

Class N (ADR 0050): no model composes anything and no turn is woken. The
weekday cron row for this skill (shipped commented out; uncommenting it is the
firm's enable act) runs this script, which makes ONE broker call,
``litigation_task_submit`` with the envelope ``{"trigger": "scheduled"}``, and
prints ``wakeAgent: false``. The broker fills the requester from the skill's
authored ``scheduled_recipients``, refuses unless the cron row is live, and
queues at most one scheduled job per Pacific date, so a re-run of this script
on the same day queues nothing. The job runs on the Machine; its completion
wake sends the one email.

WHAT STDOUT CARRIES. Hermes injects stdout into a woken turn's prompt; this
script never wakes one, and stdout carries the verdict, a status word and the
job id only. Never a matter, never a name.

EVERY RUN LEAVES A ROW. The outcome (queued, refused with the broker's reason
code, or the broker unreachable) is written as a SUPPRESSED_WAKE heartbeat row
through the agent-uid verb, so a scheduled day with no list is never traceless.

The scheduler stages this file ALONE into the profile's scripts dir, so it
imports nothing beside it: the submit, the row and the verdict are
``shared/task_starter.py``, installed in the interpreter that runs this.

Exit code is 0 whenever a verdict line was printed.
"""

from __future__ import annotations

from shared import task_starter

SKILL = "litigation-status"
#: What the broker's refusal says, and the word recorded for it. First match wins.
REFUSALS = (
    ("already queued", "already_queued_today"),
    ("already underway", "already_underway"),
    ("not enabled", "not_enabled"),
    ("is not listed", "not_enabled"),
    ("budget", "budget"),
    ("scheduled_recipients", "recipient_unauthored"),
    ("filed", "filing_target_unauthored"),
    ("not switched on", "initiation_off"),
)


def main() -> int:
    return task_starter.start(SKILL, verb="litigation_task_submit", queued="litigation_task_queued", refusals=REFUSALS)


if __name__ == "__main__":
    raise SystemExit(main())
