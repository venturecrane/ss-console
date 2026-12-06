"""Responses to served discovery, step 1b: survey the matter, then read the served set.

``read_served`` is the one agent step: the shared loop with four reading tools.
The agent returns values (the papers found, anchors, the caption) and code
decides everything after that (discovery/reading.py). Its check passes only a
reading with no failed finding; the frame then retries once, with the findings
saved, and the second failure opens help.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from packs.law_ca.discovery import briefs, reading
from packs.law_ca.discovery.pages import FILES, MATTER, PARTIES
from packs.law_ca.discovery.tools import TOOLS
from workrunner.api import CheckVerdict, Ctx, Done, Outcome, Retry, run_agent

# Enough to list, search, open every page of a few papers and look at a nine-page scan page by
# page; the cost cap and the check bound a reading that wanders.
MAX_TURNS = 40


def _survey(ctx: Ctx) -> Outcome:
    matter = ctx.inputs()["matter"]
    fields = ctx.read(MATTER, {"matter": matter})
    files = ctx.read(FILES, {"matter": matter})
    return Done(
        {
            "matter": matter,
            "our_client": fields["our_client"],
            "parties": ctx.read(PARTIES, {"matter": matter}),
            # Only what later steps should hash: the runner's own output on the matter is left out,
            # so filing a draft does not make the next generation read the served set again.
            "files": [f for f in files if not f.get("by_runner")],
        }
    )


def _read_served(ctx: Ctx) -> Outcome:
    survey = ctx.result_of("survey")
    saved = ctx.saved() or {}
    # A helper who cleared a stop either accepted the reading as read (the brief is unchanged, so every
    # settled turn replays free and code carries the acceptance as a flag) or said what to correct.
    clearance = reading.parse_clearance(ctx.clearance())
    answers = [a for a in (ctx.answer("named_set_not_awaiting"), ctx.answer("which_set")) if a]
    brief = briefs.read_served(
        our_client=survey["our_client"],
        ask=ctx.inputs()["ask"],
        answer=answers[0] if answers else None,
        failures=list(saved.get("failed") or []),
        correction=clearance.correction if clearance else "",
    )
    outcome = run_agent(ctx, brief=brief, tools=TOOLS, max_turns=MAX_TURNS)
    if not isinstance(outcome, Done):
        return outcome
    return reading.conclude(ctx, survey, outcome.result, clearance)


_STEPS: dict[str, Callable[[Ctx], Outcome]] = {"survey": _survey, "read_served": _read_served}


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    if ctx.should_pause():
        return Retry()
    return _STEPS[step_id](ctx)


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    """A reading counts only when every anchor and caption entry was found where the reader said."""
    if step_id != "read_served":
        return CheckVerdict(ok=True)
    failed = result.get("failed") if isinstance(result, dict) else ["the result is not a reading"]
    if failed:
        return CheckVerdict(ok=False, detail=f"{len(failed)} findings failed: {failed[0]}")
    return CheckVerdict(ok=True)
