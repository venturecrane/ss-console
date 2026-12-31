"""The words of one installed spec file: its body, what people stated, and what was learned from past work.

One renderer for the applier, which installs these bytes, and for the intake, which measures them before it writes.
"""

from __future__ import annotations

from collections.abc import Sequence
from zoneinfo import ZoneInfo

from shared import wording_rules, wording_rules_store

#: How a line is written, by number: a store installed under another one is
#: written again on the next poll. 2: each rule shows what it covers.
RENDERING = 2

#: Heading the rendered adjustments block opens with.
ADJUSTMENTS_HEADING = "## Adjustments"

#: The sentence that tells the reading model what the block below it is and how
#: it ranks against the body above it. Rendered verbatim, every time, because
#: the model reads only the file — it never sees the vault entry that produced
#: it, so the precedence rule has to be IN the bytes.
ADJUSTMENTS_PREAMBLE = (
    "Standing instructions from the people you work for, in effect from the date shown. Each "
    "applies on top of everything above; where an adjustment and the text above "
    "disagree, the adjustment is their later instruction and wins."
)

#: The block for what was learned from past work, last in the file and never
#: among the standing instructions: its own preamble ranks it below them.
LEARNED_BLOCK = "## Learned from past work"


def _bullet(adj: dict, zone: ZoneInfo | None) -> str:
    """One adjustment's line: who said it, what it covers (whose work, which
    kinds of document, written to whom, for which piece of work: each that was
    recorded, on every rule), when (the firm's own date when the seat has a
    zone, else the stored UTC time, as before), and the set types it is limited
    to, or that it is for no document, so a chat turn never reads a scoped rule
    as unscoped. The date stays last: the task runner reads it there
    (``drafting/rule_times.py``)."""
    learned = wording_rules_store.learned(adj)
    who = f"instructed by {adj['instructed_by']}"
    applied_by = adj.get("applied_by")
    if learned:
        who = f"learned from {adj['instructed_by']}"
    elif applied_by:
        who = f"{who}, applied by {applied_by}"
    when = wording_rules.stated_on(adj["at"], zone) or adj["at"]
    limit = ""
    if adj.get("set_types"):
        words = [wording_rules_store.SET_TYPE_WORDS[t] for t in adj["set_types"]]
        said = words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]
        limit = f"; for responses to {said} only"
    if adj.get("doc_kinds") == [wording_rules_store.OPERATOR_EMAILS]:
        limit = "; for the Operator's own emails to people here, never a document"
    elif adj.get("doc_kinds"):
        kinds = wording_rules_store.kinds_said(adj["doc_kinds"])
        whose = adj.get("attorney") or adj.get("person")
        who += f", for {whose}'s own work only: {kinds}" if whose else f", for {kinds}"
    if adj.get("reader"):
        who += f", written to {wording_rules_store.reader_words(adj['reader'])} only"
    if subject := wording_rules_store.subject_of(adj):
        who += f", for matter {subject} only"
    name = wording_rules_store.LEARNED if learned else "rule"
    return f"- [{name} {adj['id']}] ({who}, {when}{limit}): {adj['text']}"


def render_spec(body: str, adjustments: Sequence[dict], zone: ZoneInfo | None = None) -> str:
    """The bytes installed for one property, assembled from its two sources.

    Body, then one blank line, then the adjustments block. With no adjustments
    the result is the body unchanged, byte for byte — which is why every spec
    installed before this existed keeps its exact digest. ``zone`` is the
    firm's (``wording_rules.firm_zone``); with none each rule shows its stored
    time, the bytes rendered before the zone was read.

    IMPORTED BY THE INTAKE, deliberately. The intake checks a proposed
    adjustment against the byte ceiling before it writes the vault, and it has
    to measure the same string this function produces. Two renderers would
    drift, and the drift would show up as a seat that accepted a rule the
    applier then refused — the firm's confirmed sentence sitting in the vault
    and never reaching the file the model reads.
    """
    learned = [adj for adj in adjustments if wording_rules_store.learned(adj)]
    stated = [adj for adj in adjustments if not wording_rules_store.learned(adj)]
    parts = [
        "\n".join([heading, "", preamble, "", *(_bullet(adj, zone) for adj in those)]) + "\n"
        for heading, preamble, those in (
            (ADJUSTMENTS_HEADING, ADJUSTMENTS_PREAMBLE, stated),
            (LEARNED_BLOCK, wording_rules_store.LEARNED_HEADING, learned),
        )
        if those
    ]
    block = "\n".join(parts)
    if not block:
        return body
    if not body:
        return block
    return body.rstrip("\n") + "\n\n" + block


__all__ = [
    "ADJUSTMENTS_HEADING",
    "ADJUSTMENTS_PREAMBLE",
    "LEARNED_BLOCK",
    "RENDERING",
    "render_spec",
]
