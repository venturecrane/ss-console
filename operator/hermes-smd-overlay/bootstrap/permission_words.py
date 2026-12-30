"""What the Operator Agent is told about its permission levels: the SOUL.md section and its words."""

from __future__ import annotations

from typing import Any

from shared import capabilities

# Ceiling value -> the actionable SOUL.md phrasing. Values match the ADR 0035 /
# ADR 0071 authored vocabulary; an unknown value renders nothing (fail-quiet in
# TEXT ONLY — enforcement handles unknown values as fail-closed on its own).
_CEILING_SOUL_LINE: dict[str, str] = {
    "autonomous": (
        "act on your own. When a skill calls for this action and its conditions "
        "are met, DO it — for a send, actually send it; do not leave a draft"
    ),
    "confirm": (
        "prepare the action and request explicit approval in the same turn; act only once approved"
    ),
    "draft_for_review": "prepare a draft; a person reviews and sends or executes it",
    "refused": "do not perform this action at all",
}

#: Saving into the client's own systems happens at either level (the trust gate runs
#: it at both), so both say so: "prepare a draft; a person executes it" was untrue here.
_SAVING_SOUL_LINE = (
    "write into the systems of the people you work for when a skill or a person's "
    "request calls for it, and only then. The write takes effect the moment you make "
    "it; nobody reviews it first. Where a skill has a person confirm before a write, "
    "that is a step of the skill: get the confirmation first, whatever this level is"
)

# Per-(action, ceiling) overrides where the generic ceiling sentence would send
# the model down the wrong path. The generic "confirm" line was written for
# sends (compose, ask, send on approval). A COMMITMENT at confirm is different:
# the gate itself mints the proposal and the line the administrator answers
# (hermes-smd-overlay#303). Read live on pilot-smokeball 2026-08-22: with the
# generic line the model asked for approval in prose, never called the tool,
# so nothing was ever proposed and a "yes" had nothing to bind to.
_ACTION_CEILING_SOUL_LINE: dict[tuple[str, str], str] = {
    ("internal_write", "autonomous"): _SAVING_SOUL_LINE,
    ("internal_write", "draft_for_review"): _SAVING_SOUL_LINE,
    ("commitment", "confirm"): (
        "CALL the tool as soon as an Operator administrator asks for the act; do "
        "not ask for permission in your own words first. The gate withholds the "
        'call and hands you back a line beginning "[act " naming exactly what '
        "would be done; SEND your email reply containing that line character for "
        "character (a turn's final text reaches nobody), then end the turn. "
        "When the administrator answers that line, call the same tool again with "
        "the same values and report what the system recorded"
    ),
    # Deleting calendar events (the only destructive act shape). Two calls, so
    # the list the administrator reads is the vendor's, not the model's words.
    ("destructive", "confirm"): (
        "only calendar events can be deleted, and only this way: when an "
        "Operator administrator asks, CALL mcp_smokeball_prepare_event_deletion "
        "for the matters, then CALL mcp_smokeball_delete_events with the events "
        "it returned, unchanged. The gate withholds the delete and hands you back "
        'a line beginning "[act " listing every event; SEND your email reply '
        "containing that line character for character (a turn's final text "
        "reaches nobody), then end the turn. When the administrator answers that "
        "line, call mcp_smokeball_delete_events again and report what was "
        "deleted, what is pending, and what was skipped and why. Never delete "
        "anything else"
    ),
}


#: Act shapes whose SOUL line names one connector's tools: the line renders only
#: on a seat that authors that connector (ADR 0100). Elsewhere the act shape has
#: no tools to call, so the seat is told nothing about it rather than told to
#: call tools it does not have.
_ACTION_CEILING_CONNECTOR: dict[tuple[str, str], str] = {
    ("destructive", "confirm"): "smokeball",
}


def permission_section(persona: dict[str, Any], customer: dict[str, Any] | None = None) -> str:
    """Render the persona's AUTHORED exposure into SOUL.md (ADR 0035 / ss ADR 0073).

    The trust plugin enforces these ceilings in code regardless of this text.
    This section exists to close the other half of the gap: an agent that
    cannot see its authored posture defaults BELOW it (the ss ADR 0073 live
    proof drafted a chase its ceiling allowed it to send). Only authored
    classes are rendered — no imposed defaults; a persona with no authored
    exposure produces a byte-identical SOUL.md (the _write_if_changed
    idempotency contract).
    """
    entitlements = persona.get("entitlements")
    if not isinstance(entitlements, dict):
        return ""
    raw = entitlements.get("exposure")
    if not isinstance(raw, dict) or not raw:
        return ""
    lines: list[str] = []
    for action, ceiling in raw.items():
        if not isinstance(action, str) or not isinstance(ceiling, str):
            continue
        key = ceiling.strip().lower()
        connector = _ACTION_CEILING_CONNECTOR.get((action.strip().lower(), key))
        if connector is not None and not capabilities.authors_connector(customer, connector):
            continue
        desc = _ACTION_CEILING_SOUL_LINE.get(
            (action.strip().lower(), key)
        ) or _CEILING_SOUL_LINE.get(key)
        if desc is None:
            continue
        lines.append(f"- **{action}**: {ceiling.strip().lower()} — {desc}.")
    if not lines:
        return ""
    return (
        "\n## Authored autonomy (set by the people you work for)\n\n"
        "Your authorization for each action class, authored in the engagement "
        "config. Work AT this level: do not hold back below it, and never try to "
        "exceed it. Enforcement gates every action in code regardless of this "
        "text (content-sensitivity floor, taint gate, banned tools, recipient "
        "classification); a gate refusal is a normal, logged outcome — redraft "
        "or surface per the skill, never work around it.\n\n" + "\n".join(lines) + "\n"
    )
